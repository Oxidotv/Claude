"""Lógica de recepción: verificar, colocar en su casilla, actualizar MANIFEST.json e informar a ArGON."""

import logging
import os
import shutil
import time

from .storage import INBOX, ProjectStore, StorageError, now_iso, safe_language, sha256_file

log = logging.getLogger("argon_ingest")

# Carpetas de las specs de entrega OXIDO (imagen, sonido, complementarios) -> casilla de ArGON.
# Lo que no está aquí (sesiones, VFX, OCF…) queda en 00-INBOX como pendiente de clasificar.
SPEC_FOLDERS = {
    # Picture Delivery Spec
    "01-DSM": "picture_dsm",
    "02-TEXTLESS": "picture_textless",
    "03-IMF": "picture_imf",
    "04-DCP": "picture_dcp",
    "05-HDR-SDR": "picture_hdr_sdr",
    "06-COLOR-KIT": "color_kit",
    # Sound Delivery Spec
    "01-PRINTMASTER": "sound_printmaster",
    "02-STEMS": "sound_stems",
    "03-ME": "sound_me",
    "04-DIALOGUE": "sound_stems",
    "05-IMMERSIVE": "sound_immersive",
    "06-LANGUAGES": "sound_languages",
    "07-AD": "sound_ad",
    # Ancillary Delivery Spec
    "01-SUBTITLES": "subs",
    "02-ACCESSIBILITY": "subs",
    "03-REPORTS": "docs_reports",
    "04-EDIT-LISTS": "docs_edl",
    "05-PRODUCTION-REPORTS": "docs_reports",
    "06-SCRIPT": "docs_script",
    "07-LEGAL": "legal",
    "08-METADATA": "docs_reports",
    "09-PROMO": "promo",
    "11-DOCS": "docs_reports",
}

DONE = "_done"
REJECTED = "_rejected"
CHECKSUMS = "CHECKSUMS.sha256"


class IngestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Ingest:
    def __init__(self, config, argon):
        self.config = config
        self.argon = argon
        self._projects = {}
        self._projects_at = 0.0
        self._slots = {}

    # ---------- catálogo ----------
    def projects(self, refresh=False):
        if refresh or not self._projects or time.time() - self._projects_at > 300:
            self._projects = {project["id"]: project for project in self.argon.projects()}
            self._projects_at = time.time()
        return self._projects

    def project(self, project_id):
        project = self.projects().get(project_id) or self.projects(refresh=True).get(project_id)
        if not project:
            raise IngestError(404, "Unknown project or project without server folder")
        return project

    def store(self, project_id):
        return ProjectStore(self.config.media_root, self.project(project_id)["server_folder"])

    def slots(self, project_id, refresh=False):
        if refresh or project_id not in self._slots:
            manifest = self.argon.manifest(project_id)
            self._slots[project_id] = {slot["id"]: slot for slot in manifest.get("slots", [])}
        return self._slots[project_id]

    def manifest(self, project_id):
        """Packing list de ArGON + lo que Rocky tiene pendiente en la bandeja de entrada."""
        manifest = self.argon.manifest(project_id)
        self._slots[project_id] = {slot["id"]: slot for slot in manifest.get("slots", [])}
        local = self.store(project_id).read_manifest()
        manifest["inbox_pending"] = local.get("inbox_pending", [])
        return manifest

    # ---------- recepción ----------
    def receive(self, project_id, slot_id, src_path, original_name, expected_sha256="",
                language="", version_id="", uploaded_by="", source="lan_app"):
        slot = self.slots(project_id).get(slot_id)
        if not slot:
            raise IngestError(400, f"Unknown slot {slot_id!r}")
        store = self.store(project_id)
        store.ensure()

        actual = sha256_file(src_path)
        expected = (expected_sha256 or "").strip().lower()
        if expected and expected != actual:
            quarantine = store.abs(f"{INBOX}/{REJECTED}/{int(time.time())}-{os.path.basename(original_name)}")
            os.makedirs(os.path.dirname(quarantine), exist_ok=True)
            shutil.move(src_path, quarantine)
            raise IngestError(422, f"SHA-256 mismatch for {original_name}: sent {expected}, received {actual}")

        size = os.path.getsize(src_path)

        # Sin duplicados: si este contenido ya está registrado en la casilla y sigue en disco,
        # se descarta la copia recibida y se devuelve el registro existente.
        for rel, known in store.read_manifest()["files"].items():
            if known.get("slot") == slot_id and known.get("sha256") == actual and os.path.exists(store.abs(rel)):
                if os.path.realpath(src_path) != store.abs(rel):
                    os.remove(src_path)
                log.info("duplicate of %s/%s discarded", store.server_folder, rel)
                return {**known, "duplicate": True}

        rel_dest = store.destination(slot, original_name, language)
        rel_path = store.place(src_path, rel_dest, actual)
        record = {
            "slot": slot_id,
            "rel_path": rel_path,
            "abs_path": store.abs(rel_path),
            "original_name": os.path.basename(original_name),
            "size": size,
            "sha256": actual,
            "status": "received",
            "source": source,
        }
        if safe_language(language):
            record["language"] = safe_language(language)
        if version_id:
            record["version_id"] = version_id
        if uploaded_by:
            record["uploaded_by"] = uploaded_by

        store.update_manifest(lambda data: data["files"].__setitem__(rel_path, {**record, "received_at": now_iso()}))
        self.argon.report(project_id, [record])
        log.info("received %s/%s (%s bytes) from %s", store.server_folder, rel_path, size, uploaded_by or source)
        return record

    # ---------- ¿ya está en Rocky? ----------
    SKIP_DIRS = {".tus-uploads", REJECTED, DONE}

    def scan_roots(self, project_id):
        """Dónde buscar copias existentes: la carpeta del proyecto y las carpetas de las rutas
        que ArGON ya conocía (proxy, audio de diálogo, hoja de cast). Nunca la raíz entera."""
        media_root = os.path.realpath(self.config.media_root)
        roots = [self.store(project_id).root]
        for path in self.project(project_id).get("legacy_paths") or []:
            folder = os.path.dirname(os.path.realpath(path)) if path else ""
            if folder.startswith(media_root + os.sep) and os.path.isdir(folder):
                roots.append(folder)
        unique = []
        for root in roots:
            if not any(root == other or root.startswith(other + os.sep) for other in unique):
                unique = [other for other in unique if not other.startswith(root + os.sep)] + [root]
        return unique

    def _files_by_size(self, roots, sizes):
        found = {}
        for root in roots:
            for current, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in self.SKIP_DIRS]
                for name in files:
                    if name.startswith(".") or name.endswith(".partial"):
                        continue
                    path = os.path.join(current, name)
                    try:
                        size = os.path.getsize(path)
                    except OSError:
                        continue
                    if size in sizes:
                        found.setdefault(size, []).append(path)
        return found

    def _cached_sha(self, store, path, cache):
        """SHA-256 con caché por ruta + tamaño + fecha: los archivos grandes se hashean una vez."""
        stat = os.stat(path)
        key = os.path.realpath(path)
        hit = cache.get(key)
        if hit and hit.get("size") == stat.st_size and hit.get("mtime") == int(stat.st_mtime):
            return hit["sha256"]
        digest = sha256_file(path)
        cache[key] = {"size": stat.st_size, "mtime": int(stat.st_mtime), "sha256": digest}
        return digest

    def lookup(self, project_id, items, adopt=True, operator=""):
        """Para cada archivo que la app quiere enviar ({sha256, size, name, slot, language}):
          registered  -> ya está en el packing list (no se envía)
          adopted     -> estaba en Rocky sin registrar: se registra en su casilla sin transferir
          found       -> está en Rocky pero no se pudo registrar (otro volumen): no se envía
          absent      -> no está: hay que enviarlo"""
        store = self.store(project_id)
        store.ensure()
        manifest = store.read_manifest()
        by_sha = {}
        for rel, record in manifest["files"].items():
            if record.get("sha256") and os.path.exists(store.abs(rel)):
                by_sha.setdefault(record["sha256"], []).append(record)

        pending = [item for item in items if (item.get("sha256") or "").lower() not in by_sha]
        sizes = {int(item.get("size") or -1) for item in pending}
        candidates = self._files_by_size(self.scan_roots(project_id), sizes) if pending else {}
        cache = dict(manifest.get("hash_cache") or {})
        slots = self.slots(project_id)
        results = []

        for item in items:
            sha = (item.get("sha256") or "").lower()
            if sha in by_sha:
                known = by_sha[sha]
                same_slot = [record for record in known if record.get("slot") == item.get("slot")]
                record = (same_slot or known)[0]
                results.append({"sha256": sha, "status": "registered", "slot": record.get("slot"),
                                "rel_path": record.get("rel_path")})
                continue
            size = int(item.get("size") or -1)
            name = os.path.basename(item.get("name") or "")
            paths = sorted(candidates.get(size, []), key=lambda path: os.path.basename(path) != name)
            match = next((path for path in paths if self._cached_sha(store, path, cache) == sha), None)
            if not match:
                results.append({"sha256": sha, "status": "absent"})
                continue
            slot = slots.get(item.get("slot") or "")
            if not adopt or not slot:
                results.append({"sha256": sha, "status": "found", "path": match})
                continue
            try:
                record = self._register_existing(project_id, store, slot, match, sha, item.get("language", ""),
                                                 operator)
                by_sha.setdefault(sha, []).append(record)
                results.append({"sha256": sha, "status": "adopted", "slot": slot["id"],
                                "rel_path": record["rel_path"], "from": match})
            except (IngestError, StorageError, OSError) as error:
                results.append({"sha256": sha, "status": "found", "path": match, "note": str(error)})

        store.update_manifest(lambda data: data.__setitem__("hash_cache", cache))
        return results

    def _register_existing(self, project_id, store, slot, path, sha, language, operator):
        """Registra un archivo que ya está en Rocky. Si ya está dentro de la carpeta de su casilla,
        se registra en su sitio; si no, se enlaza (enlace duro) dentro de la casilla."""
        real = os.path.realpath(path)
        slot_root = store.abs(slot["folder"])
        if real.startswith(slot_root + os.sep):
            rel_path = store.rel(real)
            record = {"slot": slot["id"], "rel_path": rel_path, "abs_path": real,
                      "original_name": os.path.basename(real), "size": os.path.getsize(real),
                      "sha256": sha, "status": "received", "source": "manual",
                      "uploaded_by": operator or "found on Rocky"}
            if safe_language(language):
                record["language"] = safe_language(language)
            store.update_manifest(lambda data: data["files"].__setitem__(rel_path, {**record, "received_at": now_iso()}))
            self.argon.report(project_id, [record])
            return record
        [record] = self.adopt(project_id, slot["id"], [real], link=True, language=language,
                              operator=operator or "found on Rocky")
        return record

    # ---------- archivos que ya están en Rocky ----------
    def adopt(self, project_id, slot_id, paths, link=False, language="", operator=""):
        """Registra archivos que YA están en Rocky (p. ej. el proxy que se copió a mano antes de
        ArGON Ingest) sin transferirlos por la red. Por defecto se MUEVEN a su casilla (instantáneo
        en el mismo volumen); con link=True se deja el original donde estaba y se crea un enlace
        duro en la casilla (mismo contenido, sin ocupar espacio extra)."""
        media_root = os.path.realpath(self.config.media_root)
        store = self.store(project_id)
        store.ensure()
        results = []
        for raw in paths:
            path = os.path.realpath(raw)
            if not path.startswith(media_root + os.sep):
                raise IngestError(400, f"{raw} is outside {media_root}")
            if not os.path.isfile(path):
                raise IngestError(404, f"{raw} is not a file")
            source = path
            if link:
                staging = store.abs(f"{INBOX}/.adopt-{int(time.time() * 1000)}-{os.path.basename(path)}")
                try:
                    os.link(path, staging)
                except OSError as error:
                    raise IngestError(409, f"Cannot hard-link {raw} (different volume?): {error}") from None
                source = staging
            results.append(self.receive(project_id, slot_id, source, os.path.basename(path),
                                        language=language, uploaded_by=operator or "adopt on Rocky",
                                        source="manual"))
        return results

    # ---------- Media Shuttle: 00-INBOX ----------
    def process_inbox(self, project_id, now=None):
        """Procesa las entregas estables de <proyecto>/00-INBOX/<entrega>/ que traen CHECKSUMS.sha256."""
        store = self.store(project_id)
        inbox = store.abs(INBOX)
        if not os.path.isdir(inbox):
            return []
        now = now or time.time()
        results = []
        for delivery in sorted(os.listdir(inbox)):
            path = os.path.join(inbox, delivery)
            if delivery.startswith(("_", ".")) or not os.path.isdir(path):
                continue
            if _newest_mtime(path) > now - self.config.inbox_settle_seconds:
                continue  # sigue llegando
            results.append(self._process_delivery(project_id, store, delivery, path))
        return results

    def _process_delivery(self, project_id, store, delivery, path):
        sums_path = os.path.join(path, CHECKSUMS)
        checksums = _read_checksums(sums_path) if os.path.exists(sums_path) else {}
        received, pending = [], []
        for root, _dirs, files in os.walk(path):
            for name in files:
                full = os.path.join(root, name)
                rel = os.path.relpath(full, path).replace(os.sep, "/")
                if rel == CHECKSUMS or name.startswith("."):
                    continue
                parts = rel.split("/")
                slot_id = SPEC_FOLDERS.get(parts[0].upper()) if len(parts) > 1 else None
                expected = checksums.get(rel)
                if not slot_id or not expected:
                    pending.append({"delivery": delivery, "path": rel,
                                    "reason": "no slot for this folder" if not slot_id else "not listed in CHECKSUMS.sha256"})
                    continue
                language = parts[1] if slot_id in ("subs", "sound_languages") and len(parts) > 2 else ""
                try:
                    received.append(self.receive(project_id, slot_id, full, name, expected,
                                                 language=language, uploaded_by=f"Media Shuttle · {delivery}",
                                                 source="media_shuttle"))
                except (IngestError, StorageError) as error:
                    pending.append({"delivery": delivery, "path": rel, "reason": str(error)})

        def save(data):
            data["inbox_pending"] = [item for item in data["inbox_pending"] if item.get("delivery") != delivery] + pending
        store.update_manifest(save)

        if not pending:
            done = store.abs(f"{INBOX}/{DONE}/{delivery}-{int(time.time())}")
            os.makedirs(os.path.dirname(done), exist_ok=True)
            shutil.move(path, done)
        return {"delivery": delivery, "received": len(received), "pending": pending}

    # ---------- estructura de carpetas ----------
    def init(self, project_id):
        """Crea la estructura estándar de carpetas del proyecto (una por casilla + bandeja)."""
        store = self.store(project_id)
        store.ensure()
        created = []
        for slot in self.slots(project_id, refresh=True).values():
            path = store.abs(slot["folder"])
            if not os.path.isdir(path):
                os.makedirs(path)
                created.append(slot["folder"])
        return created

    # ---------- registro de archivos copiados a mano ----------
    def rescan(self, project_id):
        """Registra los archivos que alguien copió a mano dentro de las carpetas de las casillas."""
        store = self.store(project_id)
        known = store.read_manifest()["files"]
        found = []
        for slot in self.slots(project_id, refresh=True).values():
            folder = store.abs(slot["folder"])
            if not os.path.isdir(folder):
                continue
            for root, _dirs, files in os.walk(folder):
                for name in files:
                    if name.startswith(".") or name.endswith(".partial"):
                        continue
                    full = os.path.join(root, name)
                    rel = store.rel(full)
                    if rel in known:
                        continue
                    lang = ""
                    if slot.get("per_language"):
                        sub = os.path.relpath(root, folder).split(os.sep)[0]
                        lang = safe_language(sub)
                    record = {"slot": slot["id"], "rel_path": rel, "abs_path": full, "original_name": name,
                              "size": os.path.getsize(full), "sha256": sha256_file(full),
                              "status": "received", "source": "manual"}
                    if lang:
                        record["language"] = lang
                    found.append(record)
        if found:
            def save(data):
                for record in found:
                    data["files"][record["rel_path"]] = {**record, "received_at": now_iso()}
            store.update_manifest(save)
            self.argon.report(project_id, found)
        return found

    def verify(self, project_id):
        """Fixity básico: recalcula los SHA-256 del MANIFEST y marca los que faltan o no coinciden."""
        store = self.store(project_id)
        problems = []
        for rel, record in store.read_manifest()["files"].items():
            path = store.abs(rel)
            if not os.path.exists(path):
                problems.append({**record, "status": "missing_on_disk"})
            elif sha256_file(path) != record.get("sha256"):
                problems.append({**record, "status": "rejected", "notes": "Fixity mismatch on Rocky"})
        if problems:
            self.argon.report(project_id, problems)
        return problems


def _newest_mtime(path):
    newest = os.path.getmtime(path)
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            try:
                newest = max(newest, os.path.getmtime(os.path.join(root, name)))
            except FileNotFoundError:
                pass
    return newest


def _read_checksums(path):
    """Formato sha256sum: '<hash>  <ruta relativa>' (también acepta '<hash> *<ruta>')."""
    out = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            digest, _, rest = line.partition(" ")
            rel = rest.strip().lstrip("*").lstrip("./").replace("\\", "/")
            if len(digest) == 64 and rel:
                out[rel] = digest.lower()
    return out
