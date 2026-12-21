"""API local de Rocky para la app de Mac (ArGON Ingest) y receptor de hooks de tusd.

Rutas:
  GET  /health                          sin autenticación
  GET  /api/projects                    Authorization: Bearer <ARGON_INGEST_TOKEN>
  GET  /api/projects/<id>/manifest      Authorization: Bearer <ARGON_INGEST_TOKEN>
  POST /hooks/tusd                      solo desde localhost (tusd corre en la misma máquina)

Las subidas en sí van a tusd (protocolo tus, reanudable). Metadatos que manda la app:
  project_id, slot, filename, sha256, language?, version_id?, operator
"""

import hashlib
import hmac
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .argon import ArgonError
from .processor import IngestError
from .storage import StorageError

log = logging.getLogger("argon_ingest")
SHA = re.compile(r"^[a-f0-9]{64}$")


def _header(event, name):
    headers = (event.get("HTTPRequest") or {}).get("Header") or {}
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value[0] if isinstance(value, list) and value else (value or "")
    return ""


APP_ID = re.compile(r"^[A-Za-z0-9]{1,64}$")


def session_user(config, auth_header, timeout=10, api=None):
    """Usuario de ArGON dueño de la sesión (Authorization: Bearer <token de ArGON>), o None.
    Por defecto la pregunta va a la API local de Rocky; el token nunca sale de la máquina."""
    api = api or config.argon_local_api
    if not api or not APP_ID.match(config.argon_app_id or ""):
        return None
    if not auth_header.startswith("Bearer ") or len(auth_header) > 4096:
        return None
    request = urllib.request.Request(
        f"{api}/api/apps/{config.argon_app_id}/entities/User/me",
        headers={"Authorization": auth_header, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            user = json.loads(response.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, ValueError, OSError):
        return None
    email = str(user.get("email") or "").strip()
    return user if email else None


_cloud_sessions = {}
CLOUD_SESSION_TTL = 300


def cloud_user(config, auth_header):
    """Sesión de ArGON en Base44 (la que usa oqc.base44.app). Se confirma con Base44 y se
    recuerda 5 minutos, guardando solo una huella del token."""
    if not config.argon_cloud_api:
        return None
    key = hashlib.sha256(auth_header.encode()).hexdigest()
    cached = _cloud_sessions.get(key)
    if cached and cached[1] > time.time():
        return cached[0]
    user = session_user(config, auth_header, api=config.argon_cloud_api)
    if user:
        if len(_cloud_sessions) > 500:
            _cloud_sessions.clear()
        _cloud_sessions[key] = (user, time.time() + CLOUD_SESSION_TTL)
    return user


SUBTITLE_EXTS = (".srt", ".xml", ".ttml", ".dfxp", ".vtt")
SUBTITLE_MAX_BYTES = 20 * 1024 * 1024
SUBTITLE_ROUTE = re.compile(r"/api/projects/[A-Za-z0-9]{1,64}/subtitles(/file)?(\?.*)?$")


def subtitle_files(ingest, project_id):
    """Subtitle files received in the project's subtitle slots (04-SUBS), for the Subs module."""
    manifest = ingest.manifest(project_id)
    files = []
    for slot in manifest.get("slots", []):
        if slot.get("group") != "subs":
            continue
        for item in slot.get("files") or []:
            rel_path = item.get("rel_path") or ""
            if item.get("status") in ("rejected", "missing_on_disk") or not rel_path.lower().endswith(SUBTITLE_EXTS):
                continue
            files.append({
                "rel_path": rel_path,
                "name": item.get("original_name") or rel_path.rsplit("/", 1)[-1],
                "language": item.get("language") or "",
                "size": item.get("size"),
                "sha256": item.get("sha256"),
                "slot": slot.get("id"),
                "slot_label": slot.get("label"),
                "uploaded_by": item.get("uploaded_by") or "",
                "received_at": item.get("received_at") or "",
            })
    files.sort(key=lambda f: f["received_at"], reverse=True)
    return files


def make_handler(ingest, config):
    def authorized(auth_header):
        token = config.ingest_token
        if not token:
            return False
        given = auth_header[7:] if auth_header.startswith("Bearer ") else ""
        return hmac.compare_digest(given.encode(), token.encode())

    def caller(auth_header):
        """Quién llama: ("token", None) con el token de ingesta, ("user", usuario) con una sesión
        de ArGON válida (app de Mac dentro de ArGON), o (None, None)."""
        if authorized(auth_header):
            return "token", None
        user = session_user(config, auth_header)
        return ("user", user) if user else (None, None)

    class Handler(BaseHTTPRequestHandler):
        server_version = "argon-ingest/0.1"

        def log_message(self, fmt, *args):  # al log del servicio, no a stderr
            log.info("%s %s", self.address_string(), fmt % args)

        def _json(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > 10 * 1024 * 1024:
                raise IngestError(413, "Body too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        # ---------- GET ----------
        def _cors_origin(self):
            """CORS only for the subtitle routes and only for ArGON's own pages in Base44."""
            origin = (self.headers.get("Origin") or "").rstrip("/")
            if origin and origin in config.argon_cloud_origins and SUBTITLE_ROUTE.match(self.path):
                return origin
            return None

        def end_headers(self):
            origin = self._cors_origin()
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            super().end_headers()

        def do_OPTIONS(self):  # noqa: N802
            if not self._cors_origin():
                return self._json(404, {"ok": False, "error": "Not found"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "GET")
            self.send_header("Access-Control-Allow-Headers", "Authorization")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802
            if SUBTITLE_ROUTE.match(self.path):
                return self._subtitles_get()
            try:
                if self.path == "/health":
                    return self._json(200, {"ok": True})
                if not caller(self.headers.get("Authorization", ""))[0]:
                    return self._json(401, {"ok": False, "error": "Sign in to ArGON"})
                if self.path == "/api/projects":
                    projects = list(ingest.projects(refresh=True).values())
                    return self._json(200, {"ok": True, "projects": projects})
                match = re.fullmatch(r"/api/projects/([A-Za-z0-9]{1,64})/manifest", self.path)
                if match:
                    return self._json(200, {"ok": True, **ingest.manifest(match.group(1))})
                return self._json(404, {"ok": False, "error": "Not found"})
            except IngestError as error:
                return self._json(error.status, {"ok": False, "error": str(error)})
            except ArgonError as error:
                return self._json(502, {"ok": False, "error": str(error)})
            except Exception as error:  # noqa: BLE001
                log.exception("GET %s failed", self.path)
                return self._json(500, {"ok": False, "error": str(error)})

        def _subtitles_get(self):
            """Subtitles of 04-SUBS for the Subs module: Rocky's session or the Base44 one."""
            try:
                auth = self.headers.get("Authorization", "")
                if not caller(auth)[0] and not cloud_user(config, auth):
                    return self._json(401, {"ok": False, "error": "Sign in to ArGON"})
                url = urllib.parse.urlsplit(self.path)
                match = re.fullmatch(r"/api/projects/([A-Za-z0-9]{1,64})/subtitles", url.path)
                if match:
                    return self._json(200, {"ok": True, "files": subtitle_files(ingest, match.group(1))})
                match = re.fullmatch(r"/api/projects/([A-Za-z0-9]{1,64})/subtitles/file", url.path)
                if match:
                    rel_path = urllib.parse.parse_qs(url.query).get("path", [""])[0]
                    return self._subtitle(match.group(1), rel_path)
                return self._json(404, {"ok": False, "error": "Not found"})
            except IngestError as error:
                return self._json(error.status, {"ok": False, "error": str(error)})
            except ArgonError as error:
                return self._json(502, {"ok": False, "error": str(error)})
            except Exception as error:  # noqa: BLE001
                log.exception("GET %s failed", self.path)
                return self._json(500, {"ok": False, "error": str(error)})

        def _subtitle(self, project_id, rel_path):
            """Only a subtitle file that is registered in the project's packing list, and only text."""
            if rel_path not in {f["rel_path"] for f in subtitle_files(ingest, project_id)}:
                return self._json(404, {"ok": False, "error": "Not a subtitle file of this project"})
            path = ingest.store(project_id).abs(rel_path)
            if not os.path.isfile(path):
                return self._json(404, {"ok": False, "error": "The file is no longer on Rocky"})
            size = os.path.getsize(path)
            if size > SUBTITLE_MAX_BYTES:
                return self._json(413, {"ok": False, "error": "Subtitle file too large"})
            with open(path, "rb") as handle:
                data = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        # ---------- POST: hooks de tusd ----------
        def do_POST(self):  # noqa: N802
            lookup = re.fullmatch(r"/api/projects/([A-Za-z0-9]{1,64})/lookup", self.path)
            if lookup:
                return self._lookup(lookup.group(1))
            if self.path != "/hooks/tusd":
                return self._json(404, {"ok": False, "error": "Not found"})
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                return self._json(403, {"ok": False, "error": "Hooks are local only"})
            try:
                hook = self._body()
            except (ValueError, IngestError):
                return self._json(400, {"ok": False, "error": "Invalid hook body"})
            kind = hook.get("Type", "")
            event = hook.get("Event") or {}
            upload = event.get("Upload") or {}
            meta = upload.get("MetaData") or {}

            if kind == "pre-create":
                return self._json(200, self._pre_create(event, meta))
            if kind == "post-finish":
                return self._json(200, self._post_finish(upload, meta))
            return self._json(200, {})

        def _lookup(self, project_id):
            """¿Ya está en Rocky? body: { files: [{sha256, size, name, slot, language}], operator }"""
            kind, user = caller(self.headers.get("Authorization", ""))
            if not kind:
                return self._json(401, {"ok": False, "error": "Sign in to ArGON"})
            try:
                body = self._body()
                # Con sesión de ArGON, quien registra es el dueño de la sesión.
                operator = user["email"] if user else str(body.get("operator", ""))[:200]
                files = [item for item in (body.get("files") or [])[:500]
                         if SHA.match(str(item.get("sha256", "")).lower())]
                results = ingest.lookup(project_id, files, adopt=body.get("adopt", True) is not False,
                                        operator=operator)
                return self._json(200, {"ok": True, "results": results})
            except IngestError as error:
                return self._json(error.status, {"ok": False, "error": str(error)})
            except ArgonError as error:
                return self._json(502, {"ok": False, "error": str(error)})
            except (ValueError, StorageError) as error:
                return self._json(400, {"ok": False, "error": str(error)})
            except Exception as error:  # noqa: BLE001
                log.exception("lookup failed")
                return self._json(500, {"ok": False, "error": str(error)})

        def _reject(self, status, message):
            return {"RejectUpload": True, "HTTPResponse": {"StatusCode": status, "Body": json.dumps({"ok": False, "error": message})}}

        def _pre_create(self, event, meta):
            auth = _header(event, "Authorization")
            change = {}
            if not authorized(auth):
                # Sin el token de ingesta: tiene que ser una sesión de ArGON válida. Quien sube
                # queda como "enviado por", sin importar lo que diga el navegador.
                user = session_user(config, auth)
                if not user:
                    return self._reject(401, "Sign in to ArGON to upload")
                meta = {**meta, "operator": user["email"]}
                change = {"ChangeFileInfo": {"MetaData": meta}}
            for field in ("project_id", "slot", "filename", "sha256", "operator"):
                if not (meta.get(field) or "").strip():
                    return self._reject(400, f"Missing metadata: {field}")
            if not SHA.match(meta["sha256"].strip().lower()):
                return self._reject(400, "sha256 must be 64 hex characters")
            try:
                ingest.store(meta["project_id"]).ensure()
                if meta["slot"] not in ingest.slots(meta["project_id"]):
                    return self._reject(400, f"Unknown slot {meta['slot']}")
            except IngestError as error:
                return self._reject(error.status, str(error))
            except (ArgonError, StorageError) as error:
                return self._reject(502, str(error))
            return change

        def _post_finish(self, upload, meta):
            path = (upload.get("Storage") or {}).get("Path", "")
            if not path or not os.path.exists(path):
                log.error("tusd upload %s has no file on disk", upload.get("ID"))
                return {}
            try:
                ingest.receive(
                    meta.get("project_id", ""), meta.get("slot", ""), path, meta.get("filename", "file"),
                    expected_sha256=meta.get("sha256", ""), language=meta.get("language", ""),
                    version_id=meta.get("version_id", ""), uploaded_by=meta.get("operator", ""),
                    source="lan_app",
                )
            except (IngestError, StorageError, ArgonError) as error:
                log.error("upload %s (%s) not ingested: %s", upload.get("ID"), meta.get("filename"), error)
            finally:
                info = path + ".info"
                if os.path.exists(info):
                    os.remove(info)
            return {}

    return Handler


def serve(ingest, config):
    server = ThreadingHTTPServer((config.listen_host, config.listen_port), make_handler(ingest, config))
    log.info("argon-ingest listening on %s:%s", config.listen_host, config.listen_port)
    server.serve_forever()
