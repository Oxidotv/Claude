// Cue sheet real de 35D con la IA local, por la función de ArGON (extractMusicCues),
// comparado con los cues que ArGON ya tiene guardados (MusicCue). Admin temporal.
import postgres from "npm:postgres@3.4.5";
import { createClient } from "npm:@base44/sdk@0.8.70";
import { signToken } from "./auth.ts";
const env = (k: string) => Deno.env.get(k) ?? "";
const appId = env("ARGON_APP_ID");
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 2, onnotice: () => {} });
const uid = "c0c0c0c0c0c0c0c0c0c0c0c0";
await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${uid}, 'prueba-cues@prueba.local', 'Prueba cues', 'admin') ON CONFLICT DO NOTHING`;
const norm = (s: unknown) => String(s ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");
try {
  const doc = (await sql`SELECT data->>'file_uri' AS f FROM music_source_doc LIMIT 1`)[0].f;
  const saved = await sql`SELECT data->>'cue_number' AS n, data->>'title' AS t FROM music_cue`;
  const token = await signToken(env("ARGON_TOKEN_SECRET"), { id: uid }, 1800, "access");
  const b44 = createClient({ appId, serverUrl: "http://127.0.0.1:8800", token, requiresAuth: false });
  const t0 = Date.now();
  const r: any = (await b44.functions.invoke("extractMusicCues", { file_uri: doc })).data;
  const rows = r.rows ?? [];
  console.log(`ok=${r.ok} filas=${rows.length} tiempo=${((Date.now() - t0) / 1000).toFixed(0)}s · guardados en ArGON: ${saved.length}`);
  const savedSet = new Set(saved.map((s) => `${norm(s.n)}|${norm(s.t)}`));
  const gotSet = new Set(rows.map((x: any) => `${norm(x.cue_number)}|${norm(x.title)}`));
  const both = [...gotSet].filter((k) => savedSet.has(k)).length;
  console.log(`coinciden (número+título): ${both} · solo IA local: ${gotSet.size - both} · solo en ArGON: ${savedSet.size - both}`);
  const titleOnly = new Set(saved.map((s) => norm(s.t)));
  console.log(`títulos que coinciden: ${rows.filter((x: any) => titleOnly.has(norm(x.title))).length}/${rows.length}`);
  for (const x of rows.slice(0, 4)) {
    console.log(`  ${x.cue_number} | ${x.title} | ${x.tc_in ?? ""}-${x.tc_out ?? ""} | W: ${(x.writers ?? []).map((w: any) => `${w.name} ${w.pro} ${w.share}`).join("; ")}`);
  }
  const miss = [...savedSet].filter((k) => !gotSet.has(k)).slice(0, 5);
  if (miss.length) console.log("ejemplos solo en ArGON:", miss.join(" · "));
} finally {
  await sql`DELETE FROM app_user WHERE id = ${uid}`;
  await sql.end();
}
