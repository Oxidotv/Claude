"""Cliente de las funciones de ArGON. Rocky es el único que habla con ArGON (por Internet,
solo datos); la app de Mac habla solo con Rocky por la red local."""

import json
import urllib.error
import urllib.request


class ArgonError(Exception):
    def __init__(self, status, message):
        super().__init__(f"ArGON {status}: {message}")
        self.status = status
        self.message = message


class ArgonClient:
    def __init__(self, functions_url, worker_key, timeout=60):
        if not functions_url or not worker_key:
            raise ValueError("ARGON_FUNCTIONS_URL and ARGON_WORKER_KEY are required")
        self.functions_url = functions_url.rstrip("/")
        self.worker_key = worker_key
        self.timeout = timeout

    def call(self, name, body):
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.functions_url}/{name}",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "X-Worker-Key": self.worker_key},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode("utf-8")).get("error", "")
            except Exception:  # noqa: BLE001 - cuerpo no JSON
                detail = error.reason
            raise ArgonError(error.code, detail) from None
        except urllib.error.URLError as error:
            raise ArgonError(0, str(error.reason)) from None
        if payload.get("ok") is False:
            raise ArgonError(payload.get("status", 500), payload.get("error", "error"))
        return payload

    def projects(self):
        return self.call("ingestProjects", {}).get("projects", [])

    def manifest(self, project_id):
        return self.call("ingestManifest", {"project_id": project_id})

    def report(self, project_id, files):
        """files: [{slot, rel_path, abs_path, original_name, size, sha256, language?,
        version_id?, status?, source?, uploaded_by?}] (máximo 500 por llamada)."""
        results = []
        for start in range(0, len(files), 500):
            results.append(self.call("ingestReport", {"project_id": project_id, "files": files[start:start + 500]}))
        return results
