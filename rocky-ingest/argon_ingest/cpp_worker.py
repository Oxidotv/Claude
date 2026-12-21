"""Worker CPP de Rocky: ejecuta los trabajos del módulo CPP Package de ArGON.

  cpp_build     construye el Cinema Preservation Package con cenpackager (EN 17650)
  cpp_validate  valida los XML: XSD (xmllint) + reglas de la norma (CaPPuSChIno, SVRL)
  lto_write     copia el paquete a cintas LTO montadas en LTFS y verifica cada SHA-256 al releer
  fixity        recalcula los SHA-256 de una copia y los compara con los packing lists METS

Usa el mismo contrato que el worker de media: workerPull -> workerProgress -> workerFinish,
con la clave del worker. La media nunca sale de Rocky: a ArGON sólo van rutas y resultados.
"""

import datetime as _dt
import glob
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .argon import ArgonError
from .status import StatusBoard
from .storage import safe_folder_name

log = logging.getLogger("argon_ingest.cpp")

CPP_JOB_TYPES = ["cpp_build", "cpp_validate", "lto_write", "fixity"]
CPP_DIR = "99-CPP"
SUBPACKAGE_DIR = re.compile(r"^([A-Za-z]+Package)_([0-9A-Fa-f-]{8,64})$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,119}$")
CHUNK = 8 * 1024 * 1024
HEARTBEAT_SECONDS = 240  # ArGON da por muerto un job sin latido en 15 min


class JobError(Exception):
    pass


@dataclass
class CppSettings:
    # Comandos configurables: se ajustan en /etc/argon-ingest.env sin tocar el código.
    cenpackager_cmd: str = "python3 /opt/cenpackager/cenpackager.py"
    cappuschino_cmd: str = "podman run --rm -v {pkg}:/mnt:ro,Z localhost/cappuschino"
    xmllint_cmd: str = "xmllint"
    xsd_dir: str = "/opt/cenpackager/xsd"
    lto_mount_template: str = "/mnt/ltfs/{barcode}"
    poll_seconds: int = 30
    status_file: str = ""  # JSON para el tablero /status/ de Rocky; vacío = sin tablero

    @classmethod
    def from_env(cls):
        env = os.environ.get
        return cls(
            cenpackager_cmd=env("ARGON_CENPACKAGER_CMD", cls.cenpackager_cmd),
            cappuschino_cmd=env("ARGON_CAPPUSCHINO_CMD", cls.cappuschino_cmd),
            xmllint_cmd=env("ARGON_XMLLINT_CMD", cls.xmllint_cmd),
            xsd_dir=env("ARGON_XSD_DIR", cls.xsd_dir),
            lto_mount_template=env("ARGON_LTO_MOUNT_TEMPLATE", cls.lto_mount_template),
            poll_seconds=int(env("ARGON_CPP_POLL", "30")),
            status_file=env("ARGON_STATUS_FILE", "/mnt/ccsl_data/status/cpp-worker.json"),
        )


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def run_command(args, cwd=None, timeout=None):
    """Ejecuta un comando y devuelve (código, salida). Sustituible en las pruebas."""
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def tree_stats(path):
    files, size = 0, 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            files += 1
            size += os.path.getsize(os.path.join(root, name))
    return files, size


# ---------------------------------------------------------------- packing lists METS

def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _href(element):
    for key, value in element.attrib.items():
        if _local(key) == "href":
            return value
    for child in element:
        if _local(child.tag) == "FLocat":
            for key, value in child.attrib.items():
                if _local(key) == "href":
                    return value
    return ""


def _clean_href(href):
    href = href.strip()
    if href.startswith("file://"):
        href = href[7:]
    while href.startswith("./"):
        href = href[2:]
    return href.replace("\\", "/")


def packing_lists(pkg_dir):
    """El packing list raíz y los de cada subpaquete."""
    found = []
    root = os.path.join(pkg_dir, "preservationPackingList.xml")
    if os.path.exists(root):
        found.append(root)
    found.extend(sorted(glob.glob(os.path.join(pkg_dir, "*", "packingList.xml"))))
    return found


def expected_checksums(pkg_dir):
    """{ruta relativa al paquete: sha256} de todos los packing lists. Las rutas de cada lista
    son relativas a su carpeta; si no existe ahí, se prueba desde la raíz del paquete."""
    expected = {}
    for xml_path in packing_lists(pkg_dir):
        base = os.path.dirname(xml_path)
        for element in ET.parse(xml_path).iter():
            checksum = element.attrib.get("CHECKSUM")
            kind = element.attrib.get("CHECKSUMTYPE", "")
            href = _clean_href(_href(element))
            if not checksum or not href or kind.upper().replace("-", "") != "SHA256":
                continue
            candidate = os.path.normpath(os.path.join(base, href))
            if not os.path.exists(candidate):
                alt = os.path.normpath(os.path.join(pkg_dir, href))
                candidate = alt if os.path.exists(alt) else candidate
            rel = os.path.relpath(candidate, pkg_dir).replace(os.sep, "/")
            if rel.startswith(".."):
                continue
            expected[rel] = checksum.lower()
    return expected


def verify_tree(pkg_dir, expected, on_progress=None):
    """Recalcula cada SHA-256 esperado. Devuelve (comprobados, distintos, ausentes)."""
    mismatched, missing = [], []
    total = max(len(expected), 1)
    for index, (rel, digest) in enumerate(sorted(expected.items()), start=1):
        path = os.path.join(pkg_dir, rel)
        if not os.path.exists(path):
            missing.append(rel)
        elif sha256_file(path) != digest:
            mismatched.append(rel)
        if on_progress:
            on_progress(int(index * 100 / total), rel)
    return len(expected), mismatched, missing


# ---------------------------------------------------------------- SVRL (CaPPuSChIno)

FAILED = re.compile(r"<(?:\w+:)?failed-assert\b([^>]*)>(.*?)</(?:\w+:)?failed-assert>", re.S)
TEXT = re.compile(r"<(?:\w+:)?text\b[^>]*>(.*?)</(?:\w+:)?text>", re.S)


def parse_svrl(output):
    """(fallos, avisos, mensajes). Los failed-assert con role="warning" cuentan como avisos."""
    failed, warnings, messages = 0, 0, []
    for attrs, body in FAILED.findall(output):
        if re.search(r"role\s*=\s*[\"'](warning|warn|info)[\"']", attrs, re.I):
            warnings += 1
        else:
            failed += 1
            text = TEXT.search(body)
            if text and len(messages) < 20:
                messages.append(re.sub(r"\s+", " ", text.group(1)).strip()[:300])
    return failed, warnings, messages


def validation_targets(pkg_dir):
    """[(tipo CaPPuSChIno, ruta relativa)] de los XML que tienen reglas."""
    targets = []
    if os.path.exists(os.path.join(pkg_dir, "preservationPackingList.xml")):
        targets.append(("preservationPackingList", "preservationPackingList.xml"))
    desc = sorted(glob.glob(os.path.join(pkg_dir, "metadata", "descMD_*.xml")))
    for index, path in enumerate(desc):
        kind = "descMD_work" if index == 0 else "descMD_variant"
        targets.append((kind, os.path.relpath(path, pkg_dir)))
    for entry in sorted(os.listdir(pkg_dir)):
        match = SUBPACKAGE_DIR.match(entry)
        if not match:
            continue
        sub = os.path.join(pkg_dir, entry)
        if os.path.exists(os.path.join(sub, "packingList.xml")):
            targets.append(("subpackagePackingList", f"{entry}/packingList.xml"))
        kind = match.group(1)
        if kind == "extraPackage":
            continue  # sin reglas técnicas en CaPPuSChIno
        prefix = kind[0].lower() + kind[1:-len("Package")]
        for path in sorted(glob.glob(os.path.join(sub, "metadata", "techMD_*.xml"))):
            targets.append((f"techMD_{prefix}Subpackage", os.path.relpath(path, pkg_dir)))
    return [(kind, rel.replace(os.sep, "/")) for kind, rel in targets]


# ---------------------------------------------------------------- worker

class Heartbeat:
    """Latido periódico a ArGON mientras dura un trabajo largo (hash de TB, copia a cinta)."""

    def __init__(self, argon, job_id, board=None):
        self.argon, self.job_id, self.board = argon, job_id, board
        self.progress, self.message = 0, "start"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def set(self, progress, message=""):
        self.progress, self.message = max(0, min(100, int(progress))), message[:200] or self.message
        if self.board:  # el tablero local se actualiza al momento; ArGON, con el latido
            self.board.progress(self.job_id, self.progress, self.message)

    def _send(self):
        try:
            self.argon.call("workerProgress", {"job_id": self.job_id, "progress": self.progress, "message": self.message})
        except ArgonError as error:
            log.warning("progress for %s failed: %s", self.job_id, error)

    def _run(self):
        while not self._stop.wait(HEARTBEAT_SECONDS):
            self._send()

    def __enter__(self):
        self._send()
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()


def _exit_on_sigterm(_signum, _frame):
    raise SystemExit(0)


class CppWorker:
    def __init__(self, config, settings, argon, runner=run_command, worker_id=None):
        self.config, self.settings, self.argon, self.runner = config, settings, argon, runner
        self.worker_id = worker_id or f"{socket.gethostname()}-cpp"
        self.board = None
        if settings.status_file:
            self.board = StatusBoard(settings.status_file, self.worker_id, CPP_JOB_TYPES, settings.poll_seconds)

    # ---------- bucle ----------
    def run_forever(self):
        log.info("CPP worker %s polling every %ss", self.worker_id, self.settings.poll_seconds)
        # systemd para el servicio con SIGTERM: así el tablero muestra "stopped" y no "sin señal"
        signal.signal(signal.SIGTERM, _exit_on_sigterm)
        try:
            while True:
                try:
                    if not self.run_once():
                        time.sleep(self.settings.poll_seconds)
                except ArgonError as error:
                    log.error("ArGON unavailable: %s", error)
                    if self.board:
                        self.board.pulled(None, error=str(error))
                    time.sleep(self.settings.poll_seconds)
        finally:
            if self.board:
                self.board.stopped()

    def run_once(self):
        payload = self.argon.call("workerPull", {"worker_id": self.worker_id, "types": CPP_JOB_TYPES})
        job = payload.get("job")
        if self.board:
            self.board.pulled(job)
        if not job:
            return False
        self.process(job)
        return True

    def process(self, job):
        if self.board:
            self.board.job_started(job)
        handler = getattr(self, job.get("type", ""), None)
        if job.get("type") not in CPP_JOB_TYPES or handler is None:
            self._finish(job, "failed", error=f"Unsupported job type {job.get('type')}")
            return
        try:
            with Heartbeat(self.argon, job["id"], self.board) as beat:
                result = handler(job, job.get("params") or {}, beat)
            self._finish(job, "done", result=result, message="done")
        except (JobError, OSError, ET.ParseError, subprocess.SubprocessError) as error:
            log.exception("job %s (%s) failed", job.get("id"), job.get("type"))
            self._finish(job, "failed", error=str(error)[:1000])

    def _finish(self, job, status, result=None, error="", message=""):
        if self.board:  # antes de avisar a ArGON: si ArGON falla, el tablero ya muestra el resultado
            self.board.job_finished(job, status, result=result, error=error)
        body = {"job_id": job["id"], "status": status}
        if result is not None:
            body["result"] = result
        if error:
            body["error"] = error
        if message:
            body["message"] = message
        self.argon.call("workerFinish", body)

    # ---------- rutas ----------
    def project_root(self, params):
        return os.path.realpath(os.path.join(self.config.media_root, safe_folder_name(params.get("server_folder", ""))))

    def package_dir(self, params):
        root = self.project_root(params)
        key = (params.get("cpp_key") or "").strip()
        if key:
            path = os.path.realpath(os.path.join(root, key))
        else:
            name = params.get("package_name", "")
            if not NAME.match(name):
                raise JobError(f"Invalid package name: {name!r}")
            path = os.path.join(root, CPP_DIR, name)
        if not path.startswith(os.path.join(root, CPP_DIR) + os.sep):
            raise JobError("The package path must be inside 99-CPP/")
        return root, path

    def _cmd(self, template, **values):
        return [part.format(**values) for part in shlex.split(template)]

    # ---------- cpp_build ----------
    def cpp_build(self, job, params, beat):
        root, pkg_dir = self.package_dir({**params, "cpp_key": ""})
        sources = params.get("sources") or []
        if not sources:
            raise JobError("The job has no sources")
        # Se comprueban todas las fuentes ANTES de tocar nada: un origen ausente no deja paquetes a medias.
        groups = self._group_sources(root, sources)
        cpp_root = os.path.join(root, CPP_DIR)
        os.makedirs(cpp_root, exist_ok=True)
        if os.path.exists(pkg_dir):  # una reconstrucción conserva la anterior aparte
            previous = os.path.join(cpp_root, ".previous", f"{os.path.basename(pkg_dir)}-{int(time.time())}")
            os.makedirs(os.path.dirname(previous), exist_ok=True)
            shutil.move(pkg_dir, previous)

        beat.set(2, "create")
        self._run_cenpackager(["-c", pkg_dir])

        staging = os.path.join(cpp_root, ".staging", os.path.basename(pkg_dir))
        steps = sum(len(items) for items in groups.values()) or 1
        done = 0
        try:
            for kind, items in groups.items():
                if kind == "extraPackage":
                    shutil.rmtree(staging, ignore_errors=True)
                    for source, rel in items:
                        target = os.path.join(staging, rel)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        try:
                            os.link(source, target)  # sin copiar: mismo volumen
                        except OSError:
                            shutil.copy2(source, target)
                    items = [(staging, "extras")]
                for source, _rel in items:
                    beat.set(5 + int(done * 90 / steps), f"add {kind}")
                    self._run_cenpackager(["-p", pkg_dir, "-a", source, "-t", kind])
                    done += 1
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        with open(os.path.join(cpp_root, f"{os.path.basename(pkg_dir)}.argon-work.json"), "w", encoding="utf-8") as handle:
            json.dump({"work": params.get("work") or {}, "sources": sources, "built_at": now_iso()}, handle, indent=2, ensure_ascii=False)

        subpackages = []
        for entry in sorted(os.listdir(pkg_dir)):
            match = SUBPACKAGE_DIR.match(entry)
            if match:
                files, size = tree_stats(os.path.join(pkg_dir, entry))
                subpackages.append({"type": match.group(1), "uuid": match.group(2), "files": files, "bytes": size})
        if not subpackages:
            raise JobError("cenpackager produced no subpackages")
        _files, total = tree_stats(pkg_dir)
        beat.set(100, "built")
        return {"cpp_key": f"{CPP_DIR}/{os.path.basename(pkg_dir)}", "subpackages": subpackages, "total_bytes": total}

    def _run_cenpackager(self, args):
        code, output = self.runner(self._cmd(self.settings.cenpackager_cmd) + args)
        if code != 0:
            raise JobError(f"cenpackager {' '.join(args[:2])} failed: {output.strip()[-800:]}")
        return output

    def _group_sources(self, root, sources):
        """Qué se añade y cómo. DCP/IMF entran por su PKL; las secuencias de imagen por carpeta;
        sonido, subtítulos y audiovisual archivo por archivo; los extras juntos en un solo subpaquete."""
        groups = {}
        seen = set()
        for source in sources:
            kind = source.get("subpackage", "")
            rel = (source.get("rel_path") or "").lstrip("/")
            path = os.path.realpath(os.path.join(root, rel))
            if not path.startswith(root + os.sep) or not os.path.exists(path):
                raise JobError(f"Source not found on Rocky: {rel}")
            if kind == "componentizedPackage":
                folder = os.path.dirname(path)
                pkls = sorted(glob.glob(os.path.join(folder, "PKL*.xml"))) or sorted(glob.glob(os.path.join(folder, "*PKL*.xml")))
                if not pkls:
                    raise JobError(f"No PKL found next to {rel}")
                item = (pkls[0], rel)
                key = pkls[0]
            elif kind == "imagePackage":
                item, key = (os.path.dirname(path), rel), os.path.dirname(path)
            else:
                item, key = (path, rel), path
            if (kind, key) in seen:
                continue
            seen.add((kind, key))
            groups.setdefault(kind, []).append(item)
        return groups

    # ---------- cpp_validate ----------
    def cpp_validate(self, job, params, beat):
        _root, pkg_dir = self.package_dir(params)
        if not os.path.isdir(pkg_dir):
            raise JobError(f"Package not found on Rocky: {params.get('cpp_key')}")
        targets = validation_targets(pkg_dir)
        if not targets:
            raise JobError("No XML files to validate")
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        report_dir = os.path.join(os.path.dirname(pkg_dir), f"{os.path.basename(pkg_dir)}.reports", stamp)
        os.makedirs(report_dir, exist_ok=True)

        files, failed_total, warnings_total = [], 0, 0
        notes = []
        if params.get("profile") == "strict":
            notes.append("Strict profile requested: CaPPuSChIno implements the CST profile; strict deviations are not checked")
        xsd = self._xsd_check(pkg_dir)
        if xsd is None:
            notes.append("XSD check skipped: xmllint or the schemas are not installed")
        for index, (kind, rel) in enumerate(targets, start=1):
            beat.set(int(index * 95 / len(targets)), f"validate {rel}")
            code, output = self.runner(self._cmd(self.settings.cappuschino_cmd, pkg=pkg_dir) + ["-t", kind, rel])
            report = os.path.join(report_dir, rel.replace("/", "__") + ".svrl.xml")
            with open(report, "w", encoding="utf-8") as handle:
                handle.write(output)
            if code != 0 and "failed-assert" not in output and "schematron-output" not in output:
                raise JobError(f"CaPPuSChIno could not run on {rel}: {output.strip()[-500:]}")
            failed, warnings, messages = parse_svrl(output)
            xsd_errors = (xsd or {}).get(rel, [])
            failed += len(xsd_errors)
            messages = [f"XSD: {error}" for error in xsd_errors[:5]] + messages
            failed_total += failed
            warnings_total += warnings
            files.append({"type": kind, "path": rel, "failed": failed, "messages": messages[:20]})

        summary = {"notes": notes, "targets": len(targets), "checked_at": now_iso()}
        with open(os.path.join(report_dir, "summary.json"), "w", encoding="utf-8") as handle:
            json.dump({**summary, "files": files}, handle, indent=2, ensure_ascii=False)
        project_root = self.project_root(params)
        return {
            "valid": failed_total == 0,
            "failed_asserts": failed_total,
            "warnings": warnings_total + len(notes),
            "report_key": os.path.relpath(report_dir, project_root).replace(os.sep, "/"),
            "files": files,
        }

    def _xsd_check(self, pkg_dir):
        """Errores XSD por archivo, o None si no hay xmllint o esquemas."""
        if not shutil.which(shlex.split(self.settings.xmllint_cmd)[0]):
            return None
        schemas = {"mets": "mets.xsd", "ebucore": "ebucore.xsd"}
        if not all(os.path.exists(os.path.join(self.settings.xsd_dir, name)) for name in schemas.values()):
            return None
        errors = {}
        for path in [*packing_lists(pkg_dir), *glob.glob(os.path.join(pkg_dir, "**", "metadata", "*MD_*.xml"), recursive=True)]:
            rel = os.path.relpath(path, pkg_dir).replace(os.sep, "/")
            name = os.path.basename(path)
            schema = schemas["mets"] if "ackingList" in name else schemas["ebucore"] if not name.startswith("digiProvMD") else None
            if not schema:
                continue
            code, output = self.runner(self._cmd(self.settings.xmllint_cmd) + ["--noout", "--schema", os.path.join(self.settings.xsd_dir, schema), path])
            if code != 0:
                errors[rel] = [line.strip()[:300] for line in output.splitlines() if line.strip() and "validates" not in line][:20]
        return errors

    # ---------- lto_write ----------
    def lto_write(self, job, params, beat):
        _root, pkg_dir = self.package_dir(params)
        if not os.path.isdir(pkg_dir):
            raise JobError(f"Package not found on Rocky: {params.get('cpp_key')}")
        expected = expected_checksums(pkg_dir)
        if not expected:
            raise JobError("The package's packing lists have no SHA-256 checksums")
        copies = params.get("copies") or []
        results = []
        for index, copy in enumerate(copies):
            barcode = copy.get("barcode", "")
            entry = {"medium": "LTO-9", "copy": copy.get("copy", ""), "barcode": barcode, "site": copy.get("site", ""), "ok": False}
            mount = self.settings.lto_mount_template.format(barcode=barcode)
            if not os.path.isdir(mount):
                entry["error"] = f"Tape {barcode} is not mounted at {mount}"
                results.append(entry)
                continue
            target = os.path.join(mount, os.path.basename(pkg_dir))
            share = 100 / max(len(copies), 1)
            beat.set(int(index * share), f"write {barcode}")
            try:
                if os.path.exists(target):
                    raise JobError(f"{target} already exists on tape {barcode}")
                shutil.copytree(pkg_dir, target)
                entry["written_at"] = now_iso()
                checked, mismatched, missing = verify_tree(
                    target, expected, lambda p, rel: beat.set(int(index * share + p * share / 100), f"verify {barcode}"),
                )
                if mismatched or missing:
                    entry["error"] = f"Read-back failed: {len(mismatched)} mismatched, {len(missing)} missing"
                else:
                    entry["ok"] = True
                    entry["verified_at"] = now_iso()
            except (OSError, JobError) as error:
                entry["error"] = str(error)[:500]
            results.append(entry)
        return {"copies": results}

    # ---------- fixity ----------
    def fixity(self, job, params, beat):
        _root, pkg_dir = self.package_dir(params)
        location = params.get("location") or "rocky"
        target = pkg_dir if location == "rocky" else os.path.join(
            self.settings.lto_mount_template.format(barcode=location), os.path.basename(pkg_dir))
        if not os.path.isdir(target):
            raise JobError(f"Copy not available: {target}")
        expected = expected_checksums(target)
        if not expected:
            raise JobError("The packing lists have no SHA-256 checksums")
        checked, mismatched, missing = verify_tree(target, expected, lambda p, rel: beat.set(p, "hash"))
        return {"location": location, "checked": checked, "mismatched": mismatched, "missing": missing}
