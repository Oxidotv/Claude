// ArGON local: corre las funciones de ArGON (base44/functions/<nombre>/entry.ts) sin cambiarlas.
// Solo lo llama argon-api (127.0.0.1), que le pasa la sesión del usuario. El runner añade
// las cabeceras que en Base44 pone la plataforma: id de la app, dirección de la API y el
// token de "service role" (asServiceRole). Nunca acepta esas cabeceras de fuera.
//
// Variables:
//   ARGON_APP_ID, ARGON_SERVICE_TOKEN   las mismas de argon-api
//   ARGON_API_INTERNAL   http://127.0.0.1:8800
//   registry.ts          lo genera gen_registry.sh (un import por función)
//   ARGON_RUNNER_PORT    8801 (solo 127.0.0.1)

import { functions as registry } from "./registry.ts";

const env = (k: string, def = "") => Deno.env.get(k) ?? def;

type Handler = (req: Request) => Promise<Response> | Response;

export function sameSecret(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a);
  const y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

export function createRunner(opts: {
  appId: string;
  serviceToken: string;
  apiUrl: string;
  functions: Record<string, Handler>;
  // Funciones que Rocky no corre (las llaman los workers contra Base44, o no aplican aquí).
  blocked?: Set<string>;
  // Funciones de los workers: además de la sesión, reciben X-Worker-Key.
  workerFunctions?: Set<string>;
}) {
  const { appId, serviceToken, apiUrl, functions } = opts;
  const blocked = opts.blocked ?? new Set<string>();
  const workerFunctions = opts.workerFunctions ?? new Set<string>();
  const names = new Set(Object.keys(functions).filter((n) => typeof functions[n] === "function"));
  const available = () => names;

  const json = (status: number, message: string) =>
    Response.json({ ok: false, status, error: message, message }, { status });

  async function handle(req: Request): Promise<Response> {
    const url = new URL(req.url);
    if (url.pathname === "/health") return Response.json({ ok: true, functions: available().size });
    if (!sameSecret(req.headers.get("X-Argon-Internal") ?? "", serviceToken)) return json(403, "Prohibido");
    const m = url.pathname.match(/^\/run\/([A-Za-z][A-Za-z0-9_]{0,63})$/);
    if (!m || req.method !== "POST") return json(404, "Ruta no encontrada");
    const name = m[1];
    if (!available().has(name)) return json(404, `No existe la función ${name}`);
    if (blocked.has(name)) return json(501, `La función ${name} no corre en Rocky`);

    // Petición nueva: solo pasan cuerpo, tipo y la sesión del usuario.
    const headers = new Headers();
    // La clave del worker solo llega a las funciones de los workers (ingestManifest también la usa la app con sesión).
    const passed = workerFunctions.has(name) ? ["content-type", "authorization", "x-worker-key"] : ["content-type", "authorization"];
    for (const h of passed) {
      const v = req.headers.get(h);
      if (v) headers.set(h, v);
    }
    headers.set("Base44-App-Id", appId);
    headers.set("Base44-Api-Url", apiUrl);
    headers.set("Base44-Service-Authorization", `Bearer ${serviceToken}`);
    const inner = new Request(`http://argon.local/functions/${name}`, {
      method: "POST",
      headers,
      body: await req.arrayBuffer(),
    });
    const started = performance.now();
    try {
      const res = await functions[name](inner);
      console.log(`${name} ${res.status} ${Math.round(performance.now() - started)}ms`);
      return res;
    } catch (err) {
      console.error(`${name} falló:`, err);
      return json(500, `La función ${name} falló`);
    }
  }

  return { handle, available };
}

if (import.meta.main) {
  for (const k of ["ARGON_APP_ID", "ARGON_SERVICE_TOKEN"]) if (!env(k)) throw new Error(`Falta ${k}`);
  const runner = createRunner({
    appId: env("ARGON_APP_ID"),
    serviceToken: env("ARGON_SERVICE_TOKEN"),
    apiUrl: env("ARGON_API_INTERNAL", "http://127.0.0.1:8800"),
    functions: registry,
    // exportEntities solo servía para copiar datos desde Base44.
    blocked: new Set(["exportEntities"]),
    workerFunctions: new Set(["workerPull", "workerProgress", "workerFinish", "workerShotUpdates", "ingestProjects", "ingestReport", "ingestManifest"]),
  });
  console.log(`funciones: ${runner.available().size}`);
  Deno.serve({ hostname: "127.0.0.1", port: Number(env("ARGON_RUNNER_PORT", "8801")) }, runner.handle);
}
