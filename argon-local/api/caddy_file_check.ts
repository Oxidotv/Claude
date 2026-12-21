// Enlace firmado pedido a través de Caddy (https://192.168.2.2:8443): la dirección debe ser la pública.
import postgres from "npm:postgres@3.4.5";
import { signToken } from "./auth.ts";
const env = (k: string) => Deno.env.get(k) ?? "";
const appId = env("ARGON_APP_ID");
const base = "https://192.168.2.2:8443";
const client = Deno.createHttpClient({ caCerts: [await Deno.readTextFile("/ca.crt")] });
const key = `rocky/private/${appId}/prueba_caddy.txt`;
await Deno.mkdir(`/files/rocky/private/${appId}`, { recursive: true });
await Deno.writeTextFile(`/files/${key}`, "hola desde Rocky");
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 1, onnotice: () => {} });
const uid = "d0d0d0d0d0d0d0d0d0d0d0d0";
await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${uid}, 'prueba-caddy@prueba.local', 'Prueba', 'user') ON CONFLICT DO NOTHING`;
try {
  const token = await signToken(env("ARGON_TOKEN_SECRET"), { id: uid }, 300, "access");
  const r = await fetch(`${base}/api/apps/${appId}/integration-endpoints/Core/CreateFileSignedUrl`, {
    client, method: "POST", headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body: JSON.stringify({ file_uri: key }),
  });
  const { signed_url } = await r.json();
  console.log("signed_url empieza con:", signed_url.slice(0, 60));
  const g = await fetch(signed_url, { client });
  console.log("descarga:", g.status, JSON.stringify(await g.text()), g.headers.get("content-security-policy"));
} finally {
  await sql`DELETE FROM app_user WHERE id = ${uid}`;
  await sql.end();
  await Deno.remove(`/files/${key}`).catch(() => {});
}
