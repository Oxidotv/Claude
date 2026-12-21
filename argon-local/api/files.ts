// Archivos privados de ArGON en Rocky: las integraciones "Core" de Base44 que usa la app.
//   UploadPrivateFile          multipart "file" → { file_uri }
//   CreateFileSignedUrl        { file_uri, expires_in? } → { signed_url }
//   DeleteFile                 { file_uri } → { success }
//   ExtractDataFromUploadedFile { file_url, json_schema } → { status, output } (IA local, Ollama)
// Los archivos se guardan por su clave (file_uri) bajo ARGON_FILES_DIR. Las claves que ya
// existían en Base44 ("mp/private/...") se respetan: al copiarlos aquí con la misma clave,
// los registros importados siguen funcionando sin cambios.
import { Caller, sameSecret } from "./auth.ts";

export class FileError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export const MAX_UPLOAD = 200 * 1024 * 1024;
const KEY_RE = /^(?:[A-Za-z0-9][A-Za-z0-9._-]{0,120}\/){1,6}[A-Za-z0-9][A-Za-z0-9._-]{0,200}$/;

export function validKey(key: unknown): key is string {
  return typeof key === "string" && KEY_RE.test(key) && !key.split("/").some((p) => p === "." || p === "..");
}

// Nombre de archivo seguro, conservando la extensión.
export function cleanName(name: string): string {
  const base = name.split(/[\\/]/).pop() ?? "archivo";
  const clean = base.normalize("NFKD").replace(/[^\w.-]+/g, "_").replace(/^[._-]+/, "").slice(-120);
  return clean || "archivo";
}

const TYPES: Record<string, string> = {
  pdf: "application/pdf", srt: "text/plain; charset=utf-8", vtt: "text/vtt; charset=utf-8",
  txt: "text/plain; charset=utf-8", csv: "text/csv; charset=utf-8", xml: "application/xml",
  json: "application/json", edl: "text/plain; charset=utf-8", stl: "application/octet-stream",
  jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};
export const typeOf = (key: string) => TYPES[key.split(".").pop()?.toLowerCase() ?? ""] ?? "application/octet-stream";

async function hmac(secret: string, msg: string): Promise<string> {
  const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(msg)));
  return btoa(String.fromCharCode(...sig)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function createFiles(opts: {
  dir: string;
  appId: string;
  secret: string;
  readOnly: boolean;
  ollamaUrl: string;
  textModel: string;
  visionModel: string;
  now?: () => number;
}) {
  const { dir, appId, secret, readOnly } = opts;
  const now = opts.now ?? (() => Date.now());
  const pathOf = (key: string) => `${dir}/${key}`;
  const sign = (key: string, exp: number) => hmac(`${secret}:argon-file`, `${key}\n${exp}`);

  async function exists(key: string) {
    try {
      return (await Deno.stat(pathOf(key))).isFile;
    } catch {
      return false;
    }
  }

  // Dirección pública del archivo, según desde dónde se pidió (Caddy en :8443 o la red interna).
  function origin(req: Request): string {
    const url = new URL(req.url);
    const host = req.headers.get("host") ?? url.host;
    const proto = req.headers.get("x-forwarded-proto") === "https" ? "https" : url.protocol.replace(":", "");
    return `${proto}://${host}`;
  }

  const needUser = (c: Caller) => {
    if (c.kind === "anonymous") throw new FileError(401, "Inicia sesión");
  };
  const needAdmin = (c: Caller) => {
    needUser(c);
    if (c.kind === "user" && c.user.role !== "admin") throw new FileError(403, "Solo un administrador");
  };
  const needWrite = () => {
    if (readOnly) throw new FileError(403, "ArGON en Rocky es una copia de solo lectura (fase 1)");
  };

  async function upload(req: Request, caller: Caller) {
    needUser(caller);
    needWrite();
    const len = Number(req.headers.get("content-length") ?? "0");
    if (len > MAX_UPLOAD + 64 * 1024) throw new FileError(413, "Archivo demasiado grande (máx. 200 MB)");
    const form = await req.formData().catch(() => null);
    const file = form?.get("file");
    if (!(file instanceof File)) throw new FileError(400, "Falta el archivo");
    if (file.size > MAX_UPLOAD) throw new FileError(413, "Archivo demasiado grande (máx. 200 MB)");
    const id = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    const key = `rocky/private/${appId}/${id}_${cleanName(file.name)}`;
    await Deno.mkdir(pathOf(key).replace(/\/[^/]+$/, ""), { recursive: true });
    const tmp = `${pathOf(key)}.part`;
    await Deno.writeFile(tmp, file.stream(), { createNew: true, mode: 0o600 });
    await Deno.rename(tmp, pathOf(key));
    return { file_uri: key };
  }

  async function signedUrl(req: Request, caller: Caller, body: any) {
    needUser(caller);
    const key = body?.file_uri;
    if (!validKey(key)) throw new FileError(400, "file_uri no válido");
    if (!(await exists(key))) throw new FileError(404, "El archivo no está en Rocky (puede seguir en Base44)");
    const ttl = Math.min(Math.max(Number(body?.expires_in) || 300, 30), 3600);
    const exp = Math.floor(now() / 1000) + ttl;
    const q = `exp=${exp}&sig=${await sign(key, exp)}`;
    return { signed_url: `${origin(req)}/api/apps/${appId}/files/signed/${key.split("/").map(encodeURIComponent).join("/")}?${q}` };
  }

  async function serveSigned(url: URL, keyParts: string[]): Promise<Response> {
    const key = keyParts.join("/");
    const exp = Number(url.searchParams.get("exp"));
    const sig = url.searchParams.get("sig") ?? "";
    if (!validKey(key) || !Number.isFinite(exp)) throw new FileError(404, "Archivo no encontrado");
    if (exp < now() / 1000) throw new FileError(403, "El enlace caducó");
    const want = await sign(key, exp);
    if (!sameSecret(want, sig)) throw new FileError(403, "Enlace no válido");
    let f: Deno.FsFile;
    try {
      f = await Deno.open(pathOf(key), { read: true });
    } catch {
      throw new FileError(404, "Archivo no encontrado");
    }
    const size = (await f.stat()).size;
    const name = key.split("/").pop()!.replace(/^[0-9a-f]{16}_/, "");
    return new Response(f.readable, {
      headers: {
        "content-type": typeOf(key),
        "content-length": String(size),
        "content-disposition": `inline; filename="${name.replace(/"/g, "")}"`,
        "cache-control": "private, no-store",
        "x-content-type-options": "nosniff",
        "content-security-policy": "sandbox",
      },
    });
  }

  async function remove(caller: Caller, body: any) {
    needAdmin(caller);
    needWrite();
    const key = body?.file_uri;
    if (!validKey(key)) throw new FileError(400, "file_uri no válido");
    try {
      await Deno.remove(pathOf(key));
    } catch {
      throw new FileError(404, "Archivo no encontrado");
    }
    return { success: true };
  }

  // ---- Extracción con la IA local ----

  async function run(cmd: string, args: string[]): Promise<Uint8Array> {
    const out = await new Deno.Command(cmd, { args, stdout: "piped", stderr: "null" }).output();
    if (!out.success) throw new FileError(422, "No se pudo leer el documento");
    return out.stdout;
  }

  async function ollama(model: string, prompt: string, schema: unknown, images?: string[]) {
    const res = await fetch(`${opts.ollamaUrl}/api/generate`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        model,
        prompt,
        images,
        format: schema,
        stream: false,
        options: { temperature: 0, num_ctx: 32768 },
      }),
      signal: AbortSignal.timeout(15 * 60 * 1000),
    });
    if (!res.ok) throw new FileError(502, `La IA local respondió ${res.status}`);
    const data = await res.json();
    try {
      return JSON.parse(data.response);
    } catch {
      throw new FileError(502, "La IA local no devolvió datos válidos");
    }
  }

  const INSTRUCTIONS =
    "Extract the data from the document below into JSON that matches the given schema. " +
    "Copy names, numbers, timecodes and percentages exactly as written; never invent values; " +
    "use an empty string when a field is not in the document. Include every row, in reading order.";

  async function extract(caller: Caller, body: any) {
    needAdmin(caller);
    const key = body?.file_url ?? body?.file_uri;
    const schema = body?.json_schema;
    if (!validKey(key)) throw new FileError(400, "file_url no válido");
    if (!schema || typeof schema !== "object") throw new FileError(400, "Falta json_schema");
    if (!(await exists(key))) throw new FileError(404, "El archivo no está en Rocky (puede seguir en Base44)");
    const path = pathOf(key);
    const isPdf = typeOf(key) === "application/pdf";
    let text = "";
    if (isPdf) text = new TextDecoder().decode(await run("pdftotext", ["-layout", "-l", "60", path, "-"]));
    else if (typeOf(key).startsWith("text/") || /\.(csv|xml|json|edl)$/i.test(key)) text = await Deno.readTextFile(path);

    const started = Date.now();
    let output: unknown;
    let method: string;
    if (text.replace(/\s+/g, "").length >= 40) {
      method = `texto/${opts.textModel}`;
      output = await ollama(opts.textModel, `${INSTRUCTIONS}\n\nDOCUMENT:\n${text.slice(0, 90_000)}`, schema);
    } else if (isPdf || /\.(png|jpe?g)$/i.test(key)) {
      // PDF escaneado o imagen: se lee como imagen, página por página (máx. 8).
      method = `imagen/${opts.visionModel}`;
      const images: string[] = [];
      if (isPdf) {
        const tmp = await Deno.makeTempDir({ prefix: "argon-pdf-" });
        try {
          await run("pdftoppm", ["-r", "110", "-l", "8", "-png", path, `${tmp}/p`]);
          for (const e of [...Deno.readDirSync(tmp)].map((e) => e.name).sort()) {
            images.push(btoa(Array.from(await Deno.readFile(`${tmp}/${e}`), (b) => String.fromCharCode(b)).join("")));
          }
        } finally {
          await Deno.remove(tmp, { recursive: true }).catch(() => {});
        }
      } else {
        images.push(btoa(Array.from(await Deno.readFile(path), (b) => String.fromCharCode(b)).join("")));
      }
      output = await ollama(opts.visionModel, INSTRUCTIONS, schema, images);
    } else {
      throw new FileError(415, "Tipo de documento no soportado");
    }
    console.log(`extracción ${method} ${key.split("/").pop()} ${Date.now() - started}ms`);
    return { status: "success", output, details: method };
  }

  async function handle(req: Request, caller: Caller, name: string): Promise<Response> {
    if (req.method !== "POST") throw new FileError(405, "Método no permitido");
    if (name === "UploadPrivateFile") return Response.json(await upload(req, caller));
    const body = await req.json().catch(() => ({}));
    if (name === "CreateFileSignedUrl") return Response.json(await signedUrl(req, caller, body));
    if (name === "DeleteFile") return Response.json(await remove(caller, body));
    if (name === "ExtractDataFromUploadedFile") return Response.json(await extract(caller, body));
    throw new FileError(501, `Aún no disponible en Rocky: ${name}`);
  }

  return { handle, serveSigned, sign };
}
