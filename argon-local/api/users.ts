// Cuentas de ArGON local (las corre un admin en Rocky; no hay registro abierto).
//   add <correo> <admin|user> "<Nombre>"   crea la cuenta y da un enlace para poner contraseña
//   name <correo> "<Nombre>"                cambia el nombre (sale como Operator en los reportes)
//   link <correo>                           enlace nuevo (olvidó la contraseña)
//   reset-mfa <correo>                      borra su app de autenticación: la configura al entrar
//   disable <correo> | enable <correo>
//   list
// El enlace vale 48 h y un solo uso. Se muestra solo en esta terminal: mándalo por un canal
// privado; nadie más conoce la contraseña que la persona elija.
import postgres from "npm:postgres@3.4.5";
import { newResetToken, sha256Hex } from "./accounts.ts";
import { newId } from "./server.ts";

const env = (k: string, d = "") => Deno.env.get(k) ?? d;
const sql = postgres(env("ARGON_DATABASE_URL"), { max: 1, onnotice: () => {} });
const publicUrl = env("ARGON_PUBLIC_URL", "https://argon.oxido.local").replace(/\/$/, "");
const [cmd, email, ...rest] = Deno.args;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

async function link(id: string) {
  const token = newResetToken();
  await sql`UPDATE app_user SET reset_token_hash = ${await sha256Hex(token)},
            reset_expires = now() + interval '48 hours', updated_date = now() WHERE id = ${id}`;
  console.log(`\nEnlace para poner la contraseña (48 h, un solo uso):\n  ${publicUrl}/reset-password?token=${token}\n`);
}

async function find(e: string) {
  const [u] = await sql`SELECT id, email FROM app_user WHERE lower(email) = ${e.toLowerCase()}`;
  if (!u) throw new Error(`No existe la cuenta ${e}`);
  return u;
}

try {
  await sql`SELECT 1 FROM app_user LIMIT 1`;
  switch (cmd) {
    case "add": {
      const [role, rawName = ""] = rest;
      const name = rawName.trim();
      if (!EMAIL.test(email ?? "")) throw new Error("Correo no válido");
      if (role !== "admin" && role !== "user") throw new Error("Rol: admin o user");
      // El nombre firma los reportes (Operator): sin él saldría el correo.
      if (!name) throw new Error('Falta el nombre: add <correo> <admin|user> "<Nombre Apellido>"');
      const id = newId();
      await sql`INSERT INTO app_user (id, email, full_name, role) VALUES (${id}, ${email.toLowerCase()}, ${name}, ${role})`;
      console.log(`Cuenta creada: ${email} (${role})`);
      await link(id);
      break;
    }
    case "name": {
      const name = rest.join(" ").trim();
      if (!name) throw new Error('Uso: name <correo> "<Nombre Apellido>"');
      const u = await find(email ?? "");
      await sql`UPDATE app_user SET full_name = ${name}, updated_date = now() WHERE id = ${u.id}`;
      console.log(`Nombre de ${u.email}: ${name}`);
      break;
    }
    case "link":
      await link((await find(email)).id);
      break;
    case "reset-mfa": {
      const u = await find(email);
      await sql`UPDATE app_user SET totp_secret = NULL, totp_pending = NULL, totp_last_step = NULL WHERE id = ${u.id}`;
      console.log(`MFA borrado para ${u.email}: configurará la app de autenticación al entrar.`);
      break;
    }
    case "disable":
    case "enable": {
      const u = await find(email);
      await sql`UPDATE app_user SET disabled = ${cmd === "disable"}, updated_date = now() WHERE id = ${u.id}`;
      console.log(`${u.email}: ${cmd === "disable" ? "desactivada" : "activada"}`);
      break;
    }
    case "list": {
      const rows = await sql`SELECT email, full_name, role, disabled, password_hash IS NOT NULL AS pw,
                             totp_secret IS NOT NULL AS mfa, last_login FROM app_user ORDER BY email`;
      for (const r of rows) {
        console.log(`${r.email.padEnd(32)} ${(r.full_name || "(sin nombre)").padEnd(24)} ${r.role.padEnd(5)} contraseña:${r.pw ? "sí" : "no"} mfa:${r.mfa ? "sí" : "no"}` +
          `${r.disabled ? " DESACTIVADA" : ""} último acceso: ${r.last_login?.toISOString() ?? "-"}`);
      }
      break;
    }
    default:
      console.log("Uso: users.ts add|link|reset-mfa|disable|enable|list ...");
  }
} catch (e) {
  console.error((e as Error).message);
  Deno.exitCode = 1;
} finally {
  await sql.end();
}
