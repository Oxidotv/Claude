import { assertEquals, assertNotEquals } from "jsr:@std/assert@1";
import {
  base32Decode,
  base32Encode,
  checkPassword,
  checkTotp,
  hashPassword,
  Limiter,
  passwordProblem,
  seal,
  totpAt,
  totpSetup,
  unseal,
} from "./accounts.ts";
import { readToken, signToken, verifyToken } from "./auth.ts";

// RFC 6238, apéndice B (SHA-1): secreto ASCII "12345678901234567890".
const RFC_SECRET = base32Encode(new TextEncoder().encode("12345678901234567890"));

Deno.test("TOTP: vectores del RFC 6238", async () => {
  assertEquals(RFC_SECRET, "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ");
  assertEquals(await totpAt(RFC_SECRET, Math.floor(59 / 30)), "287082");
  assertEquals(await totpAt(RFC_SECRET, Math.floor(1111111109 / 30)), "081804");
  assertEquals(await totpAt(RFC_SECRET, Math.floor(1234567890 / 30)), "005924");
  assertEquals(await totpAt(RFC_SECRET, Math.floor(2000000000 / 30)), "279037");
});

Deno.test("TOTP: ventana de ±30 s y sin reuso", async () => {
  const now = 1_700_000_000_000;
  const step = Math.floor(now / 30000);
  const code = await totpAt(RFC_SECRET, step);
  assertEquals(await checkTotp(RFC_SECRET, code, null, now), step);
  assertEquals(await checkTotp(RFC_SECRET, code, null, now + 30000), step); // un paso tarde: vale
  assertEquals(await checkTotp(RFC_SECRET, code, null, now + 90000), null); // muy tarde
  assertEquals(await checkTotp(RFC_SECRET, code, step, now), null); // ya usado
  assertEquals(await checkTotp(RFC_SECRET, "12345", null, now), null);
  assertEquals(await checkTotp(RFC_SECRET, 123456, null, now), null);
});

Deno.test("base32 ida y vuelta", () => {
  const bytes = crypto.getRandomValues(new Uint8Array(20));
  assertEquals(base32Decode(base32Encode(bytes)), bytes);
});

Deno.test("argon2id: verifica, rechaza y no acepta cuenta sin contraseña", async () => {
  const h = await hashPassword("una contraseña larga");
  assertEquals(h.startsWith("$argon2id$"), true);
  assertEquals(await checkPassword("una contraseña larga", h), true);
  assertEquals(await checkPassword("otra contraseña larga", h), false);
  assertEquals(await checkPassword("una contraseña larga", null), false);
  assertNotEquals(await hashPassword("x".repeat(12)), await hashPassword("x".repeat(12)));
});

Deno.test("reglas de contraseña", () => {
  assertEquals(passwordProblem("corta") !== null, true);
  assertEquals(passwordProblem("suficientemente larga"), null);
  assertEquals(passwordProblem(undefined) !== null, true);
});

Deno.test("secretos cifrados", async () => {
  const s = await seal("k".repeat(40), "JBSWY3DPEHPK3PXP");
  assertEquals(s.startsWith("v1:"), true);
  assertEquals(await unseal("k".repeat(40), s), "JBSWY3DPEHPK3PXP");
  let failed = false;
  try {
    await unseal("j".repeat(40), s);
  } catch {
    failed = true;
  }
  assertEquals(failed, true);
});

Deno.test("QR y secreto formateado", async () => {
  const r = await totpSetup(RFC_SECRET, "persona@oxido.tv");
  assertEquals(r.secret_formatted, "GEZD GNBV GY3T QOJQ GEZD GNBV GY3T QOJQ");
  assertEquals(r.qr_code.startsWith("data:image/svg+xml;base64,"), true);
});

Deno.test("tokens: un propósito no sirve por otro", async () => {
  const secret = "s".repeat(40);
  const mfa = await signToken(secret, { id: "u1" }, 600, "mfa", { step: "verify" });
  assertEquals(await verifyToken(secret, mfa), null);
  assertEquals((await readToken(secret, mfa, ["mfa"]))?.step, "verify");
  const access = await signToken(secret, { id: "u1" });
  assertEquals(await readToken(secret, access, ["mfa", "mfa-manage"]), null);
  assertEquals(await verifyToken(secret, access), "u1");
});

Deno.test("límite de intentos", () => {
  const l = new Limiter(2, 1000);
  assertEquals(l.hit("a", 0), true);
  assertEquals(l.hit("a", 1), true);
  assertEquals(l.hit("a", 2), false);
  assertEquals(l.hit("a", 2000), true);
});
