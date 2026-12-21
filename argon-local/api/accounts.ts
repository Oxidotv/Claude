// Contraseñas (argon2id), códigos TOTP (RFC 6238), secretos cifrados y límites de intentos.
import { argon2id, argon2Verify } from "npm:hash-wasm@4.12.0";
import QRCode from "npm:qrcode@1.5.4";
import { b64url } from "./auth.ts";

export const MIN_PASSWORD = 12;

// ---------------------------------------------------------------- contraseñas
export async function hashPassword(password: string): Promise<string> {
  return await argon2id({
    password,
    salt: crypto.getRandomValues(new Uint8Array(16)),
    parallelism: 1,
    iterations: 3,
    memorySize: 65536, // 64 MiB
    hashLength: 32,
    outputType: "encoded",
  });
}

export async function checkPassword(password: string, hash: string | null): Promise<boolean> {
  // Sin hash se hace igual el trabajo, para no revelar por el tiempo qué correos existen.
  const target = hash ?? await dummyHash();
  let ok = false;
  try {
    ok = await argon2Verify({ password, hash: target });
  } catch {
    ok = false;
  }
  return ok && hash !== null;
}
let dummy: Promise<string> | undefined;
const dummyHash = () => (dummy ??= hashPassword(b64url(crypto.getRandomValues(new Uint8Array(24)))));

export function passwordProblem(password: unknown): string | null {
  if (typeof password !== "string") return "Contraseña no válida";
  if (password.length < MIN_PASSWORD) return `La contraseña debe tener al menos ${MIN_PASSWORD} caracteres`;
  if (password.length > 256) return "La contraseña es demasiado larga";
  return null;
}

// ---------------------------------------------------------------- TOTP
const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

export function base32Encode(bytes: Uint8Array): string {
  let bits = 0, value = 0, out = "";
  for (const b of bytes) {
    value = (value << 8) | b;
    bits += 8;
    while (bits >= 5) {
      out += B32[(value >>> (bits - 5)) & 31];
      bits -= 5;
    }
  }
  if (bits > 0) out += B32[(value << (5 - bits)) & 31];
  return out;
}

export function base32Decode(s: string): Uint8Array<ArrayBuffer> {
  const clean = s.toUpperCase().replace(/[^A-Z2-7]/g, "");
  let bits = 0, value = 0;
  const out: number[] = [];
  for (const ch of clean) {
    value = (value << 5) | B32.indexOf(ch);
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 255);
      bits -= 8;
    }
  }
  return new Uint8Array(out);
}

export async function totpAt(secretB32: string, step: number): Promise<string> {
  const counter = new Uint8Array(8);
  let x = step;
  for (let i = 7; i >= 0; i--) {
    counter[i] = x & 255;
    x = Math.floor(x / 256);
  }
  const key = await crypto.subtle.importKey("raw", base32Decode(secretB32), { name: "HMAC", hash: "SHA-1" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, counter));
  const o = mac[19] & 15;
  const code = ((mac[o] & 127) << 24 | mac[o + 1] << 16 | mac[o + 2] << 8 | mac[o + 3]) % 1_000_000;
  return code.toString().padStart(6, "0");
}

export const currentStep = (now = Date.now()) => Math.floor(now / 1000 / 30);

// Acepta el código del paso actual y del anterior/siguiente (desfase de reloj). Devuelve el
// paso usado para impedir reusar el mismo código (lastStep), o null si no vale.
export async function checkTotp(secretB32: string, code: unknown, lastStep: number | null, now = Date.now()): Promise<number | null> {
  if (typeof code !== "string" || !/^\d{6}$/.test(code.trim())) return null;
  const c = code.trim();
  const step = currentStep(now);
  for (const s of [step - 1, step, step + 1]) {
    if (lastStep !== null && s <= lastStep) continue;
    if ((await totpAt(secretB32, s)) === c) return s;
  }
  return null;
}

export function newTotpSecret(): string {
  return base32Encode(crypto.getRandomValues(new Uint8Array(20)));
}

export async function totpSetup(secretB32: string, email: string, issuer = "ArGON OXIDO") {
  const label = encodeURIComponent(`${issuer}:${email}`);
  const uri = `otpauth://totp/${label}?secret=${secretB32}&issuer=${encodeURIComponent(issuer)}&algorithm=SHA1&digits=6&period=30`;
  const svg: string = await QRCode.toString(uri, { type: "svg", margin: 1, errorCorrectionLevel: "M" });
  return {
    secret_formatted: secretB32.match(/.{1,4}/g)!.join(" "),
    qr_code: `data:image/svg+xml;base64,${btoa(svg)}`,
  };
}

// ---------------------------------------------------------------- secretos cifrados (AES-GCM)
async function aesKey(secret: string): Promise<CryptoKey> {
  const raw = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`argon-totp:${secret}`));
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}

export async function seal(secret: string, plain: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await aesKey(secret), new TextEncoder().encode(plain)));
  return `v1:${b64url(iv)}:${b64url(ct)}`;
}

export async function unseal(secret: string, sealed: string): Promise<string> {
  const [v, iv, ct] = sealed.split(":");
  if (v !== "v1" || !iv || !ct) throw new Error("Secreto cifrado no válido");
  const dec = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: dec(iv) }, await aesKey(secret), dec(ct));
  return new TextDecoder().decode(pt);
}

// ---------------------------------------------------------------- enlaces de un solo uso
export function newResetToken(): string {
  return b64url(crypto.getRandomValues(new Uint8Array(32)));
}

export async function sha256Hex(text: string): Promise<string> {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  return Array.from(d, (b) => b.toString(16).padStart(2, "0")).join("");
}

// ---------------------------------------------------------------- límite de intentos
export class Limiter {
  private hits = new Map<string, number[]>();
  constructor(private max: number, private windowMs: number) {}
  // true si todavía se permite; registra el intento.
  hit(key: string, now = Date.now()): boolean {
    const list = (this.hits.get(key) ?? []).filter((t) => now - t < this.windowMs);
    list.push(now);
    this.hits.set(key, list);
    if (this.hits.size > 10000) this.hits.delete(this.hits.keys().next().value!);
    return list.length <= this.max;
  }
  reset(key: string) {
    this.hits.delete(key);
  }
}
