"""Carpeta del proyecto en Rocky: rutas seguras, hashes, colocación de archivos y MANIFEST.json."""

import datetime as _dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile

CHUNK = 8 * 1024 * 1024
MANIFEST_NAME = "MANIFEST.json"
INBOX = "00-INBOX"


class StorageError(Exception):
    pass


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


_SAFE = re.compile(r"[^A-Za-z0-9.\-]+")


def normalize_name(name):
    """Nombre de archivo sin espacios ni guiones bajos (regla 6.3.2 de la EN 17650 y specs OXIDO)."""
    base = os.path.basename(name.replace("\\", "/")).strip()
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    stem = _SAFE.sub("-", stem.replace("_", "-")).strip("-.") or "file"
    stem = re.sub(r"-{2,}", "-", stem)
    ext = _SAFE.sub("", ext).lower()
    return f"{stem}.{ext}" if ext else stem


_LANG = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")

# Códigos ISO 639-2 de tres letras habituales en nombres de entrega -> BCP-47.
THREE_LETTER = {
    "ENG": "en", "SPA": "es", "ESP": "es", "LAS": "es-419", "CAS": "es-ES", "POR": "pt", "BRA": "pt-BR",
    "FRA": "fr", "FRE": "fr", "DEU": "de", "GER": "de", "ITA": "it", "JPN": "ja", "KOR": "ko",
    "ZHO": "zh", "CHI": "zh", "CAT": "ca", "RUS": "ru", "ARA": "ar", "HIN": "hi", "NLD": "nl", "DUT": "nl",
}


def normalize_language(value):
    """'ENG' -> 'en', 'es_mx' / 'ESMX' -> 'es-MX', 'es-419' se mantiene."""
    text = (value or "").strip().replace("_", "-")
    if not text:
        return ""
    if text.upper() in THREE_LETTER:
        return THREE_LETTER[text.upper()]
    parts = text.split("-")
    if len(parts) == 1 and len(text) == 4 and text.isalpha():
        return f"{text[:2].lower()}-{text[2:].upper()}"
    first = THREE_LETTER.get(parts[0].upper(), parts[0].lower())
    first = first.split("-")[0]
    rest = [part.upper() if len(part) == 2 else part for part in parts[1:]]
    return "-".join([first] + rest)


def safe_language(value):
    value = normalize_language(value)
    return value if _LANG.match(value) else ""


def safe_folder_name(value):
    """server_folder de ArGON: una sola carpeta, sin rutas."""
    value = (value or "").strip()
    if not value or "/" in value or "\\" in value or value in (".", ".."):
        raise StorageError(f"Invalid server_folder: {value!r}")
    return value


class ProjectStore:
    def __init__(self, media_root, server_folder):
        self.root = os.path.realpath(os.path.join(media_root, safe_folder_name(server_folder)))
        self.server_folder = server_folder

    # ---------- rutas ----------
    def abs(self, rel_path):
        path = os.path.realpath(os.path.join(self.root, rel_path))
        if path != self.root and not path.startswith(self.root + os.sep):
            raise StorageError(f"Path escapes the project folder: {rel_path!r}")
        return path

    def rel(self, abs_path):
        return os.path.relpath(os.path.realpath(abs_path), self.root).replace(os.sep, "/")

    def ensure(self):
        os.makedirs(self.abs(INBOX), exist_ok=True)
        return self.root

    # ---------- colocación ----------
    def destination(self, slot, original_name, language=""):
        folder = slot["folder"]
        if slot.get("per_language"):
            lang = safe_language(language) or "und"
            folder = f"{folder}/{lang}"
        return f"{folder}/{normalize_name(original_name)}"

    def place(self, source_path, rel_dest, sha256):
        """Mueve (o copia y verifica) el archivo a su casilla. Si ya existe el mismo contenido
        no duplica; si existe con otro contenido, guarda una nueva versión -v2, -v3…"""
        dest = self.abs(rel_dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            if sha256_file(dest) == sha256:
                if os.path.realpath(source_path) != dest:
                    os.remove(source_path)
                return self.rel(dest)
            stem, dot, ext = os.path.basename(dest).rpartition(".")
            if not dot:
                stem, ext = os.path.basename(dest), ""
            n = 2
            while True:
                candidate = os.path.join(os.path.dirname(dest), f"{stem}-v{n}{'.' + ext if ext else ''}")
                if not os.path.exists(candidate):
                    dest = candidate
                    break
                n += 1
        try:
            os.replace(source_path, dest)  # mismo sistema de archivos: instantáneo
        except OSError:
            tmp = dest + ".partial"
            shutil.copyfile(source_path, tmp)
            if sha256_file(tmp) != sha256:
                os.remove(tmp)
                raise StorageError("Copy verification failed") from None
            os.replace(tmp, dest)
            os.remove(source_path)
        return self.rel(dest)

    # ---------- MANIFEST.json ----------
    def manifest_path(self):
        return self.abs(MANIFEST_NAME)

    def update_manifest(self, mutate):
        """Lee, modifica y escribe MANIFEST.json de forma atómica y con bloqueo."""
        self.ensure()
        lock_path = self.abs(".manifest.lock")
        with open(lock_path, "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.read_manifest()
            mutate(data)
            data["updated_at"] = now_iso()
            fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".manifest-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False)
            os.replace(tmp, self.manifest_path())
            return data

    def read_manifest(self):
        try:
            with open(self.manifest_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            data = {}
        data.setdefault("server_folder", self.server_folder)
        data.setdefault("files", {})
        data.setdefault("inbox_pending", [])
        return data
