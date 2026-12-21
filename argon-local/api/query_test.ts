import { assertEquals, assertThrows } from "jsr:@std/assert@1";
import { compileSort, compileWhere, fieldPath, project, QueryError } from "./query.ts";
import { ruleAllows, signToken, verifyToken } from "./auth.ts";

Deno.test("igualdad simple como parámetro", () => {
  const p: unknown[] = [];
  const sql = compileWhere({ project_id: "abc" }, p);
  assertEquals(p, ['"abc"']);
  assertEquals(sql.includes("data->'project_id' = $1::text::jsonb"), true);
});

Deno.test("booleanos y fechas viajan como texto JSON", () => {
  const p: unknown[] = [];
  compileWhere({ is_current: true, n: 3, at: new Date("2026-12-21T00:00:00Z") }, p);
  assertEquals(p, ["true", "3", '"2026-12-21T00:00:00.000Z"']);
});

Deno.test("$in, $or y campos anidados", () => {
  const p: unknown[] = [];
  const sql = compileWhere({ $or: [{ status: { $in: ["a", "b"] } }, { "params.package_id": "x" }] }, p);
  assertEquals(p.length, 3);
  assertEquals(sql.includes("data->'params'->'package_id'"), true);
  assertEquals(sql.includes(" OR "), true);
});

Deno.test("$in vacío no devuelve nada", () => {
  assertEquals(compileWhere({ id: { $in: [] } }, []).includes("false"), true);
});

Deno.test("nombres de campo con SQL se rechazan", () => {
  for (const bad of ["a'b", "a;drop", "a b", "", "a..b", "x)--"]) {
    assertThrows(() => fieldPath(bad), QueryError);
  }
  assertThrows(() => compileWhere({ "status'": 1 }, []), QueryError);
});

Deno.test("operadores desconocidos son error, no se ignoran", () => {
  assertThrows(() => compileWhere({ title: { $regex: "x" } }, []), QueryError);
  assertThrows(() => compileWhere({ $where: "1" }, []), QueryError);
});

Deno.test("orden estable con desempate por id", () => {
  assertEquals(compileSort("-created_date"), "data->'created_date' DESC NULLS LAST, id ASC");
  assertEquals(compileSort(null), "id ASC");
  assertEquals(compileSort("order,-n"), "data->'order' ASC NULLS FIRST, data->'n' DESC NULLS LAST, id ASC");
});

Deno.test("fields conserva id", () => {
  assertEquals(project({ id: "1", a: 1, b: 2 }, "a"), { id: "1", a: 1 });
});

const admin = { kind: "user" as const, user: { id: "u1", email: "a@x", role: "admin" as const } };
const user = { kind: "user" as const, user: { id: "u2", email: "b@x", role: "user" as const } };
const readRule = { $or: [{ user_condition: { role: "admin" } }, { user_condition: { role: "user" } }] };
const adminRule = { user_condition: { role: "admin" } };

Deno.test("reglas de acceso de ArGON", () => {
  assertEquals(ruleAllows(readRule, user), true);
  assertEquals(ruleAllows(adminRule, user), false);
  assertEquals(ruleAllows(adminRule, admin), true);
  assertEquals(ruleAllows(adminRule, { kind: "anonymous" }), false);
  assertEquals(ruleAllows(adminRule, { kind: "service" }), true);
  // Formas no soportadas: se niegan.
  assertEquals(ruleAllows({ "data.email": "{{user.email}}" }, admin), false);
  assertEquals(ruleAllows({}, admin), false);
});

Deno.test("tokens: firma, caducidad y manipulación", async () => {
  const secret = "s".repeat(40);
  const tok = await signToken(secret, user.user);
  assertEquals(await verifyToken(secret, tok), "u2");
  assertEquals(await verifyToken("t".repeat(40), tok), null);
  const [h, b, s] = tok.split(".");
  assertEquals(await verifyToken(secret, `${h}.${b}x.${s}`), null);
  const expired = await signToken(secret, user.user, -10);
  assertEquals(await verifyToken(secret, expired), null);
});
