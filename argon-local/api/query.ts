// Traduce las consultas de Base44 (objetos estilo Mongo) a SQL sobre la columna `data jsonb`.
// Todo valor va como parámetro ($n::jsonb); los nombres de campo se validan con una lista
// cerrada de caracteres. Lo que no se entiende es un error, nunca un filtro ignorado.

export class QueryError extends Error {
  status = 400;
}

const NAME = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const COMBINERS = new Set(["$or", "$and", "$nor"]);
const OPERATORS = new Set(["$eq", "$ne", "$in", "$nin", "$gt", "$gte", "$lt", "$lte", "$exists"]);

export function fieldPath(field: string): string {
  const parts = field.split(".");
  if (!parts.every((p) => NAME.test(p))) throw new QueryError(`Campo no válido: ${field}`);
  return "data" + parts.map((p) => `->'${p}'`).join("");
}

// Cada valor viaja como texto JSON y se convierte en el servidor. Pasarlo tal cual no sirve:
// postgres.js da tipo propio a booleanos y fechas (bool, timestamptz) y `bool::jsonb` falla.
function param(params: unknown[], value: unknown): string {
  params.push(JSON.stringify(value instanceof Date ? value.toISOString() : value));
  return `$${params.length}::text::jsonb`;
}

// Igualdad de Base44: un campo lista coincide si contiene el valor.
function equals(col: string, value: unknown, params: unknown[]): string {
  if (value === null) return `(${col} IS NULL OR ${col} = 'null'::jsonb)`;
  const p = param(params, value);
  return `(${col} = ${p} OR (jsonb_typeof(${col}) = 'array' AND ${col} @> jsonb_build_array(${p})))`;
}

const isOperatorObject = (v: unknown): v is Record<string, unknown> =>
  !!v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length > 0 &&
  Object.keys(v).every((k) => k.startsWith("$"));

function condition(field: string, value: unknown, params: unknown[]): string {
  const col = fieldPath(field);
  if (!isOperatorObject(value)) return equals(col, value, params);
  const parts: string[] = [];
  for (const [op, arg] of Object.entries(value)) {
    if (!OPERATORS.has(op)) throw new QueryError(`Operador no soportado: ${op}`);
    switch (op) {
      case "$eq":
        parts.push(equals(col, arg, params));
        break;
      case "$ne":
        parts.push(`NOT COALESCE(${equals(col, arg, params)}, false)`);
        break;
      case "$in":
      case "$nin": {
        if (!Array.isArray(arg)) throw new QueryError(`${op} necesita una lista`);
        const any = arg.length ? arg.map((v) => equals(col, v, params)).join(" OR ") : "false";
        parts.push(op === "$in" ? `COALESCE((${any}), false)` : `NOT COALESCE((${any}), false)`);
        break;
      }
      case "$exists":
        parts.push(arg ? `(${col} IS NOT NULL AND ${col} <> 'null'::jsonb)` : `(${col} IS NULL OR ${col} = 'null'::jsonb)`);
        break;
      default: {
        const sqlOp = { $gt: ">", $gte: ">=", $lt: "<", $lte: "<=" }[op]!;
        parts.push(`(${col} ${sqlOp} ${param(params, arg)})`);
      }
    }
  }
  return parts.join(" AND ");
}

export function compileWhere(query: unknown, params: unknown[]): string {
  if (query === undefined || query === null) return "TRUE";
  if (typeof query !== "object" || Array.isArray(query)) throw new QueryError("La consulta debe ser un objeto");
  const parts: string[] = [];
  for (const [key, value] of Object.entries(query as Record<string, unknown>)) {
    if (COMBINERS.has(key)) {
      if (!Array.isArray(value) || value.length === 0) throw new QueryError(`${key} necesita una lista no vacía`);
      const subs = value.map((q) => `(${compileWhere(q, params)})`);
      if (key === "$or") parts.push(`(${subs.join(" OR ")})`);
      else if (key === "$and") parts.push(`(${subs.join(" AND ")})`);
      else parts.push(`NOT (${subs.join(" OR ")})`);
    } else if (key.startsWith("$")) {
      throw new QueryError(`Operador no soportado: ${key}`);
    } else {
      parts.push(condition(key, value, params));
    }
  }
  return parts.length ? parts.join(" AND ") : "TRUE";
}

// "-created_date" o "order,-n". Siempre termina en id para que el orden sea estable.
export function compileSort(sort: unknown): string {
  const out: string[] = [];
  if (typeof sort === "string" && sort.trim()) {
    for (const raw of sort.split(",")) {
      const s = raw.trim();
      if (!s) continue;
      const desc = s.startsWith("-");
      const field = desc || s.startsWith("+") ? s.slice(1) : s;
      out.push(`${fieldPath(field)} ${desc ? "DESC NULLS LAST" : "ASC NULLS FIRST"}`);
    }
  } else if (sort !== undefined && sort !== null && sort !== "") {
    throw new QueryError("sort debe ser texto");
  }
  out.push("id ASC");
  return out.join(", ");
}

export function parseQueryParam(q: string | null): unknown {
  if (!q) return undefined;
  try {
    return JSON.parse(q);
  } catch {
    throw new QueryError("q no es JSON válido");
  }
}

export function project(record: Record<string, unknown>, fields: string | null): Record<string, unknown> {
  if (!fields) return record;
  const keep = new Set(fields.split(",").map((f) => f.trim()).filter(Boolean));
  keep.add("id");
  return Object.fromEntries(Object.entries(record).filter(([k]) => keep.has(k)));
}
