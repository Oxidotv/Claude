// argon-api: el contrato REST de Base44 sobre PostgreSQL, para que ArGON corra en Rocky sin
// cambiar su código (el SDK oficial apunta aquí con serverUrl / cabecera Base44-Api-Url).
//
// Variables:
//   ARGON_APP_ID          id de la app (el mismo de Base44)
//   ARGON_DATABASE_URL    postgres://argon:...@127.0.0.1:5432/argon
//   ARGON_TOKEN_SECRET    firma de las sesiones (32+ caracteres aleatorios)
//   ARGON_SERVICE_TOKEN   token de "service role" para funciones y workers de Rocky
//   ARGON_READ_ONLY       "1" (fase 1): toda escritura responde 403
//   ARGON_API_PORT        8800 (solo escucha en 127.0.0.1)
//   ARGON_FUNCTIONS_URL   http://127.0.0.1:8801 (runner de funciones; vacío = 501)
//   ARGON_FILES_DIR       /files (archivos privados; en Rocky /mnt/argon_ssd/files)
//   ARGON_OLLAMA_URL      http://127.0.0.1:11434 · ARGON_TEXT_MODEL / ARGON_VISION_MODEL
import postgres from "npm:postgres@3.4.5";
import { compileSort, compileWhere, parseQueryParam, project, QueryError } from "./query.ts";
import { bearer, Caller, ruleAllows, sameSecret, User, verifyToken } from "./auth.ts";
import { createAuthRoutes } from "./auth_routes.ts";
import { createFiles, FileError } from "./files.ts";

type Entity = { name: string; table: string; rls: Record<string, unknown> };
type Ctx = { req: Request; url: URL; caller: Caller };

export class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export const MAX_LIMIT = 10000;
// Funciones que llaman los workers de Rocky con X-Worker-Key (nunca con sesión de usuario).
export const WORKER_FUNCTIONS = new Set([
  "workerPull", "workerProgress", "workerFinish", "workerShotUpdates",
  "ingestProjects", "ingestReport", "ingestManifest",
]);
const USER_PUBLIC = "id, email, full_name, role, created_date, updated_date";

export function newId(): string {
  const t = Math.floor(Date.now() / 1000).toString(16).padStart(8, "0");
  const r = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
  return t + r;
}

export function createApp(opts: {
  sql: ReturnType<typeof postgres>;
  appId: string;
  tokenSecret: string;
  serviceToken: string;
  readOnly: boolean;
  functionsUrl?: string;
  files?: ReturnType<typeof createFiles>;
}) {
  const { sql, appId, tokenSecret, serviceToken, readOnly } = opts;
  const functionsUrl = opts.functionsUrl ?? "";
  const files = opts.files;
  let entities = new Map<string, Entity>();

  async function migrate() {
    await sql.unsafe(`
      CREATE TABLE IF NOT EXISTS app_user (
        id text PRIMARY KEY,
        email text NOT NULL UNIQUE,
        full_name text,
        role text NOT NULL CHECK (role IN ('admin','user')),
        password_hash text,
        totp_secret text,
        disabled boolean NOT NULL DEFAULT false,
        created_date timestamptz NOT NULL DEFAULT now(),
        updated_date timestamptz NOT NULL DEFAULT now()
      );
      ALTER TABLE app_user ADD COLUMN IF NOT EXISTS totp_pending text;
      ALTER TABLE app_user ADD COLUMN IF NOT EXISTS totp_last_step bigint;
      ALTER TABLE app_user ADD COLUMN IF NOT EXISTS reset_token_hash text;
      ALTER TABLE app_user ADD COLUMN IF NOT EXISTS reset_expires timestamptz;
      ALTER TABLE app_user ADD COLUMN IF NOT EXISTS last_login timestamptz;
      CREATE UNIQUE INDEX IF NOT EXISTS app_user_email_lower ON app_user (lower(email));`);
  }
  const auth = createAuthRoutes({ sql, secret: tokenSecret });

  async function loadEntities() {
    const rows = await sql`SELECT entity, table_name, schema FROM _entity_schema`;
    const next = new Map<string, Entity>();
    for (const r of rows) {
      next.set(r.entity, { name: r.entity, table: r.table_name, rls: (r.schema?.rls ?? {}) as Record<string, unknown> });
    }
    entities = next;
  }

  async function identify(req: Request): Promise<Caller> {
    const token = bearer(req.headers.get("Base44-Service-Authorization")) || bearer(req.headers.get("Authorization"));
    if (!token) return { kind: "anonymous" };
    if (serviceToken && sameSecret(token, serviceToken)) return { kind: "service" };
    const uid = await verifyToken(tokenSecret, token);
    if (!uid) throw new HttpError(401, "Sesión no válida o caducada");
    const [u] = await sql`SELECT id, email, full_name, role FROM app_user WHERE id = ${uid} AND NOT disabled`;
    if (!u) throw new HttpError(401, "Usuario no válido");
    return { kind: "user", user: u as unknown as User };
  }

  function entityOr404(name: string): Entity {
    const e = entities.get(name);
    if (!e) throw new HttpError(404, `Entidad desconocida: ${name}`);
    return e;
  }

  function check(e: Entity, action: "read" | "create" | "update" | "delete", caller: Caller) {
    if (action !== "read" && readOnly) throw new HttpError(403, "ArGON en Rocky es una copia de solo lectura (fase 1)");
    if (caller.kind === "anonymous") throw new HttpError(401, "Inicia sesión");
    if (!ruleAllows(e.rls?.[action], caller)) throw new HttpError(403, `Sin permiso para ${action} en ${e.name}`);
  }

  const t = (e: Entity) => `"${e.table}"`;

  async function select(e: Entity, query: unknown, sort: unknown, limit: number, skip: number) {
    const params: unknown[] = [];
    const where = compileWhere(query, params);
    const order = compileSort(sort);
    params.push(limit, skip);
    const rows = await sql.unsafe(
      `SELECT data FROM ${t(e)} WHERE ${where} ORDER BY ${order} LIMIT $${params.length - 1} OFFSET $${params.length}`,
      params as never[],
    );
    return rows.map((r) => r.data as Record<string, unknown>);
  }

  async function count(e: Entity, query: unknown) {
    const params: unknown[] = [];
    const where = compileWhere(query, params);
    const [r] = await sql.unsafe(`SELECT count(*)::int AS n FROM ${t(e)} WHERE ${where}`, params as never[]);
    return r.n as number;
  }

  async function getOne(e: Entity, id: string) {
    const [r] = await sql.unsafe(`SELECT data FROM ${t(e)} WHERE id = $1`, [id]);
    if (!r) throw new HttpError(404, `${e.name} ${id} no existe`);
    return r.data;
  }

  const stamp = () => new Date().toISOString();

  async function insert(e: Entity, body: Record<string, unknown>, caller: Caller) {
    const now = stamp();
    const author = caller.kind === "user" ? caller.user : null;
    const record = {
      ...body,
      id: newId(),
      created_date: now,
      updated_date: now,
      created_by: author?.email ?? null,
      created_by_id: author?.id ?? null,
    };
    await sql.unsafe(
      `INSERT INTO ${t(e)} (id, created_date, updated_date, created_by, data) VALUES ($1, $2, $2, $3, $4::jsonb)`,
      [record.id, now, record.created_by, record] as never[],
    );
    return record;
  }

  const PROTECTED = ["id", "created_date", "created_by", "created_by_id"];
  async function patch(e: Entity, id: string, body: Record<string, unknown>) {
    const clean = Object.fromEntries(Object.entries(body).filter(([k]) => !PROTECTED.includes(k)));
    const now = stamp();
    clean.updated_date = now;
    const [r] = await sql.unsafe(
      `UPDATE ${t(e)} SET data = data || $2::jsonb, updated_date = $3 WHERE id = $1 RETURNING data`,
      [id, clean, now] as never[],
    );
    if (!r) throw new HttpError(404, `${e.name} ${id} no existe`);
    return r.data;
  }

  async function body(req: Request): Promise<unknown> {
    try {
      return await req.json();
    } catch {
      throw new HttpError(400, "Cuerpo JSON no válido");
    }
  }
  const asObject = (v: unknown) => {
    if (!v || typeof v !== "object" || Array.isArray(v)) throw new HttpError(400, "Se esperaba un objeto");
    return v as Record<string, unknown>;
  };
  const intParam = (url: URL, name: string, def: number, max: number) => {
    const raw = url.searchParams.get(name);
    if (raw === null || raw === "") return def;
    const n = Number(raw);
    if (!Number.isInteger(n) || n < 0) throw new HttpError(400, `${name} no válido`);
    return Math.min(n, max);
  };
  const encodeCursor = (offset: number) => btoa(JSON.stringify({ o: offset }));
  const decodeCursor = (c: string | null) => {
    if (!c) return 0;
    try {
      const o = JSON.parse(atob(c)).o;
      if (Number.isInteger(o) && o >= 0) return o;
    } catch { /* abajo */ }
    throw new HttpError(400, "cursor no válido");
  };

  // ---------------------------------------------------------------- usuarios
  async function userRoutes(ctx: Ctx, rest: string[]): Promise<Response> {
    const { req, caller } = ctx;
    if (rest[0] === "me" && rest.length === 1) {
      if (caller.kind !== "user") throw new HttpError(401, "Inicia sesión");
      if (req.method === "GET") {
        const [u] = await sql.unsafe(`SELECT ${USER_PUBLIC} FROM app_user WHERE id = $1`, [caller.user.id]);
        return Response.json(u);
      }
      throw new HttpError(readOnly ? 403 : 405, "No disponible");
    }
    if (req.method === "GET" && rest.length === 0) {
      if (!(caller.kind === "service" || (caller.kind === "user" && caller.user.role === "admin"))) {
        throw new HttpError(403, "Solo administradores");
      }
      return Response.json(await sql.unsafe(`SELECT ${USER_PUBLIC} FROM app_user ORDER BY email`));
    }
    throw new HttpError(404, "No encontrado");
  }

  // ---------------------------------------------------------------- entidades
  async function entityRoutes(ctx: Ctx, name: string, rest: string[]): Promise<Response> {
    const { req, url, caller } = ctx;
    if (name === "User") return userRoutes(ctx, rest);
    const e = entityOr404(name);
    const m = req.method;
    const [a, b] = rest;

    if (m === "GET" && rest.length === 0) {
      check(e, "read", caller);
      const rows = await select(e, parseQueryParam(url.searchParams.get("q")), url.searchParams.get("sort"),
        intParam(url, "limit", MAX_LIMIT, MAX_LIMIT), intParam(url, "skip", 0, Number.MAX_SAFE_INTEGER));
      const fields = url.searchParams.get("fields");
      return Response.json(rows.map((r) => project(r, fields)));
    }
    if (m === "GET" && a === "v2" && b === "list") {
      check(e, "read", caller);
      if (url.searchParams.has("distinct")) throw new HttpError(400, "distinct no está soportado");
      const limit = Math.max(1, intParam(url, "limit", 100, 5000));
      const offset = decodeCursor(url.searchParams.get("cursor"));
      const rows = await select(e, parseQueryParam(url.searchParams.get("q")), url.searchParams.get("sort"), limit + 1, offset);
      const hasMore = rows.length > limit;
      const fields = url.searchParams.get("fields");
      return Response.json({
        items: rows.slice(0, limit).map((r) => project(r, fields)),
        has_more: hasMore,
        next_cursor: hasMore ? encodeCursor(offset + limit) : null,
      });
    }
    if (m === "GET" && a === "count" && rest.length === 1) {
      check(e, "read", caller);
      return Response.json({ count: await count(e, parseQueryParam(url.searchParams.get("q"))) });
    }
    if (m === "GET" && rest.length === 1) {
      check(e, "read", caller);
      return Response.json(await getOne(e, a));
    }
    if (m === "POST" && rest.length === 0) {
      check(e, "create", caller);
      return Response.json(await insert(e, asObject(await body(req)), caller));
    }
    if (m === "POST" && a === "bulk" && rest.length === 1) {
      check(e, "create", caller);
      const list = await body(req);
      if (!Array.isArray(list)) throw new HttpError(400, "Se esperaba una lista");
      const out = await sql.begin(async () => {
        const created = [];
        for (const item of list) created.push(await insert(e, asObject(item), caller));
        return created;
      });
      return Response.json(out);
    }
    if (m === "PUT" && a === "bulk" && rest.length === 1) {
      check(e, "update", caller);
      const list = await body(req);
      if (!Array.isArray(list)) throw new HttpError(400, "Se esperaba una lista");
      const out = [];
      for (const item of list) {
        const o = asObject(item);
        if (typeof o.id !== "string") throw new HttpError(400, "Cada elemento necesita id");
        out.push(await patch(e, o.id, o));
      }
      return Response.json(out);
    }
    if (m === "PATCH" && a === "update-many" && rest.length === 1) {
      check(e, "update", caller);
      const { query, data } = asObject(await body(req));
      const params: unknown[] = [];
      const where = compileWhere(query, params);
      const clean = { ...asObject(data), updated_date: stamp() };
      for (const k of PROTECTED) delete (clean as Record<string, unknown>)[k];
      params.push(clean);
      const r = await sql.unsafe(
        `UPDATE ${t(e)} SET data = data || $${params.length}::jsonb, updated_date = now() WHERE ${where}`,
        params as never[],
      );
      return Response.json({ updated: r.count });
    }
    if (m === "PUT" && rest.length === 1) {
      check(e, "update", caller);
      return Response.json(await patch(e, a, asObject(await body(req))));
    }
    if (m === "DELETE" && rest.length === 1) {
      check(e, "delete", caller);
      const r = await sql.unsafe(`DELETE FROM ${t(e)} WHERE id = $1`, [a]);
      if (!r.count) throw new HttpError(404, `${e.name} ${a} no existe`);
      return Response.json({ success: true });
    }
    if (m === "DELETE" && rest.length === 0) {
      check(e, "delete", caller);
      const query = await body(req);
      if (!query || typeof query !== "object" || Object.keys(query).length === 0) {
        throw new HttpError(400, "deleteMany necesita una consulta no vacía");
      }
      const params: unknown[] = [];
      const r = await sql.unsafe(`DELETE FROM ${t(e)} WHERE ${compileWhere(query, params)}`, params as never[]);
      return Response.json({ deleted: r.count });
    }
    throw new HttpError(404, "Ruta no encontrada");
  }

  async function handle(req: Request): Promise<Response> {
    const url = new URL(req.url);
    try {
      if (url.pathname === "/health") {
        await sql`SELECT 1`;
        return Response.json({ ok: true, entities: entities.size, read_only: readOnly });
      }
      const parts = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
      // Workers de Rocky (miniaturas, CPP, Ingest): llaman /functions/<nombre> con su clave,
      // como antes en Base44. Solo estas funciones; la clave la comprueba la propia función.
      if (parts[0] === "functions" && parts.length === 2 && WORKER_FUNCTIONS.has(parts[1]) && functionsUrl) {
        if (req.method !== "POST") throw new HttpError(405, "Método no permitido");
        const key = req.headers.get("X-Worker-Key") ?? "";
        if (!key) throw new HttpError(401, "Falta la clave del worker");
        const headers = new Headers({ "X-Argon-Internal": serviceToken, "X-Worker-Key": key });
        const type = req.headers.get("content-type");
        if (type) headers.set("content-type", type);
        const res = await fetch(`${functionsUrl}/run/${parts[1]}`, { method: "POST", headers, body: await req.arrayBuffer() });
        return new Response(res.body, { status: res.status, headers: { "content-type": res.headers.get("content-type") ?? "application/json" } });
      }
      // /api/apps/{appId}/entities/{Entity}/...
      if (parts[0] !== "api" || parts[1] !== "apps") throw new HttpError(404, "Ruta no encontrada");
      if (req.method === "GET" && parts.join("/") === `api/apps/public/login-info/by-id/${appId}`) {
        return Response.json(auth.loginInfo());
      }
      if (parts[2] !== appId) throw new HttpError(404, "App desconocida");
      // Enlace firmado: no necesita sesión, la firma y la caducidad bastan.
      if (files && req.method === "GET" && parts[3] === "files" && parts[4] === "signed") {
        return await files.serveSigned(url, parts.slice(5));
      }
      if (parts[3] === "auth") return await auth.handle(req, parts.slice(4));
      const caller = await identify(req);
      const ctx = { req, url, caller };
      if (parts[3] === "entities" && parts[4]) return await entityRoutes(ctx, parts[4], parts.slice(5));
      if (files && parts[3] === "integration-endpoints" && parts[4] === "Core" && parts[5] && parts.length === 6) {
        return await files.handle(req, caller, parts[5]);
      }
      if (parts[3] === "functions" && parts[4] && parts.length === 5 && functionsUrl) {
        if (req.method !== "POST") throw new HttpError(405, "Método no permitido");
        if (caller.kind === "anonymous") throw new HttpError(401, "Inicia sesión");
        if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(parts[4])) throw new HttpError(404, "Función desconocida");
        // Al runner solo pasa la sesión del usuario, nunca un token de servicio que venga de fuera.
        const headers = new Headers({ "X-Argon-Internal": serviceToken });
        const type = req.headers.get("content-type");
        if (type) headers.set("content-type", type);
        if (caller.kind === "user") headers.set("authorization", req.headers.get("Authorization") ?? "");
        const res = await fetch(`${functionsUrl}/run/${parts[4]}`, { method: "POST", headers, body: await req.arrayBuffer() });
        return new Response(res.body, { status: res.status, headers: { "content-type": res.headers.get("content-type") ?? "application/json" } });
      }
      throw new HttpError(501, `Aún no disponible en Rocky: /${parts.slice(3).join("/")}`);
    } catch (err) {
      if (err instanceof HttpError || err instanceof QueryError || err instanceof FileError) {
        return Response.json({ message: err.message, detail: err.message }, { status: (err as HttpError).status });
      }
      console.error(err);
      return Response.json({ message: "Error interno" }, { status: 500 });
    }
  }

  return { migrate, loadEntities, handle };
}

if (import.meta.main) {
  const env = (k: string, def = "") => Deno.env.get(k) ?? def;
  const need = ["ARGON_APP_ID", "ARGON_DATABASE_URL", "ARGON_TOKEN_SECRET"];
  for (const k of need) if (!env(k)) throw new Error(`Falta ${k}`);
  if (env("ARGON_TOKEN_SECRET").length < 32) throw new Error("ARGON_TOKEN_SECRET debe tener 32+ caracteres");
  const sql = postgres(env("ARGON_DATABASE_URL"), { max: 10, onnotice: () => {} });
  const app = createApp({
    sql,
    appId: env("ARGON_APP_ID"),
    tokenSecret: env("ARGON_TOKEN_SECRET"),
    serviceToken: env("ARGON_SERVICE_TOKEN"),
    readOnly: env("ARGON_READ_ONLY", "1") !== "0",
    functionsUrl: env("ARGON_FUNCTIONS_URL"),
    files: createFiles({
      dir: env("ARGON_FILES_DIR", "/files"),
      appId: env("ARGON_APP_ID"),
      secret: env("ARGON_TOKEN_SECRET"),
      readOnly: env("ARGON_READ_ONLY", "1") !== "0",
      ollamaUrl: env("ARGON_OLLAMA_URL", "http://127.0.0.1:11434"),
      textModel: env("ARGON_TEXT_MODEL", "qwen2.5:14b"),
      visionModel: env("ARGON_VISION_MODEL", "qwen2.5vl:7b"),
    }),
  });
  await app.migrate();
  await app.loadEntities();
  const port = Number(env("ARGON_API_PORT", "8800"));
  Deno.serve({ hostname: "127.0.0.1", port }, app.handle);
}
