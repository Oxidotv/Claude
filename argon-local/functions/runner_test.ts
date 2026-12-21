import { assertEquals } from "jsr:@std/assert@1";
import { createRunner } from "./runner.ts";

const seen: Record<string, Headers> = {};
const fn = (name: string) => (req: Request) => {
  seen[name] = req.headers;
  return Response.json({ ok: true });
};
const runner = createRunner({
  appId: "app1",
  serviceToken: "svc",
  apiUrl: "http://127.0.0.1:8800",
  functions: { workerPull: fn("workerPull"), listThings: fn("listThings"), exportEntities: fn("exportEntities") },
  blocked: new Set(["exportEntities"]),
  workerFunctions: new Set(["workerPull"]),
});
const call = (name: string, headers: Record<string, string>) =>
  runner.handle(new Request(`http://x/run/${name}`, { method: "POST", headers, body: "{}" }));

Deno.test("worker functions get the worker key; the rest never do", async () => {
  const headers = { "X-Argon-Internal": "svc", "X-Worker-Key": "k1", authorization: "Bearer u" };
  assertEquals((await call("workerPull", headers)).status, 200);
  assertEquals(seen.workerPull.get("x-worker-key"), "k1");
  assertEquals((await call("listThings", headers)).status, 200);
  assertEquals(seen.listThings.get("x-worker-key"), null);
  assertEquals(seen.listThings.get("authorization"), "Bearer u");
});

Deno.test("only argon-api may call, and blocked functions stay blocked", async () => {
  assertEquals((await call("workerPull", { "X-Worker-Key": "k1" })).status, 403);
  assertEquals((await call("exportEntities", { "X-Argon-Internal": "svc" })).status, 501);
});
