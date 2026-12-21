// Prueba de punta a punta de las funciones en Rocky con el SDK real.
// Crea un admin temporal sin contraseña (solo un token firmado aquí) y lo borra al final.
import postgres from "npm:postgres@3.4.5";
import { createClient } from "npm:@base44/sdk@0.8.70";
import { signToken } from "./auth.ts";

const env = (k: string) => Deno.env.get(k) ?? "";
const API = "http://127.0.0.1:8800";
const appId = env("ARGON_APP_ID");
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 2, onnotice: () => {} });
const results: string[] = [];
let failed = 0;
const check = (name: string, okay: boolean, detail = "") => {
  if (!okay) failed++;
  results.push(`${okay ? "OK  " : "FALLA"} ${name}${detail ? ` — ${detail}` : ""}`);
};

const raw = async (path: string, init: RequestInit = {}) => {
  const r = await fetch(`${API}/api/apps/${appId}/${path}`, init);
  return { status: r.status, body: await r.json().catch(() => null) };
};

const uid = "f0f0f0f0f0f0f0f0f0f0f0f0";
await sql`DELETE FROM app_user WHERE id = ${uid}`;
await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${uid}, 'prueba-funciones@prueba.local', 'Prueba funciones', 'admin')`;
try {
  const token = await signToken(env("ARGON_TOKEN_SECRET"), { id: uid }, 600, "access");
  const b44 = createClient({ appId, serverUrl: API, token, requiresAuth: false });
  const version = (await sql`SELECT id, data->>'project_id' AS project FROM ccsl_version LIMIT 1`)[0];

  const exp = await b44.functions.invoke("exportVersionJson", { version_id: version.id }).then((r: any) => r.data, (e: any) => ({ error: e?.response?.status ?? String(e) }));
  const shots = Array.isArray(exp?.shots) ? exp.shots.length : (exp?.data?.shots?.length ?? null);
  check("exportVersionJson (lectura)", !exp?.error && exp?.ok !== false, `planos: ${shots ?? JSON.stringify(exp).slice(0, 160)}`);

  const prov = await b44.functions.invoke("provenance", { project_id: version.project }).then((r: any) => r.data, (e: any) => ({ error: e?.response?.status, body: e?.response?.data }));
  check("provenance (lectura)", !prov?.error && prov?.ok !== false, JSON.stringify(prov).slice(0, 160));

  const w = await raw("functions/obsolescence", { method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${token}` }, body: JSON.stringify({ action: "seed" }) });
  check("escritura bloqueada (obsolescence seed)", w.status >= 400, `${w.status} ${JSON.stringify(w.body).slice(0, 120)}`);

  const anon = await raw("functions/provenance", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  check("sin sesión → 401", anon.status === 401, String(anon.status));

  const blocked = await raw("functions/workerPull", { method: "POST", headers: { authorization: `Bearer ${token}` }, body: "{}" });
  check("worker* no corre aquí → 501", blocked.status === 501, String(blocked.status));

  const missing = await raw("functions/noExiste", { method: "POST", headers: { authorization: `Bearer ${token}` }, body: "{}" });
  check("función inexistente → 404", missing.status === 404, String(missing.status));

  const direct = await fetch("http://127.0.0.1:8801/run/provenance", { method: "POST", body: "{}" });
  check("runner directo sin clave interna → 403", direct.status === 403, String(direct.status));
  await direct.body?.cancel();

  const fake = await raw("functions/provenance", { method: "POST", headers: { authorization: "Bearer falso" }, body: "{}" });
  check("token falso → 401", fake.status === 401, String(fake.status));
} finally {
  await sql`DELETE FROM app_user WHERE id = ${uid}`;
  await sql.end();
}
console.log(results.join("\n"));
console.log(failed ? `${failed} fallas` : "Todo OK");
Deno.exit(failed ? 1 : 0);
