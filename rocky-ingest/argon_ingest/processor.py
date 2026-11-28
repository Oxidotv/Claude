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
