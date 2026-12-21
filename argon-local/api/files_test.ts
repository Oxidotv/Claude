import { assert, assertEquals, assertRejects } from "jsr:@std/assert@1";
import { cleanName, createFiles, FileError, validKey } from "./files.ts";

const admin = { kind: "user", user: { id: "a", email: "a@x", full_name: "A", role: "admin" } } as const;
const user = { kind: "user", user: { id: "u", email: "u@x", full_name: "U", role: "user" } } as const;
const anon = { kind: "anonymous" } as const;

function setup(readOnly = false, t = 1_800_000_000_000) {
  const dir = Deno.makeTempDirSync();
  let clock = t;
  const f = createFiles({ dir, appId: "app1", secret: "s".repeat(40), readOnly, ollamaUrl: "http://127.0.0.1:1", textModel: "t", visionModel: "v", now: () => clock });
  return { f, dir, tick: (ms: number) => (clock += ms) };
}
const upReq = (name: string, data: string) => {
  const fd = new FormData();
  fd.append("file", new File([data], name));
  return new Request("http://127.0.0.1:8800/x", { method: "POST", body: fd });
};
const jsonReq = (body: unknown, headers: Record<string, string> = {}) =>
  new Request("http://127.0.0.1:8800/x", { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) });

Deno.test("claves válidas", () => {
  assert(validKey("mp/private/6af495c77205808389eabdd8/be2470b7b_35D.srt"));
  assert(validKey("rocky/private/app1/abc_cue.pdf"));
  for (const bad of ["", "a", "/etc/passwd", "a/../b", "a/./b", "a//b", "../a/b", "a/b c", "https://x/y"]) assert(!validKey(bad), bad);
  assertEquals(cleanName("../../Cue Sheet (final).pdf"), "Cue_Sheet_final_.pdf");
});

Deno.test("subir, enlace firmado, leer y borrar", async () => {
  const { f, tick } = setup();
  const up = await (await f.handle(upReq("Cue sheet.pdf", "%PDF-hola"), user, "UploadPrivateFile")).json();
  assert(up.file_uri.startsWith("rocky/private/app1/"));
  const s = await (await f.handle(jsonReq({ file_uri: up.file_uri }, { host: "192.168.2.2:8443", "x-forwarded-proto": "https" }), user, "CreateFileSignedUrl")).json();
  assert(s.signed_url.startsWith("https://192.168.2.2:8443/api/apps/app1/files/signed/rocky/private/app1/"));
  const u = new URL(s.signed_url);
  const parts = u.pathname.split("/").filter(Boolean).slice(5).map(decodeURIComponent);
  const r = await f.serveSigned(u, parts);
  assertEquals(await r.text(), "%PDF-hola");
  assertEquals(r.headers.get("content-type"), "application/pdf");
  // firma alterada, otra clave, caducado
  const bad = new URL(u); bad.searchParams.set("sig", "x" + u.searchParams.get("sig")!.slice(1));
  await assertRejects(() => f.serveSigned(bad, parts), FileError, "no válido");
  await assertRejects(() => f.serveSigned(u, ["rocky", "private", "app1", "otro.pdf"]), FileError);
  tick(301_000);
  await assertRejects(() => f.serveSigned(u, parts), FileError, "caducó");
  // borrar: un usuario normal no, un admin sí
  await assertRejects(() => f.handle(jsonReq({ file_uri: up.file_uri }), user, "DeleteFile"), FileError, "administrador");
  assertEquals(await (await f.handle(jsonReq({ file_uri: up.file_uri }), admin, "DeleteFile")).json(), { success: true });
  await assertRejects(() => f.handle(jsonReq({ file_uri: up.file_uri }), user, "CreateFileSignedUrl"), FileError, "no está en Rocky");
});

Deno.test("permisos y solo lectura", async () => {
  const { f } = setup(true);
  await assertRejects(() => f.handle(upReq("a.pdf", "x"), anon, "UploadPrivateFile"), FileError, "Inicia sesión");
  await assertRejects(() => f.handle(upReq("a.pdf", "x"), admin, "UploadPrivateFile"), FileError, "solo lectura");
  await assertRejects(() => f.handle(jsonReq({ file_uri: "a/b.pdf" }), admin, "DeleteFile"), FileError, "solo lectura");
  await assertRejects(() => f.handle(jsonReq({ file_url: "a/b.pdf", json_schema: {} }), user, "ExtractDataFromUploadedFile"), FileError, "administrador");
  await assertRejects(() => f.handle(jsonReq({ file_uri: "../x" }), user, "CreateFileSignedUrl"), FileError, "no válido");
  await assertRejects(() => f.handle(jsonReq({}), user, "InvokeLLM"), FileError, "Aún no disponible");
});
