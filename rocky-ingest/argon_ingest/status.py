"""Estado del worker CPP para el tablero de Rocky (https://192.168.2.2/status/, solo LAN).

Escribe un JSON con el mismo formato que worker.json del ccsl-worker, para que la misma página
muestre los dos workers:

    ARGON_STATUS_FILE (por defecto /mnt/ccsl_data/status/cpp-worker.json)

Solo datos técnicos: estado, tipo e id del job, carpeta del proyecto, nombre del paquete,
progreso, tiempos y contadores. Nunca contenido. Si no se puede escribir, el worker sigue.
"""

import json
import logging
import os
import threading
import time

from . import __version__

log = logging.getLogger("argon_ingest.status")

HISTORY = 100
_USER_FIELDS = ("requested_by_name", "requested_by", "created_by_name", "created_by")


def _now():
    return round(time.time(), 1)


def job_user(job):
    for src in (job, job.get("params") or {}):
        for key in _USER_FIELDS:
            value = src.get(key)
            if isinstance(value, dict):
                value = value.get("full_name") or value.get("name") or value.get("email")
            if isinstance(value, str) and value.strip():
                return value.strip()[:80]
    return None


def result_counts(job_type, result):
    """Resumen corto del resultado de cada tipo de job, para la tabla de jobs recientes."""
    r = result or {}
    if job_type == "cpp_build":
        return {"subpackages": len(r.get("subpackages") or []), "bytes": r.get("total_bytes")}
    if job_type == "cpp_validate":
        return {"valid": r.get("valid"), "failed_asserts": r.get("failed_asserts"), "warnings": r.get("warnings")}
    if job_type == "lto_write":
        copies = r.get("copies") or []
        return {"copies_ok": sum(1 for c in copies if c.get("ok")), "copies": len(copies)}
    if job_type == "fixity":
        return {"checked": r.get("checked"), "mismatched": len(r.get("mismatched") or []),
                "missing": len(r.get("missing") or [])}
    return {}


class StatusBoard:
    def __init__(self, path, worker_id, types, poll_interval):
        self.path = path
        self.lock = threading.Lock()
        self._last_write = 0.0
        history = []
        try:  # conservar el historial entre reinicios
            with open(path, encoding="utf-8") as handle:
                history = (json.load(handle).get("history") or [])[:HISTORY]
        except (OSError, ValueError, AttributeError):
            pass
        self.data = {
            "format": 1, "kind": "cpp", "worker_id": worker_id, "version": __version__, "pid": os.getpid(),
            "started": _now(), "updated": _now(), "types": list(types), "poll_interval": poll_interval,
            "state": "starting",  # starting | idle | working | app_error | stopped
            "last_pull": None, "last_job_at": None, "app_error": None, "app_error_since": None,
            "pulls": 0, "empty_pulls": 0, "job": None, "history": history,
        }

    def _write(self, force=False):
        now = time.time()
        if not force and now - self._last_write < 1.0:
            return
        self.data["updated"] = _now()
        tmp = os.path.join(os.path.dirname(self.path), "." + os.path.basename(self.path) + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, separators=(",", ":"))
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
            self._last_write = now
        except OSError as error:  # el tablero nunca debe tumbar al worker
            log.warning("could not write %s: %s", self.path, error)

    def pulled(self, job, error=None):
        with self.lock:
            d = self.data
            d["pulls"] += 1
            if error:
                d["last_pull"] = {"at": _now(), "result": "error", "error": str(error)[:300]}
                if not d["app_error"]:
                    d["app_error_since"] = _now()
                d["app_error"] = str(error)[:300]
                if d["state"] != "working":
                    d["state"] = "app_error"
            else:
                d["last_pull"] = {"at": _now(), "result": "job" if job else "empty"}
                d["app_error"] = d["app_error_since"] = None
                if not job:
                    d["empty_pulls"] += 1
                    if d["state"] != "working":
                        d["state"] = "idle"
            self._write(force=True)

    def job_started(self, job):
        params = job.get("params") or {}
        with self.lock:
            self.data["state"] = "working"
            self.data["last_job_at"] = _now()
            self.data["job"] = {
                "id": str(job.get("id")), "type": job.get("type") or "?",
                "project": (params.get("server_folder") or "")[:80] or None,
                "package": (params.get("package_name") or params.get("cpp_key") or "")[:120] or None,
                "user": job_user(job), "started": _now(), "progress": 0.0, "message": "received", "eta_s": None,
            }
            self._write(force=True)

    def progress(self, job_id, progress, message=""):
        with self.lock:
            j = self.data["job"]
            if not j or j["id"] != str(job_id):
                return
            j["progress"] = round(float(progress), 1)
            j["message"] = str(message)[:120]
            elapsed = time.time() - j["started"]
            j["eta_s"] = round(elapsed * (100 - progress) / progress) if 1 <= progress < 100 else None
            self._write()

    def job_finished(self, job, status, result=None, error=None):
        with self.lock:
            j = self.data["job"] or {"id": str(job.get("id")), "type": job.get("type") or "?", "started": time.time()}
            entry = {k: j.get(k) for k in ("id", "type", "project", "package", "user", "started")}
            entry.update({"finished": _now(), "seconds": round(time.time() - j["started"], 1), "status": status,
                          "error": (error or "")[:300] or None, "counts": result_counts(j.get("type"), result)})
            self.data["history"] = [entry] + self.data["history"][:HISTORY - 1]
            self.data["job"] = None
            self.data["state"] = "idle"
            self._write(force=True)

    def stopped(self):
        with self.lock:
            self.data["state"] = "stopped"
            self.data["job"] = None
            self._write(force=True)
