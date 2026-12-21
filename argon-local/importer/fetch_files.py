#!/usr/bin/env python3.12
"""Copia a Rocky los archivos privados de ArGON que siguen en Base44.

Lee de la base local las claves que citan los registros importados
(MusicSourceDoc.file_uri, SubtitleTrack.file_ref), pide a exportEntities un enlace
temporal para cada una y la guarda en ARGON_FILES_DIR con la MISMA clave, así los
registros funcionan en Rocky sin cambios. Los que ya están no se vuelven a bajar.
Nada se escribe ni se borra en Base44.

Variables: ARGON_FUNCTIONS_URL, ARGON_WORKER_KEY (las del worker),
           ARGON_FILES_DIR (por defecto /mnt/argon_ssd/files).
Uso en Rocky:
  set -a; . ~/argon-ingest/argon-ingest.env; set +a
  /usr/bin/python3.12 fetch_files.py
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from import_base44 import Argon  # noqa: E402

FILE_FIELDS = [("music_source_doc", "file_uri"), ("subtitle_track", "file_ref")]
KEY_RE = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9._-]{0,120}/){1,6}[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
MAX_BYTES = 500 * 1024 * 1024
ALLOWED_HOSTS = ("base44.com", "base44.app", "wixstatic.com", "supabase.co", "amazonaws.com", "googleapis.com")


def valid_key(key: str) -> bool:
    return bool(KEY_RE.match(key)) and not any(p in (".", "..") for p in key.split("/"))


def cited_keys() -> list[str]:
    keys: set[str] = set()
    for table, field in FILE_FIELDS:
        sql = f"SELECT DISTINCT data->>'{field}' FROM \"{table}\" WHERE coalesce(data->>'{field}','') <> ''"
        out = subprocess.run(
            ["podman", "exec", "argon-db", "psql", "-U", "argon", "-d", "argon", "-Atc", sql],
            check=True, capture_output=True, text=True,
        ).stdout
        keys.update(line.strip() for line in out.splitlines() if line.strip())
    return sorted(keys)


def download(url: str, dest: str) -> tuple[int, str]:
    host = urllib.parse.urlparse(url).hostname or ""
    if urllib.parse.urlparse(url).scheme != "https" or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise SystemExit(f"Enlace inesperado (host {host}); no se descarga")
    h = hashlib.sha256()
    size = 0
    tmp = dest + ".part"
    os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
    with urllib.request.urlopen(url, timeout=300) as resp, open(tmp, "wb") as out:
        os.chmod(tmp, 0o600)
        while chunk := resp.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                out.close()
                os.remove(tmp)
                raise SystemExit("Archivo de más de 500 MB; se omite")
            h.update(chunk)
            out.write(chunk)
    os.replace(tmp, dest)
    return size, h.hexdigest()


def main() -> int:
    root = os.environ.get("ARGON_FILES_DIR", "/mnt/argon_ssd/files")
    argon = Argon(os.environ.get("ARGON_FUNCTIONS_URL", ""), os.environ.get("ARGON_WORKER_KEY", ""))
    manifest_path = os.path.join(root, "_copiados_de_base44.jsonl")
    keys = cited_keys()
    print(f"Archivos citados por registros: {len(keys)}")
    copied = skipped = 0
    for key in keys:
        if not valid_key(key):
            print(f"  OMITIDO (clave rara): {key[:80]}")
            continue
        dest = os.path.join(root, key)
        name = key.rsplit("/", 1)[-1]
        if os.path.isfile(dest):
            print(f"  ya estaba: {name}")
            skipped += 1
            continue
        link = argon.call({"file_uri": key})["signed_url"]
        size, sha = download(link, dest)
        with open(manifest_path, "a", encoding="utf-8") as m:
            m.write(json.dumps({"file_uri": key, "bytes": size, "sha256": sha}) + "\n")
        os.chmod(manifest_path, 0o600)
        print(f"  copiado: {name} ({size:,} bytes, sha256 {sha[:12]}…)")
        copied += 1
    print(f"Listo: {copied} copiados, {skipped} ya estaban.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
