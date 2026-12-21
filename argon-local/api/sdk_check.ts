// Prueba de extremo a extremo: el SDK oficial de Base44 (la misma versión que usa ArGON)
// contra argon-api en Rocky. Crea dos usuarios temporales, los borra al final.
// Uso (en Rocky): deno run -A sdk_check.ts   con las variables de api.env cargadas.
import postgres from "npm:postgres@3.4.5";
import { createClient, createClientFromRequest } from "npm:@base44/sdk@0.8.70";
import { signToken } from "./auth.ts";

const env = (k: string) => Deno.env.get(k) ?? "";
const API = `http://127.0.0.1:${env("ARGON_API_PORT") || "8800"}`;
const APP = env("ARGON_APP_ID");
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 2, onnotice: () => {} });

let failures = 0;
const check = (name: string, ok: boolean, extra = "") => {
  if (!ok) failures++;
  console.log(`${ok ? "OK " : "MAL"} ${name}${extra ? "  " + extra : ""}`);
};
async function status(p: Promise<unknown>): Promise<number> {
  try {
    await p;
    return 200;
  } catch (e) {
    return (e as { status?: number }).status ?? -1;
  }
}

const stamp = Date.now().toString(16);
const adminU = { id: `test-admin-${stamp}`, email: `admin-${stamp}@prueba.local`, role: "admin" as const };
const userU = { id: `test-user-${stamp}`, email: `user-${stamp}@prueba.local`, role: "user" as const };
await sql`INSERT INTO app_user ${sql([adminU, userU].map((u) => ({ ...u, full_name: "Prueba SDK" })))}`;

try {
  const secret = env("ARGON_TOKEN_SECRET");
  const admin = createClient({ serverUrl: API, appId: APP, token: await signToken(secret, adminU) });
  const user = createClient({ serverUrl: API, appId: APP, token: await signToken(secret, userU) });
  const anon = createClient({ serverUrl: API, appId: APP });

  // Conteos: SDK contra la base, entidad por entidad.
  const ents = await sql`SELECT entity, table_name FROM _entity_schema ORDER BY entity`;
  for (const { entity, table_name } of ents) {
    const [{ n }] = await sql.unsafe(`SELECT count(*)::int AS n FROM "${table_name}"`);
    const viaCount = await admin.entities[entity].count();
    const viaList = (await admin.entities[entity].list()).length;
    check(`count/list ${entity}`, viaCount === n && viaList === n, `db=${n} count=${viaCount} list=${viaList}`);
  }

  // Consultas que usa ArGON.
  const [project] = await admin.entities.CcslProject.list();
  const shots = await admin.entities.CcslShot.filter({ project_id: project.id }, "n");
  check("filter + sort", shots.length === 1212 && shots.every((s: any, i: number) => i === 0 || shots[i - 1].n <= s.n));
  const firstTwo = shots.slice(0, 2).map((s: any) => s.id);
  const byIn = await admin.entities.CcslShot.filter({ id: { $in: firstTwo } });
  check("$in", byIn.length === 2);
  const desc = await admin.entities.WorkerJob.list("-created_date", 5);
  check("sort desc + limit", desc.length === 5 && desc[0].created_date >= desc[4].created_date);

  // Paginación por cursor (como fetchAllShots en las funciones).
  let cursor: string | undefined, seen = 0, pages = 0;
  do {
    const page: any = await admin.entities.CcslShot.filter({ project_id: project.id }, { sort: "n", limit: 500, ...(cursor ? { cursor } : {}) });
    seen += page.items.length;
    pages++;
    cursor = page.has_more ? page.next_cursor : undefined;
  } while (cursor);
  check("v2/list con cursor", seen === 1212 && pages === 3, `${seen} en ${pages} páginas`);

  const one = await admin.entities.CcslShot.get(firstTwo[0]);
  check("get por id", one.id === firstTwo[0] && one.project_id === project.id);
  const slim = await admin.entities.CcslShot.filter({ id: firstTwo[0] }, undefined, undefined, undefined, ["n"]);
  check("fields", Object.keys(slim[0]).sort().join() === "id,n");
  check("get inexistente = 404", (await status(admin.entities.CcslShot.get("no-existe"))) === 404);

  // Sesión y reglas de acceso.
  const me: any = await user.auth.me();
  check("auth.me", me.email === userU.email && me.role === "user" && !("password_hash" in me));
  check("anónimo = 401", (await status(anon.entities.CcslShot.list())) === 401);
  const bad = createClient({ serverUrl: API, appId: APP, token: "x.y.z" });
  check("token falso = 401", (await status(bad.entities.CcslShot.list())) === 401);
  check("user lee CcslShot", (await status(user.entities.CcslShot.list("n", 1))) === 200);
  check("user NO lee RightsRecord (solo admins)", (await status(user.entities.RightsRecord.list())) === 403);
  check("admin lee RightsRecord", (await status(admin.entities.RightsRecord.list())) === 200);
  check("user NO lista usuarios", (await status(user.entities.User.list())) === 403);

  // Fase 1: nadie escribe.
  check("create bloqueado", (await status(admin.entities.CppEvent.create({ note: "x" }))) === 403);
  check("update bloqueado", (await status(admin.entities.CcslShot.update(firstTwo[0], { n: 0 }))) === 403);
  check("delete bloqueado", (await status(admin.entities.CcslShot.delete(firstTwo[0]))) === 403);
  check("campo con SQL = 400", (await status(admin.entities.CcslShot.filter({ "n'; drop table x;--": 1 }))) === 400);

  // Funciones del servidor: el cliente que arma createClientFromRequest con las cabeceras.
  const req = new Request("http://argon/fn", {
    headers: {
      "Base44-App-Id": APP,
      "Base44-Api-Url": API,
      "Base44-Service-Authorization": `Bearer ${env("ARGON_SERVICE_TOKEN")}`,
    },
  });
  const fnClient = createClientFromRequest(req);
  const srv = await fnClient.asServiceRole.entities.MusicSourceDoc.list();
  check("asServiceRole (funciones)", srv.length === 1);
} finally {
  await sql`DELETE FROM app_user WHERE id IN (${adminU.id}, ${userU.id})`;
  await sql.end();
}
console.log(failures ? `\n${failures} FALLOS` : "\nTODO OK");
Deno.exit(failures ? 1 : 0);
