// Tokens firmados (JWT HS256) y reglas de acceso de los .jsonc de Base44.
// Cada token lleva un propósito: "access" (sesión), "mfa" (segundo paso del login),
// "mfa-manage" (cambiar los métodos de MFA). Uno no sirve por otro.

export type User = { id: string; email: string; full_name?: string; role: "admin" | "user" };
export type Caller = { kind: "anonymous" } | { kind: "user"; user: User } | { kind: "service" };
export type Claims = { sub: string; pur: string; exp: number; iat: number; jti: string; [k: string]: unknown };

const enc = new TextEncoder();
export const b64url = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const fromB64url = (s: string) =>
  Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));

export function sameSecret(a: string, b: string): boolean {
  const x = enc.encode(a), y = enc.encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

async function hmac(secret: string, data: string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

export async function signToken(
  secret: string,
  user: { id: string },
  ttlSeconds = 12 * 3600,
  purpose = "access",
  extra: Record<string, unknown> = {},
): Promise<string> {
  const now = Math.floor(Date.now() / 1000);
  const jti = b64url(crypto.getRandomValues(new Uint8Array(12)));
  const head = b64url(enc.encode(JSON.stringify({ alg: "HS256", typ: "JWT" })));
  const body = b64url(enc.encode(JSON.stringify({ ...extra, sub: user.id, pur: purpose, iat: now, exp: now + ttlSeconds, jti })));
  return `${head}.${body}.${b64url(await hmac(secret, `${head}.${body}`))}`;
}

// Devuelve las claims si la firma, la caducidad y el propósito son válidos.
export async function readToken(secret: string, token: string, purposes: string[]): Promise<Claims | null> {
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  const [head, body, sig] = parts;
  const expected = b64url(await hmac(secret, `${head}.${body}`));
  if (!sameSecret(sig, expected)) return null;
  try {
    const header = JSON.parse(new TextDecoder().decode(fromB64url(head)));
    if (header.alg !== "HS256") return null;
    const claims = JSON.parse(new TextDecoder().decode(fromB64url(body)));
    if (typeof claims.sub !== "string" || typeof claims.exp !== "number") return null;
    if (claims.exp < Math.floor(Date.now() / 1000)) return null;
    if (!purposes.includes(claims.pur)) return null;
    return claims as Claims;
  } catch {
    return null;
  }
}

export async function verifyToken(secret: string, token: string): Promise<string | null> {
  return (await readToken(secret, token, ["access"]))?.sub ?? null;
}

export const bearer = (value: string | null) => {
  const m = value?.match(/^Bearer\s+(.+)$/i);
  return m ? m[1].trim() : "";
};

// Reglas RLS de Base44. ArGON solo usa user_condition con $or/$and; cualquier otra forma
// se niega (falla cerrada) hasta que se implemente a propósito.
export function ruleAllows(rule: unknown, caller: Caller): boolean {
  if (caller.kind === "service") return true;
  if (caller.kind !== "user") return false;
  if (rule === undefined || rule === null) return true; // sin regla: cualquier usuario con sesión
  if (typeof rule !== "object" || Array.isArray(rule)) return false;
  const entries = Object.entries(rule as Record<string, unknown>);
  if (entries.length === 0) return false;
  return entries.every(([key, value]) => {
    if (key === "$or") return Array.isArray(value) && value.some((r) => ruleAllows(r, caller));
    if (key === "$and") return Array.isArray(value) && value.every((r) => ruleAllows(r, caller));
    if (key === "user_condition") {
      if (!value || typeof value !== "object") return false;
      const u = caller.user as Record<string, unknown>;
      return Object.entries(value as Record<string, unknown>).every(([k, v]) => u[k] === v);
    }
    return false;
  });
}
