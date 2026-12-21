// Prueba de la extracción con la IA local: un cue sheet de ejemplo (inventado) en PDF,
// leído con el SDK real como lo hace extractMusicCues. Admin temporal; se borra al final.
import postgres from "npm:postgres@3.4.5";
import { createClient } from "npm:@base44/sdk@0.8.70";
import { signToken } from "./auth.ts";

const env = (k: string) => Deno.env.get(k) ?? "";
const API = "http://127.0.0.1:8800";
const appId = env("ARGON_APP_ID");

// PDF mínimo de una página con texto (Helvetica), suficiente para pdftotext.
function makePdf(lines: string[]): Uint8Array {
  const esc = (s: string) => s.replace(/[\\()]/g, (c) => `\\${c}`);
  const content = `BT /F1 9 Tf 40 800 Td 12 TL ${lines.map((l) => `(${esc(l)}) '`).join(" ")} ET`;
  const objs = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let out = "%PDF-1.4\n";
  const offs: number[] = [];
  objs.forEach((o, i) => {
    offs.push(out.length);
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offs.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("")}`;
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return new TextEncoder().encode(out);
}

const CREDIT = { type: "object", properties: { name: { type: "string" }, pro_affiliation: { type: "string" }, share_percent: { type: "string" } } };
const SCHEMA = {
  type: "object",
  properties: {
    cues: {
      type: "array",
      items: {
        type: "object",
        properties: {
          cue_number: { type: "string" }, title: { type: "string" }, tc_in: { type: "string" }, tc_out: { type: "string" },
          duration: { type: "string" }, usage: { type: "string" }, writers: { type: "array", items: CREDIT }, publishers: { type: "array", items: CREDIT },
        },
      },
    },
  },
};

const key = `rocky/private/${appId}/prueba_cue_sheet.pdf`;
await Deno.mkdir(`/files/rocky/private/${appId}`, { recursive: true });
await Deno.writeFile(`/files/${key}`, makePdf([
  "MUSIC CUE SHEET - PRODUCCION DE PRUEBA (datos inventados)",
  "",
  "Cue   Title                 TC In        TC Out       Dur    Usage  Writer (PRO %)              Publisher (PRO %)",
  "1M1   Amanecer en el Puerto 01:00:12:00  01:01:40:10  01:28  BI     Ana Ruiz (SACM 100%)        Editora Sur (SACM 100%)",
  "1M2   Ruta Norte            01:04:03:05  01:05:00:00  00:57  BV     Luis Paz (ASCAP 50%)        Norte Music (ASCAP 50%)",
  "                                                                    Marta Gil (SGAE 50%)        Gil Ediciones (SGAE 50%)",
  "2M1   Final                 01:20:00:00  01:22:30:00  02:30  BI     Ana Ruiz (SACM 100%)        Editora Sur (SACM 100%)",
]));

const sql = postgres(env("ARGON_DATABASE_URL"), { max: 2, onnotice: () => {} });
const uid = "e0e0e0e0e0e0e0e0e0e0e0e0";
await sql`DELETE FROM app_user WHERE id = ${uid}`;
await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${uid}, 'prueba-extraccion@prueba.local', 'Prueba extracción', 'admin')`;
try {
  const token = await signToken(env("ARGON_TOKEN_SECRET"), { id: uid }, 1800, "access");
  const b44 = createClient({ appId, serverUrl: API, token, requiresAuth: false });
  const t0 = Date.now();
  const r: any = await b44.integrations.Core.ExtractDataFromUploadedFile({ file_url: key, json_schema: SCHEMA });
  console.log(`status=${r.status} método=${r.details} tiempo=${((Date.now() - t0) / 1000).toFixed(1)}s`);
  for (const c of r.output?.cues ?? []) {
    console.log(`${c.cue_number} | ${c.title} | ${c.tc_in}-${c.tc_out} | ${c.usage} | W: ${(c.writers ?? []).map((w: any) => `${w.name} ${w.pro_affiliation} ${w.share_percent}`).join("; ")} | P: ${(c.publishers ?? []).map((w: any) => `${w.name} ${w.pro_affiliation} ${w.share_percent}`).join("; ")}`);
  }
  const s: any = await b44.integrations.Core.CreateFileSignedUrl({ file_uri: key });
  const got = await fetch(s.signed_url);
  console.log(`enlace firmado: ${got.status} ${got.headers.get("content-type")} ${(await got.arrayBuffer()).byteLength} bytes`);
} finally {
  await sql`DELETE FROM app_user WHERE id = ${uid}`;
  await sql.end();
  await Deno.remove(`/files/${key}`).catch(() => {});
}
