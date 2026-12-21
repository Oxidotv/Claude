#!/usr/bin/env python3
"""Copia de solo lectura de ArGON (Base44) a PostgreSQL en Rocky. Fase 1 del plan de migración.

Pasos:
  1. Pide a ArGON la lista de entidades y todas sus páginas (función exportEntities,
     cabecera X-Worker-Key). Nada se escribe en Base44.
  2. Guarda lo recibido en JSONL (una línea por registro) en una carpeta con fecha: es la
     copia original, tal cual llegó, y se puede volver a cargar sin pedirla de nuevo.
  3. Crea, si faltan, una tabla por entidad: id, fechas, autor y el registro completo en
     `data jsonb`, con project_id / version_id / status como columnas indexadas.
  4. Carga cada entidad en una sola transacción (vacía la tabla y la llena: esta copia es
     un espejo de Base44 hasta el cambio de la fase 5).
  5. Comprueba, entidad por entidad, que el número de registros coincide y que cada
     registro leído de PostgreSQL es idéntico al recibido.

Sin dependencias fuera de la biblioteca estándar: habla con PostgreSQL con `psql` dentro
del contenedor (podman exec argon-db).

Uso:
  python3.12 import_base44.py                 # exportar de ArGON + cargar + verificar
  python3.12 import_base44.py --from DIR      # recargar una exportación ya guardada
  python3.12 import_base44.py --export-only
Variables: ARGON_FUNCTIONS_URL, ARGON_WORKER_KEY (las mismas del worker),
  ARGON_EXPORT_DIR (por defecto /mnt/argon_ssd/exports), ARGON_ENTITIES_DIR (los .jsonc),
  ARGON_DB_CONTAINER (argon-db), ARGON_DB_USER / ARGON_DB_NAME (argon).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PAGE = 500
PROMOTED = ("project_id", "version_id", "status")


# ---------------------------------------------------------------- nombres y esquemas

def table_name(entity: str) -> str:
    """CcslShot -> ccsl_shot. Solo letras y números: nunca entra texto libre al SQL."""
    if not re.fullmatch(r"[A-Z][A-Za-z0-9]{0,63}", entity):
        raise ValueError(f"Nombre de entidad no válido: {entity!r}")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", entity).lower()


def strip_jsonc(text: str) -> str:
    """Quita comentarios // y /* */ sin tocar lo que está dentro de cadenas (p. ej. URLs)."""
    out, i, n = [], 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(ch)
            i += 1
    # Comas finales permitidas en JSONC.
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def load_schemas(entities_dir: Path | None) -> dict[str, dict]:
    schemas: dict[str, dict] = {}
    if not entities_dir or not entities_dir.is_dir():
        return schemas
    for path in sorted(entities_dir.glob("*.jsonc")):
        schemas[path.stem] = json.loads(strip_jsonc(path.read_text(encoding="utf-8")))
    return schemas


def canonical(record: dict) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(records: list[dict]) -> str:
    h = hashlib.sha256()
    for line in sorted(canonical(r) for r in records):
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


# ---------------------------------------------------------------- ArGON (Base44)

class Argon:
    def __init__(self, functions_url: str, worker_key: str, timeout: int = 120):
        if not functions_url or not worker_key:
            raise SystemExit("Faltan ARGON_FUNCTIONS_URL o ARGON_WORKER_KEY")
        self.url = functions_url.rstrip("/")
        self.key = worker_key
        self.timeout = timeout

    def call(self, body: dict) -> dict:
        data = json.dumps(body).encode()
        for attempt in range(4):
            req = urllib.request.Request(
                f"{self.url}/exportEntities", data=data, method="POST",
                headers={"Content-Type": "application/json", "X-Worker-Key": self.key},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read())
            except urllib.error.HTTPError as err:
                detail = err.read()[:300].decode("utf-8", "replace")
                if err.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise SystemExit(f"ArGON respondió {err.code}: {detail}")
            except urllib.error.URLError as err:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise SystemExit(f"No se pudo llegar a ArGON: {err.reason}")
            if not payload.get("ok"):
                raise SystemExit(f"ArGON: {payload.get('error')}")
            return payload
        raise SystemExit("ArGON no respondió")

    def entities(self) -> list[str]:
        return list(self.call({})["entities"])

    def count(self, entity: str) -> int:
        return int(self.call({"entity": entity, "count": True})["count"])

    def fetch_all(self, entity: str) -> list[dict]:
        items: list[dict] = []
        cursor = None
        while True:
            body = {"entity": entity, "limit": PAGE}
            if cursor:
                body["cursor"] = cursor
            page = self.call(body)
            items.extend(page.get("items") or [])
            if not page.get("has_more") or not page.get("next_cursor"):
                return items
            cursor = page["next_cursor"]


def export(argon: Argon, root: Path) -> Path:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = root / stamp
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {"exported_at": stamp, "source": argon.url, "entities": {}}
    for entity in argon.entities():
        expected = argon.count(entity)
        records = argon.fetch_all(entity)
        ids = [r.get("id") for r in records]
        if len(set(ids)) != len(ids) or None in ids:
            raise SystemExit(f"{entity}: ids repetidos o vacíos en la exportación")
        if len(records) != expected:
            raise SystemExit(f"{entity}: ArGON dice {expected} y llegaron {len(records)}")
        with (folder / f"{entity}.jsonl").open("w", encoding="utf-8") as fh:
            for r in records:
                fh.write(canonical(r) + "\n")
        manifest["entities"][entity] = {"count": len(records), "sha256": digest(records)}
        print(f"  exportado {entity:20} {len(records):>7}")
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.chmod(folder, 0o700)
    return folder


def read_export(folder: Path) -> tuple[dict, dict[str, list[dict]]]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    data = {}
    for entity, meta in manifest["entities"].items():
        lines = (folder / f"{entity}.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line]
        if len(records) != meta["count"] or digest(records) != meta["sha256"]:
            raise SystemExit(f"{entity}: el archivo no coincide con su manifest")
        data[entity] = records
    return manifest, data


# ---------------------------------------------------------------- PostgreSQL

class Postgres:
    def __init__(self, container: str, user: str, db: str):
        self.base = ["podman", "exec", "-i", container, "psql", "-U", user, "-d", db,
                     "-v", "ON_ERROR_STOP=1", "-q", "-X", "-At"]

    def run(self, sql: str, stdin: str | None = None) -> str:
        script = "SET TIME ZONE 'UTC';\n" + sql if stdin is None else sql
        proc = subprocess.run(self.base + (["-c", sql] if stdin is not None else []),
                              input=stdin if stdin is not None else script,
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"PostgreSQL: {proc.stderr.strip()[:800]}")
        return proc.stdout


def ddl(entity: str) -> str:
    t = table_name(entity)
    promoted = ",\n".join(
        f"  {c} text GENERATED ALWAYS AS (data->>'{c}') STORED" for c in PROMOTED
    )
    indexes = "\n".join(
        f'CREATE INDEX IF NOT EXISTS {t}_{c}_idx ON "{t}" ({c});' for c in PROMOTED
    )
    return f"""
CREATE TABLE IF NOT EXISTS "{t}" (
  id text PRIMARY KEY,
  created_date timestamptz,
  updated_date timestamptz,
  created_by text,
  data jsonb NOT NULL,
{promoted}
);
{indexes}
"""


BOOTSTRAP = """
CREATE TABLE IF NOT EXISTS _entity_schema (
  entity text PRIMARY KEY,
  table_name text NOT NULL,
  schema jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS _import_run (
  id bigserial PRIMARY KEY,
  export_folder text NOT NULL,
  source text,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  ok boolean,
  report jsonb
);
CREATE TABLE IF NOT EXISTS _import_stage (line text);
"""


def ts_expr(field: str) -> str:
    # Fechas de Base44: ISO con o sin zona; sin zona se entienden en UTC (SET TIME ZONE).
    return f"NULLIF(j->>'{field}', '')::timestamptz"


def load_entity(pg: Postgres, entity: str, records: list[dict]) -> None:
    t = table_name(entity)
    # Una línea JSON por registro; delimitador y comillas que nunca aparecen en JSON.
    payload = "".join(canonical(r) + "\n" for r in records)
    copy = "COPY _import_stage (line) FROM STDIN WITH (FORMAT csv, DELIMITER E'\\x02', QUOTE E'\\x01')"
    pg.run("TRUNCATE _import_stage")
    if records:
        pg.run(copy, stdin=payload)
    pg.run(f"""
BEGIN;
TRUNCATE "{t}";
INSERT INTO "{t}" (id, created_date, updated_date, created_by, data)
SELECT j->>'id', {ts_expr('created_date')}, {ts_expr('updated_date')},
       COALESCE(j->>'created_by', j->>'created_by_id'), j
FROM (SELECT line::jsonb AS j FROM _import_stage) s;
TRUNCATE _import_stage;
COMMIT;
""")


def verify_entity(pg: Postgres, entity: str, records: list[dict]) -> dict:
    t = table_name(entity)
    rows = pg.run(f'SELECT data::text FROM "{t}" ORDER BY id').splitlines()
    got = {}
    for line in rows:
        rec = json.loads(line)
        got[rec["id"]] = rec
    want = {r["id"]: r for r in records}
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    changed = sorted(i for i in set(want) & set(got) if want[i] != got[i])
    return {
        "expected": len(want), "loaded": len(got),
        "missing": missing[:20], "extra": extra[:20], "changed": changed[:20],
        "ok": not (missing or extra or changed) and len(want) == len(got),
    }


# ---------------------------------------------------------------- principal

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="folder", type=Path, help="recargar una exportación guardada")
    ap.add_argument("--export-only", action="store_true")
    ap.add_argument("--final", action="store_true",
                    help="última importación (fase 5): si todo coincide, marca que Rocky es el principal")
    ap.add_argument("--schemas-only", action="store_true",
                    help="después del cambio: crear tablas de entidades nuevas y actualizar reglas, sin tocar datos")
    args = ap.parse_args(argv)

    env = os.environ.get
    pg = Postgres(env("ARGON_DB_CONTAINER", "argon-db"), env("ARGON_DB_USER", "argon"),
                  env("ARGON_DB_NAME", "argon"))
    schemas = load_schemas(Path(env("ARGON_ENTITIES_DIR", str(Path.home() / "src/argon/base44/entities"))))
    if args.schemas_only:
        print("== Actualizando tablas y reglas (sin tocar datos)")
        pg.run(BOOTSTRAP + "".join(ddl(e) for e in schemas))
        save_schemas(pg, schemas, set(schemas))
        print(f"   {len(schemas)} entidades")
        return 0
    if not args.export_only and cutover_done(pg):
        print("ALTO: Rocky ya es el ArGON principal (tabla _cutover). Cargar datos de Base44 "
              "borraría lo hecho en Rocky. Para entidades nuevas usa --schemas-only.", file=sys.stderr)
        return 2
    if args.folder:
        folder = args.folder
    else:
        argon = Argon(env("ARGON_FUNCTIONS_URL", ""), env("ARGON_WORKER_KEY", ""))
        print("== Exportando de ArGON (solo lectura)")
        folder = export(argon, Path(env("ARGON_EXPORT_DIR", "/mnt/argon_ssd/exports")))
        print(f"   guardado en {folder}")
    if args.export_only:
        return 0

    manifest, data = read_export(folder)

    print("== Creando tablas")
    # Todas las entidades del código, también las que hoy no tienen registros en Base44.
    pg.run(BOOTSTRAP + "".join(ddl(e) for e in sorted(set(data) | set(schemas))))
    save_schemas(pg, schemas, set(schemas))
    run_id = pg.run(
        "INSERT INTO _import_run (export_folder, source) VALUES "
        f"('{str(folder).replace(chr(39), '')}', '{str(manifest.get('source', '')).replace(chr(39), '')}') RETURNING id"
    ).strip()

    print("== Cargando y verificando")
    report, all_ok = {}, True
    for entity, records in data.items():
        load_entity(pg, entity, records)
        result = verify_entity(pg, entity, records)
        report[entity] = result
        all_ok &= result["ok"]
        mark = "OK " if result["ok"] else "MAL"
        print(f"  {mark} {entity:20} {result['loaded']:>7} / {result['expected']}")

    pg.run(
        "UPDATE _import_run SET finished_at = now(), ok = " + ("true" if all_ok else "false") +
        ", report = $$" + json.dumps(report).replace("$$", "$ $") + f"$$::jsonb WHERE id = {int(run_id)}"
    )
    print("== " + ("TODO COINCIDE" if all_ok else "HAY DIFERENCIAS (ver _import_run)"))
    if args.final and all_ok:
        pg.run("CREATE TABLE IF NOT EXISTS _cutover (at timestamptz NOT NULL DEFAULT now(), "
               f"import_run int NOT NULL, note text); INSERT INTO _cutover (import_run, note) "
               f"VALUES ({int(run_id)}, 'Rocky es el ArGON principal; Base44 congelado')")
        print("== CAMBIO HECHO: desde ahora Rocky es el principal y este importador ya no carga datos")
    return 0 if all_ok else 1


def save_schemas(pg: "Postgres", schemas: dict, names: set) -> None:
    for entity, schema in schemas.items():
        if entity in names:
            pg.run(
                "INSERT INTO _entity_schema (entity, table_name, schema) "
                "SELECT j->>'entity', j->>'table', j->'schema' FROM (SELECT $$" +
                canonical({"entity": entity, "table": table_name(entity), "schema": schema}).replace("$$", "$ $") +
                "$$::jsonb AS j) s ON CONFLICT (entity) DO UPDATE "
                "SET schema = EXCLUDED.schema, updated_at = now()"
            )


def cutover_done(pg: "Postgres") -> bool:
    return pg.run("SELECT to_regclass('public._cutover') IS NOT NULL").strip() == "t"


if __name__ == "__main__":
    sys.exit(main())
