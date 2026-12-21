// Prueba de extremo a extremo del login contra argon-api en Rocky, con las mismas llamadas que
// hacen las pantallas de ArGON. Crea una cuenta temporal y la borra al final.
import postgres from "npm:postgres@3.4.5";
import { createClient } from "npm:@base44/sdk@0.8.70";
import { base32Decode, currentStep, newResetToken, sha256Hex, totpAt } from "./accounts.ts";

const env = (k: string) => Deno.env.get(k) ?? "";
const API = `http://127.0.0.1:${env("ARGON_API_PORT") || "8800"}`;
const APP = env("ARGON_APP_ID");
const AUTH = `${API}/api/apps/${APP}/auth`;
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 2, onnotice: () => {} });

let failures = 0;
const check = (name: string, ok: boolean, extra = "") => {
  if (!ok) failures++;
  console.log(`${ok ? "OK " : "MAL"} ${name}${extra ? "  " + extra : ""}`);
};
async function post(path: string, body: unknown, token?: string, headers: Record<string, string> = {}) {
  const r = await fetch(`${AUTH}/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...headers },
    body: JSON.stringify(body ?? {}),
  });
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
const secretFrom = (formatted: string) => formatted.replace(/\s/g, "");
// Un código de un paso que todavía no se usó (el servidor rechaza reusar el mismo).
// Como una persona: si el código actual ya se usó, espera a que la app muestre el siguiente
// (el servidor solo acepta el paso actual ±1).
async function freshCode(secret: string, avoidStep?: number) {
  while (avoidStep !== undefined && currentStep() + 1 <= avoidStep) {
    await new Promise((r) => setTimeout(r, 1000));
  }
  const step = avoidStep !== undefined ? Math.max(currentStep(), avoidStep + 1) : currentStep();
  return { code: await totpAt(secret, step), step };
}

const stamp = Date.now().toString(16);
const email = `login-${stamp}@prueba.local`;
const id = `test-login-${stamp}`;
const password = "contraseña de prueba larga";
await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${id}, ${email}, 'Prueba login', 'user')`;

try {
  // 0. Opciones de login: sin Google, MFA obligatorio.
  const info = await (await fetch(`${API}/api/apps/public/login-info/by-id/${APP}`)).json();
  check("login-info", info.auth_config.mfa_policy === "required" && info.auth_config.enable_google_login === false);

  // 1. Sin contraseña todavía: no entra.
  check("sin contraseña no entra", (await post("login", { email, password })).status === 401);

  // 2. Enlace de un solo uso para poner la contraseña.
  const reset = newResetToken();
  await sql`UPDATE app_user SET reset_token_hash = ${await sha256Hex(reset)}, reset_expires = now() + interval '1 hour' WHERE id = ${id}`;
  check("contraseña corta rechazada", (await post("reset-password", { reset_token: reset, new_password: "corta" })).status === 400);
  check("poner contraseña", (await post("reset-password", { reset_token: reset, new_password: password })).status === 200);
  check("el enlace no sirve dos veces", (await post("reset-password", { reset_token: reset, new_password: password + "x" })).status === 400);

  // 3. Login: contraseña mala / buena.
  check("contraseña incorrecta = 401", (await post("login", { email, password: "no es esta contraseña" })).status === 401);
  const first = await post("login", { email: email.toUpperCase(), password });
  check("login pide configurar MFA", first.status === 200 && first.body.mfa_required && first.body.next_step === "enroll",
    JSON.stringify({ next_step: first.body.next_step }));
  const enrollToken = first.body.mfa_session_token as string;

  // El token del paso MFA no sirve para leer datos.
  const sneaky = createClient({ serverUrl: API, appId: APP, token: enrollToken });
  let blocked = false;
  try {
    await sneaky.entities.CcslShot.list("n", 1);
  } catch (e) {
    blocked = (e as { status?: number }).status === 401;
  }
  check("token de MFA no abre datos", blocked);
  check("no se puede saltar a verify sin configurar", (await post("mfa/verify", { code: "000000", method: "totp" }, enrollToken)).status === 400);

  // 4. Configurar la app de autenticación (QR) y confirmar con un código.
  const setup = await post("mfa/totp/setup", {}, enrollToken);
  check("QR de configuración", setup.status === 200 && setup.body.qr_code?.startsWith("data:image/svg+xml") && !!setup.body.secret_formatted);
  const secret = secretFrom(setup.body.secret_formatted);
  check("el secreto se guarda cifrado", !!(await sql`SELECT 1 FROM app_user WHERE id = ${id} AND totp_pending LIKE 'v1:%'`).length);
  check("código incorrecto al configurar", (await post("mfa/totp/verify", { code: "000000" }, enrollToken)).status === 400);
  const c1 = await freshCode(secret);
  const enrolled = await post("mfa/totp/verify", { code: c1.code }, enrollToken);
  check("configurar MFA da sesión", enrolled.status === 200 && typeof enrolled.body.access_token === "string");

  // 5. Con la sesión: el SDK funciona como en Base44.
  const client = createClient({ serverUrl: API, appId: APP, token: enrolled.body.access_token });
  const me: any = await client.auth.me();
  check("auth.me con la sesión", me.email === email && !("totp_secret" in me) && !("password_hash" in me));
  check("lee datos con la sesión", (await client.entities.CcslShot.list("n", 1)).length === 1);

  // 6. Segundo login: ahora pide código, sin reusar el anterior.
  const second = await post("login", { email, password });
  check("segundo login pide código", second.body.next_step === "verify" && second.body.mfa_methods?.[0] === "totp");
  const t2 = second.body.mfa_session_token as string;
  check("el mismo código no se reusa", (await post("mfa/verify", { code: c1.code, method: "totp" }, t2)).status === 400);
  check("no se puede reconfigurar desde el login", (await post("mfa/totp/setup", {}, t2)).status === 400);
  const c2 = await freshCode(secret, c1.step);
  // Si el siguiente paso aún no llega, el servidor acepta ±1 paso.
  const ok2 = await post("mfa/verify", { code: c2.code, method: "totp" }, t2);
  check("código correcto da sesión", ok2.status === 200 && typeof ok2.body.access_token === "string");
  check("el código ya no sirve otra vez", (await post("mfa/verify", { code: c2.code, method: "totp" }, t2)).status === 400);

  // 7. Gestión de MFA (cambiar de teléfono) con un login aparte.
  const manage = await post("login", { email, password }, undefined, { "X-App-Mfa-Action": "manage" });
  const c3 = await freshCode(secret, c2.step);
  const grant = await post("mfa/verify", { code: c3.code, method: "totp" }, manage.body.mfa_session_token);
  check("gestión: verify da permiso de gestión, no sesión", !!grant.body.mfa_management_token && !grant.body.access_token, `${grant.status} ${grant.body.message ?? ""}`);
  const st = await fetch(`${AUTH}/mfa/status`, { headers: { Authorization: `Bearer ${grant.body.mfa_management_token}` } });
  check("gestión: estado", (await st.json()).methods?.[0] === "totp");

  // 8. Demasiados códigos malos: el desafío se cierra.
  const third = await post("login", { email, password });
  const t3 = third.body.mfa_session_token as string;
  let last = 0;
  for (let i = 0; i < 6; i++) last = (await post("mfa/verify", { code: "111111", method: "totp" }, t3)).status;
  check("5 códigos malos cierran el desafío", last === 401);

  const blockedNow = await post("mfa/verify", { code: "222222", method: "totp" }, (await post("login", { email, password })).body.mfa_session_token);
  check("después, el límite por cuenta frena más intentos", blockedNow.status === 429);
  // 9. Rutas cerradas.
  check("sin registro abierto", (await post("register", { email: "x@y.z", password })).status === 403);
  check("sin SMS", (await post("mfa/sms/send-code", { phone_number: "1" }, t2)).status === 400);
  void base32Decode;
} finally {
  await sql`DELETE FROM app_user WHERE id = ${id}`;
  await sql.end();
}
console.log(failures ? `\n${failures} FALLOS` : "\nTODO OK");
Deno.exit(failures ? 1 : 0);
