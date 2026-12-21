import hashlib
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from argon_ingest.api import make_handler
from argon_ingest.config import Config
from argon_ingest.processor import Ingest, IngestError
from argon_ingest.storage import normalize_name

SLOTS = [
    {"id": "picture_proxy", "folder": "01-PICTURE/PROXY", "multiple": False},
    {"id": "sound_dialogue", "folder": "03-SOUND/DIALOGUE", "multiple": False},
    {"id": "sound_printmaster", "folder": "03-SOUND/PRINTMASTER", "multiple": True},
    {"id": "subs", "group": "subs", "folder": "04-SUBS", "multiple": True, "per_language": True},
    {"id": "docs_edl", "folder": "05-DOCS/EDL", "multiple": True},
    {"id": "sound_stems", "folder": "03-SOUND/STEMS", "multiple": True},
]


class FakeArgon:
    def __init__(self):
        self.reports = []
        self.legacy = []

    def projects(self):
        return [{"id": "p1", "title": "35 días", "server_folder": "35DIAS", "versions": [],
                 "legacy_paths": self.legacy}]

    def manifest(self, project_id):
        return {"ok": True, "project": {"id": project_id}, "slots": [dict(slot, files=[]) for slot in SLOTS]}

    def report(self, project_id, files):
        self.reports.append((project_id, files))
        return [{"ok": True}]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.config = Config(media_root=self.root, ingest_token="secret", inbox_settle_seconds=0)
        self.argon = FakeArgon()
        self.ingest = Ingest(self.config, self.argon)
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root)
        shutil.rmtree(self.tmp)

    def upload(self, name, data):
        path = os.path.join(self.tmp, f"upload-{time.time_ns()}")
        with open(path, "wb") as handle:
            handle.write(data)
        return path


class NamingTests(unittest.TestCase):
    def test_normalize_removes_spaces_and_underscores(self):
        self.assertEqual(normalize_name("35 DIAS_PROXY final.MOV"), "35-DIAS-PROXY-final.mov")
        self.assertEqual(normalize_name("../../etc/passwd"), "passwd")
        self.assertEqual(normalize_name("ñandú (v2).srt"), "and-v2.srt")


class LanguageTests(unittest.TestCase):
    def test_normalize(self):
        from argon_ingest.storage import safe_language
        self.assertEqual(safe_language("ENG"), "en")
        self.assertEqual(safe_language("es_mx"), "es-MX")
        self.assertEqual(safe_language("ESMX"), "es-MX")
        self.assertEqual(safe_language("es-419"), "es-419")
        self.assertEqual(safe_language("pt-BR"), "pt-BR")
        self.assertEqual(safe_language("../x"), "")


class ReceiveTests(Base):
    def test_receive_places_file_and_reports(self):
        data = b"proxy-bytes"
        record = self.ingest.receive("p1", "picture_proxy", self.upload("x", data), "35DIAS PROXY.mov",
                                     sha(data), uploaded_by="op@oxido.tv")
        self.assertEqual(record["rel_path"], "01-PICTURE/PROXY/35DIAS-PROXY.mov")
        self.assertTrue(os.path.exists(os.path.join(self.root, "35DIAS", record["rel_path"])))
        self.assertTrue(record["abs_path"].endswith("/35DIAS/01-PICTURE/PROXY/35DIAS-PROXY.mov"))
        self.assertEqual(self.argon.reports[0][1][0]["sha256"], sha(data))
        manifest = json.load(open(os.path.join(self.root, "35DIAS", "MANIFEST.json")))
        self.assertIn(record["rel_path"], manifest["files"])

    def test_hash_mismatch_is_quarantined(self):
        with self.assertRaises(IngestError) as ctx:
            self.ingest.receive("p1", "picture_proxy", self.upload("x", b"abc"), "a.mov", sha(b"other"))
        self.assertEqual(ctx.exception.status, 422)
        rejected = os.path.join(self.root, "35DIAS", "00-INBOX", "_rejected")
        self.assertEqual(len(os.listdir(rejected)), 1)
        self.assertEqual(self.argon.reports, [])

    def test_subtitles_go_to_language_folder(self):
        data = b"1\n00:00:01,000 --> 00:00:02,000\nHola\n"
        record = self.ingest.receive("p1", "subs", self.upload("s", data), "MIPELI_es.srt", sha(data), language="es-MX")
        self.assertEqual(record["rel_path"], "04-SUBS/es-MX/MIPELI-es.srt")
        self.assertEqual(record["language"], "es-MX")

    def test_same_content_is_not_duplicated_and_new_content_gets_version(self):
        self.ingest.receive("p1", "docs_edl", self.upload("a", b"v1"), "cut.edl", sha(b"v1"))
        again = self.ingest.receive("p1", "docs_edl", self.upload("b", b"v1"), "cut.edl", sha(b"v1"))
        changed = self.ingest.receive("p1", "docs_edl", self.upload("c", b"v2"), "cut.edl", sha(b"v2"))
        self.assertEqual(again["rel_path"], "05-DOCS/EDL/cut.edl")
        self.assertEqual(changed["rel_path"], "05-DOCS/EDL/cut-v2.edl")

    def test_unknown_slot(self):
        with self.assertRaises(IngestError):
            self.ingest.receive("p1", "nope", self.upload("x", b"x"), "a.txt")


class InboxTests(Base):
    def make_delivery(self, files, checksums=True):
        base = os.path.join(self.root, "35DIAS", "00-INBOX", "MIPELI-THEATRICAL")
        lines = []
        for rel, data in files.items():
            path = os.path.join(base, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(data)
            lines.append(f"{sha(data)}  {rel}")
        if checksums:
            with open(os.path.join(base, "CHECKSUMS.sha256"), "w") as handle:
                handle.write("\n".join(lines) + "\n")
        return base

    def test_complete_delivery_is_classified_and_archived(self):
        self.make_delivery({
            "01-PRINTMASTER/MIPELI-THEATRICAL-esMX-PM-51-L.wav": b"L",
            "01-SUBTITLES/es-MX/MIPELI-THEATRICAL-esMX-SUB.ttml": b"<tt/>",
        })
        result = self.ingest.process_inbox("p1", now=time.time() + 10)
        self.assertEqual(result[0]["received"], 2)
        self.assertEqual(result[0]["pending"], [])
        project = os.path.join(self.root, "35DIAS")
        self.assertTrue(os.path.exists(os.path.join(project, "03-SOUND/PRINTMASTER/MIPELI-THEATRICAL-esMX-PM-51-L.wav")))
        self.assertTrue(os.path.exists(os.path.join(project, "04-SUBS/es-MX/MIPELI-THEATRICAL-esMX-SUB.ttml")))
        self.assertEqual(len(os.listdir(os.path.join(project, "00-INBOX", "_done"))), 1)
        self.assertEqual(self.argon.reports[0][1][0]["source"], "media_shuttle")

    def test_unknown_folder_and_missing_checksum_stay_pending(self):
        base = self.make_delivery({"10-SESSION/mix.ptx": b"session", "01-PRINTMASTER/a.wav": b"a"})
        with open(os.path.join(base, "01-PRINTMASTER", "b.wav"), "wb") as handle:
            handle.write(b"not listed")
        result = self.ingest.process_inbox("p1", now=time.time() + 10)
        reasons = sorted(item["reason"] for item in result[0]["pending"])
        self.assertEqual(reasons, ["no slot for this folder", "not listed in CHECKSUMS.sha256"])
        self.assertTrue(os.path.isdir(base))  # la entrega queda en la bandeja hasta resolverla
        manifest = json.load(open(os.path.join(self.root, "35DIAS", "MANIFEST.json")))
        self.assertEqual(len(manifest["inbox_pending"]), 2)

    def test_delivery_still_arriving_is_skipped(self):
        self.make_delivery({"01-PRINTMASTER/a.wav": b"a"})
        self.config.inbox_settle_seconds = 3600
        self.assertEqual(self.ingest.process_inbox("p1"), [])


class RescanVerifyTests(Base):
    def test_rescan_registers_manual_copies_and_verify_detects_changes(self):
        folder = os.path.join(self.root, "35DIAS", "03-SOUND", "DIALOGUE")
        os.makedirs(folder)
        with open(os.path.join(folder, "DIALOGUE.wav"), "wb") as handle:
            handle.write(b"dialogue")
        found = self.ingest.rescan("p1")
        self.assertEqual(found[0]["source"], "manual")
        self.assertEqual(self.ingest.rescan("p1"), [])  # ya registrado
        with open(os.path.join(folder, "DIALOGUE.wav"), "wb") as handle:
            handle.write(b"tampered")
        problems = self.ingest.verify("p1")
        self.assertEqual(problems[0]["status"], "rejected")


class AdoptTests(Base):
    def existing(self, rel, data):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def test_adopt_moves_existing_file_and_updates_project_path(self):
        old = self.existing("35D/35D_PROXY_TC.mov", b"quicktime")
        [record] = self.ingest.adopt("p1", "picture_proxy", [old])
        self.assertEqual(record["rel_path"], "01-PICTURE/PROXY/35D-PROXY-TC.mov")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(record["abs_path"].endswith("35DIAS/01-PICTURE/PROXY/35D-PROXY-TC.mov"))
        self.assertEqual(record["source"], "manual")
        self.assertEqual(self.argon.reports[0][1][0]["sha256"], sha(b"quicktime"))

    def test_adopt_link_keeps_original(self):
        old = self.existing("35D/35D_DIALOGUE.wav", b"wav")
        [record] = self.ingest.adopt("p1", "sound_dialogue", [old], link=True)
        self.assertTrue(os.path.exists(old))
        self.assertEqual(os.stat(old).st_ino, os.stat(record["abs_path"]).st_ino)

    def test_adopt_refuses_files_outside_media_root(self):
        outside = os.path.join(self.tmp, "x.mov")
        open(outside, "wb").close()
        with self.assertRaises(IngestError):
            self.ingest.adopt("p1", "picture_proxy", [outside])


class LookupTests(Base):
    def put(self, rel, data):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def item(self, data, slot, name="x"):
        return {"sha256": sha(data), "size": len(data), "name": name, "slot": slot}

    def test_absent(self):
        [result] = self.ingest.lookup("p1", [self.item(b"new", "sound_stems")])
        self.assertEqual(result["status"], "absent")

    def test_registered_file_is_not_resent(self):
        self.ingest.receive("p1", "subs", self.upload("s", b"subs"), "a.srt", sha(b"subs"), language="en")
        [result] = self.ingest.lookup("p1", [self.item(b"subs", "subs")])
        self.assertEqual(result["status"], "registered")
        self.assertEqual(result["rel_path"], "04-SUBS/en/a.srt")

    def test_unregistered_file_inside_slot_is_registered_in_place(self):
        path = self.put("35DIAS/04-SUBS/en/old.srt", b"old subs")
        [result] = self.ingest.lookup("p1", [dict(self.item(b"old subs", "subs"), language="en")])
        self.assertEqual(result["status"], "adopted")
        self.assertEqual(result["rel_path"], "04-SUBS/en/old.srt")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.argon.reports[-1][1][0]["source"], "manual")

    def test_file_elsewhere_in_project_is_linked_into_slot(self):
        path = self.put("35DIAS/viejo/35D_PROXY.mov", b"quicktime")
        [result] = self.ingest.lookup("p1", [self.item(b"quicktime", "picture_proxy", "35D_PROXY.mov")])
        self.assertEqual(result["status"], "adopted")
        self.assertTrue(os.path.exists(path))  # el original sigue donde estaba
        linked = os.path.join(self.root, "35DIAS", result["rel_path"])
        self.assertEqual(os.stat(path).st_ino, os.stat(linked).st_ino)

    def test_legacy_folder_from_argon_paths_is_searched(self):
        legacy = self.put("35D/35D_DIALOGUE.wav", b"dialogue")
        self.argon.legacy = [legacy]
        self.ingest._projects = {}
        [result] = self.ingest.lookup("p1", [self.item(b"dialogue", "sound_dialogue")])
        self.assertEqual(result["status"], "adopted")

    def test_same_size_different_content_is_absent(self):
        self.put("35DIAS/otro.wav", b"AAAA")
        [result] = self.ingest.lookup("p1", [self.item(b"BBBB", "sound_stems")])
        self.assertEqual(result["status"], "absent")

    def test_hash_cache_avoids_rehashing(self):
        self.put("35DIAS/viejo/a.wav", b"data")
        self.ingest.lookup("p1", [self.item(b"zzzz", "sound_stems")])
        cache = json.load(open(os.path.join(self.root, "35DIAS", "MANIFEST.json")))["hash_cache"]
        self.assertEqual(len(cache), 1)

    def test_receive_discards_duplicate_in_same_slot(self):
        first = self.ingest.receive("p1", "sound_stems", self.upload("a", b"stem"), "A.wav", sha(b"stem"))
        second = self.ingest.receive("p1", "sound_stems", self.upload("b", b"stem"), "B.wav", sha(b"stem"))
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["rel_path"], first["rel_path"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "35DIAS", "03-SOUND/STEMS/B.wav")))


class InitTests(Base):
    def test_init_creates_slot_folders(self):
        created = self.ingest.init("p1")
        self.assertIn("04-SUBS", created)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "35DIAS", "00-INBOX")))
        self.assertEqual(self.ingest.init("p1"), [])


class ApiTests(Base):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.ingest, self.config))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        super().tearDown()

    def request(self, method, path, body=None, token="secret"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())

    def test_projects_requires_token(self):
        self.assertEqual(self.request("GET", "/api/projects", token="")[0], 401)
        self.assertEqual(self.request("GET", "/api/projects", token="wrong")[0], 401)
        status, body = self.request("GET", "/api/projects")
        self.assertEqual(status, 200)
        self.assertEqual(body["projects"][0]["server_folder"], "35DIAS")

    def test_manifest(self):
        status, body = self.request("GET", "/api/projects/p1/manifest")
        self.assertEqual(status, 200)
        self.assertIn("inbox_pending", body)

    def hook(self, kind, meta, auth="Bearer secret", path=""):
        event = {"Upload": {"ID": "u1", "MetaData": meta, "Storage": {"Path": path}},
                 "HTTPRequest": {"Header": {"Authorization": [auth]}}}
        return self.request("POST", "/hooks/tusd", {"Type": kind, "Event": event}, token="")[1]

    def test_tusd_pre_create_validates(self):
        meta = {"project_id": "p1", "slot": "picture_proxy", "filename": "a.mov", "sha256": "a" * 64, "operator": "op"}
        self.assertEqual(self.hook("pre-create", meta), {})
        self.assertTrue(self.hook("pre-create", meta, auth="Bearer bad")["RejectUpload"])
        self.assertTrue(self.hook("pre-create", {**meta, "slot": "nope"})["RejectUpload"])
        self.assertTrue(self.hook("pre-create", {**meta, "sha256": "xyz"})["RejectUpload"])

    def test_tusd_pre_create_accepts_argon_session(self):
        from http.server import BaseHTTPRequestHandler

        class FakeApi(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):  # noqa: N802
                ok = self.path == "/api/apps/app1/entities/User/me" and self.headers.get("Authorization") == "Bearer sess-ok"
                body = json.dumps({"email": "ana@oxido.tv", "role": "user"} if ok else {"error": "no"}).encode()
                self.send_response(200 if ok else 401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        api = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.shutdown)
        self.config.argon_local_api = f"http://127.0.0.1:{api.server_address[1]}"
        self.config.argon_app_id = "app1"
        meta = {"project_id": "p1", "slot": "subs", "filename": "a.srt", "sha256": "b" * 64, "operator": "someone-else"}
        answer = self.hook("pre-create", meta, auth="Bearer sess-ok")
        # The operator is whoever owns the session, whatever the browser sent.
        self.assertEqual(answer["ChangeFileInfo"]["MetaData"]["operator"], "ana@oxido.tv")
        self.assertTrue(self.hook("pre-create", meta, auth="Bearer sess-bad")["RejectUpload"])
        self.assertTrue(self.hook("pre-create", meta, auth="")["RejectUpload"])
        # The same session opens the packing list; a bad one does not.
        self.assertEqual(self.request("GET", "/api/projects/p1/manifest", token="sess-ok")[0], 200)
        self.assertEqual(self.request("GET", "/api/projects/p1/manifest", token="sess-bad")[0], 401)

    def test_tusd_post_finish_ingests(self):
        data = b"wav-data"
        path = self.upload("u1", data)
        open(path + ".info", "w").close()
        meta = {"project_id": "p1", "slot": "sound_dialogue", "filename": "DIALOGUE.wav",
                "sha256": sha(data), "operator": "op@oxido.tv"}
        self.hook("post-finish", meta, path=path)
        self.assertTrue(os.path.exists(os.path.join(self.root, "35DIAS", "03-SOUND/DIALOGUE/DIALOGUE.wav")))
        self.assertFalse(os.path.exists(path + ".info"))
        self.assertEqual(self.argon.reports[0][1][0]["uploaded_by"], "op@oxido.tv")


if __name__ == "__main__":
    unittest.main()


class SubtitleApiTests(ApiTests):
    def test_subtitle_files_only_registered_subs(self):
        subs = next(slot for slot in SLOTS if slot.get("group") == "subs")
        folder = os.path.join(self.root, "35DIAS", subs["folder"], "en")
        os.makedirs(folder)
        with open(os.path.join(folder, "a.xml"), "wb") as handle:
            handle.write(b"<tt/>")
        with open(os.path.join(self.root, "35DIAS", "secret.txt"), "wb") as handle:
            handle.write(b"no")
        rel = f"{subs['folder']}/en/a.xml"
        registered = {"rel_path": rel, "status": "received", "language": "en", "received_at": "2026-12-21"}
        self.argon.manifest = lambda project_id: {"slots": [dict(slot, files=[registered] if slot is subs else []) for slot in SLOTS]}

        status, body = self.request("GET", "/api/projects/p1/subtitles")
        self.assertEqual(status, 200)
        self.assertEqual([f["rel_path"] for f in body["files"]], [rel])

        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        conn.request("GET", "/api/projects/p1/subtitles/file?path=" + rel, headers={"Authorization": "Bearer secret"})
        response = conn.getresponse()
        self.assertEqual((response.status, response.read()), (200, b"<tt/>"))
        for other in ("secret.txt", "../35DIAS/secret.txt", f"{subs['folder']}/en/../../secret.txt"):
            self.assertEqual(self.request("GET", "/api/projects/p1/subtitles/file?path=" + other)[0], 404)
        self.assertEqual(self.request("GET", "/api/projects/p1/subtitles", token="")[0], 401)

    def test_cloud_session_reads_subtitles_only(self):
        from http.server import BaseHTTPRequestHandler

        class FakeCloud(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):  # noqa: N802
                ok = self.path == "/api/apps/app1/entities/User/me" and self.headers.get("Authorization") == "Bearer cloud-ok"
                body = json.dumps({"email": "ana@oxido.tv"} if ok else {"error": "no"}).encode()
                self.send_response(200 if ok else 403)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        cloud = ThreadingHTTPServer(("127.0.0.1", 0), FakeCloud)
        threading.Thread(target=cloud.serve_forever, daemon=True).start()
        self.addCleanup(cloud.shutdown)
        self.config.argon_cloud_api = f"http://127.0.0.1:{cloud.server_address[1]}"
        self.config.argon_app_id = "app1"
        self.assertEqual(self.request("GET", "/api/projects/p1/subtitles", token="cloud-ok")[0], 200)
        self.assertEqual(self.request("GET", "/api/projects/p1/subtitles", token="cloud-bad")[0], 401)
        # A Base44 session opens nothing else on Rocky.
        self.assertEqual(self.request("GET", "/api/projects/p1/manifest", token="cloud-ok")[0], 401)
        self.assertEqual(self.request("GET", "/api/projects", token="cloud-ok")[0], 401)

        def preflight(origin, path="/api/projects/p1/subtitles"):
            conn = http.client.HTTPConnection("127.0.0.1", self.port)
            conn.request("OPTIONS", path, headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
            response = conn.getresponse()
            response.read()
            return response.status, response.getheader("Access-Control-Allow-Origin"), \
                response.getheader("Access-Control-Allow-Private-Network")

        self.assertEqual(preflight("https://oqc.base44.app"), (204, "https://oqc.base44.app", "true"))
        self.assertEqual(preflight("https://evil.example")[1], None)
        self.assertEqual(preflight("https://oqc.base44.app", "/api/projects/p1/manifest")[1], None)
