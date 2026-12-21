// Login con contraseña + MFA obligatorio (app de autenticación), con el mismo contrato que
// usan las pantallas de ArGON (src/lib/authMfa.js y authMfaFlow.js):
//   POST auth/login                 {email, password}  -> {mfa_required, mfa_session_token, next_step, mfa_methods}
//   POST auth/mfa/verify            {code, method}     -> {access_token} | {mfa_management_token}
//   POST auth/mfa/totp/setup                           -> {secret_formatted, qr_code}
//   POST auth/mfa/totp/verify       {code}             -> {access_token} (+ management)
//   GET  auth/mfa/status                               -> {methods}
//   POST auth/reset-password        {reset_token, new_password}
//   GET  /api/apps/public/login-info/by-id/<app>       -> opciones de login
// No hay registro abierto, ni SMS, ni Google: las cuentas las crea un admin (users.ts) y cada
// persona pone su contraseña con un enlace de un solo uso.
import type postgres from "npm:postgres@3.4.5";
import { bearer, readToken, signToken } from "./auth.ts";
import {
  checkPassword,
  checkTotp,
  hashPassword,
  Limiter,
  newTotpSecret,
  passwordProblem,
  seal,
  sha256Hex,
  totpSetup,
  unseal,
} from "./accounts.ts";

export class AuthError extends Error {
  constructor(public status: number, message: string, public retryAfter?: number) {
    super(message);
  }
}

const MFA_TTL = 10 * 60;
const SESSION_TTL = 12 * 3600;
const MAX_CODE_TRIES = 5;

export function createAuthRoutes(opts: { sql: ReturnType<typeof postgres>; secret: string; appName?: string }) {
  const { sql, secret } = opts;
  const loginByEmail = new Limiter(10, 15 * 60_000);
  const loginByIp = new Limiter(30, 15 * 60_000);
  const codesByUser = new Limiter(10, 15 * 60_000);
  const triesByChallenge = new Map<string, number>();

  const clientIp = (req: Request) => req.headers.get("X-Forwarded-For")?.split(",")[0].trim() || "local";
  const json = async (req: Request) => {
    try {
      const v = await req.json();
      return v && typeof v === "object" ? v as Record<string, unknown> : {};
    } catch {
      return {};
    }
  };

  async function userById(id: string) {
    const [u] = await sql`SELECT * FROM app_user WHERE id = ${id} AND NOT disabled`;
    if (!u) throw new AuthError(401, "La sesión ya no es válida. Inicia sesión de nuevo.");
    return u;
  }

  async function challengeFor(u: Record<string, unknown>, manage: boolean) {
    const enrolled = !!u.totp_secret;
    const step = enrolled ? "verify" : "enroll";
    return {
      mfa_required: true,
      mfa_session_token: await signToken(secret, { id: u.id as string }, MFA_TTL, "mfa", { step, manage }),
      next_step: step,
      mfa_methods: enrolled ? ["totp"] : [],
    };
  }

  async function finish(u: Record<string, unknown>, manage: boolean) {
    if (manage) {
      return { mfa_management_token: await signToken(secret, { id: u.id as string }, MFA_TTL, "mfa-manage") };
    }
    return { access_token: await signToken(secret, { id: u.id as string }, SESSION_TTL, "access") };
  }

  // Cuenta un intento de código para este desafío; al quinto, el desafío deja de valer.
  function spendTry(jti: string, userId: string) {
    const n = (triesByChallenge.get(jti) ?? 0) + 1;
    triesByChallenge.set(jti, n);
    if (triesByChallenge.size > 10000) triesByChallenge.delete(triesByChallenge.keys().next().value!);
    if (n > MAX_CODE_TRIES) throw new AuthError(401, "Demasiados códigos incorrectos. Inicia sesión de nuevo.");
    if (!codesByUser.hit(userId)) throw new AuthError(429, "Demasiados intentos. Espera unos minutos.", 900);
  }

  async function claims(req: Request, purposes: string[]) {
    const c = await readToken(secret, bearer(req.headers.get("Authorization")), purposes);
    if (!c) throw new AuthError(401, "El paso de verificación caducó. Inicia sesión de nuevo.");
    return c;
  }

  async function login(req: Request) {
    const body = await json(req);
    const email = typeof body.email === "string" ? body.email.trim().toLowerCase() : "";
    const password = typeof body.password === "string" ? body.password : "";
    if (!loginByIp.hit(clientIp(req)) || !loginByEmail.hit(email)) {
      throw new AuthError(429, "Demasiados intentos. Espera unos minutos.", 900);
    }
    const [u] = email ? await sql`SELECT * FROM app_user WHERE lower(email) = ${email}` : [];
    const ok = await checkPassword(password, (u?.password_hash as string) ?? null);
    if (!u || !ok || u.disabled) throw new AuthError(401, "Correo o contraseña incorrectos");
    loginByEmail.reset(email);
    const manage = req.headers.get("X-App-Mfa-Action") === "manage";
    return challengeFor(u, manage);
  }

  async function verify(req: Request) {
    const c = await claims(req, ["mfa"]);
    if (c.step !== "verify") throw new AuthError(400, "Primero configura la app de autenticación");
    const body = await json(req);
    if (body.method && body.method !== "totp") throw new AuthError(400, "Solo se usa la app de autenticación");
    const u = await userById(c.sub);
    spendTry(c.jti, u.id);
    if (!u.totp_secret) throw new AuthError(401, "Inicia sesión de nuevo");
    const step = await checkTotp(await unseal(secret, u.totp_secret), body.code, u.totp_last_step === null ? null : Number(u.totp_last_step));
    if (step === null) throw new AuthError(400, "Código incorrecto");
    await sql`UPDATE app_user SET totp_last_step = ${step}, last_login = now() WHERE id = ${u.id}`;
    triesByChallenge.delete(c.jti);
    return finish(u, !!c.manage);
  }

  async function setup(req: Request) {
    const c = await claims(req, ["mfa", "mfa-manage"]);
    if (c.pur === "mfa" && c.step !== "enroll") throw new AuthError(400, "Ya tienes una app de autenticación");
    const u = await userById(c.sub);
    const totp = newTotpSecret();
    await sql`UPDATE app_user SET totp_pending = ${await seal(secret, totp)} WHERE id = ${u.id}`;
    return totpSetup(totp, u.email);
  }

  async function confirm(req: Request) {
    const c = await claims(req, ["mfa", "mfa-manage"]);
    if (c.pur === "mfa" && c.step !== "enroll") throw new AuthError(400, "Ya tienes una app de autenticación");
    const u = await userById(c.sub);
    spendTry(c.jti, u.id);
    if (!u.totp_pending) throw new AuthError(400, "Primero genera el código QR");
    const pending = await unseal(secret, u.totp_pending);
    const step = await checkTotp(pending, (await json(req)).code, null);
    if (step === null) throw new AuthError(400, "Código incorrecto");
    await sql`UPDATE app_user SET totp_secret = totp_pending, totp_pending = NULL, totp_last_step = ${step},
              last_login = now(), updated_date = now() WHERE id = ${u.id}`;
    triesByChallenge.delete(c.jti);
    const manage = c.pur === "mfa-manage" || !!c.manage;
    return manage
      ? { ...(await finish(u, true)), ...(await finish(u, false)) }
      : finish(u, false);
  }

  async function status(req: Request) {
    const c = await claims(req, ["mfa-manage"]);
    const u = await userById(c.sub);
    return { methods: u.totp_secret ? ["totp"] : [], phone_hint: null };
  }

  async function resetPassword(req: Request) {
    const body = await json(req);
    const token = typeof body.reset_token === "string" ? body.reset_token : "";
    if (!loginByIp.hit(clientIp(req))) throw new AuthError(429, "Demasiados intentos. Espera unos minutos.", 900);
    const problem = passwordProblem(body.new_password);
    if (problem) throw new AuthError(400, problem);
    if (!token) throw new AuthError(400, "Enlace no válido");
    const [u] = await sql`SELECT id FROM app_user WHERE reset_token_hash = ${await sha256Hex(token)}
                          AND reset_expires > now() AND NOT disabled`;
    if (!u) throw new AuthError(400, "El enlace no es válido o ya caducó. Pide uno nuevo a un administrador.");
    await sql`UPDATE app_user SET password_hash = ${await hashPassword(body.new_password as string)},
              reset_token_hash = NULL, reset_expires = NULL, updated_date = now() WHERE id = ${u.id}`;
    return { success: true };
  }

  const loginInfo = () => ({
    app_name: opts.appName ?? "ArGON",
    auth_config: {
      mfa_policy: "required",
      enable_username_password: true,
      enable_google_login: false,
      enable_microsoft_login: false,
      enable_facebook_login: false,
      enable_apple_login: false,
      enable_sso_login: false,
    },
  });

  // parts: lo que sigue a /auth/
  async function handle(req: Request, parts: string[]): Promise<Response> {
    const route = `${req.method} ${parts.join("/")}`;
    try {
      let result: unknown;
      switch (route) {
        case "POST login": result = await login(req); break;
        case "POST mfa/verify": result = await verify(req); break;
        case "POST mfa/totp/setup": result = await setup(req); break;
        case "POST mfa/totp/verify": result = await confirm(req); break;
        case "GET mfa/status": result = await status(req); break;
        case "POST reset-password": result = await resetPassword(req); break;
        case "POST mfa/resend":
        case "POST mfa/sms/send-code":
        case "POST mfa/sms/verify":
          throw new AuthError(400, "En ArGON solo se usa la app de autenticación");
        case "POST register":
        case "POST reset-password-request":
        case "POST verify-otp":
        case "POST resend-otp":
          throw new AuthError(403, "Pide a un administrador de OXIDO que te dé acceso o un enlace nuevo");
        default:
          throw new AuthError(404, "No disponible en ArGON local");
      }
      return Response.json(result);
    } catch (err) {
      if (err instanceof AuthError) {
        const headers = err.retryAfter ? { "Retry-After": String(err.retryAfter) } : undefined;
        return Response.json({ message: err.message, detail: err.message, error: { message: err.message } }, { status: err.status, headers });
      }
      throw err;
    }
  }

  return { handle, loginInfo };
}
