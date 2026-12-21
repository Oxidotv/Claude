import hashlib
import json
import os
import shutil
import tempfile
import unittest
import uuid

from argon_ingest import cpp_worker
from argon_ingest.config import Config
from argon_ingest.cpp_worker import (
    CppSettings,
    CppWorker,
    expected_checksums,
    parse_svrl,
    validation_targets,
    verify_tree,
)

cpp_worker.HEARTBEAT_SECONDS = 3600  # sin latidos en segundo plano durante las pruebas


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def mets(entries, root_tag="mets"):
    """Packing list METS mínimo: [(href, data)] -> XML con CHECKSUM SHA-256."""
    files = "".join(
        f'<mets:file ID="f{i}" CHECKSUMTYPE="SHA-256" CHECKSUM="{sha(data)}" SIZE="{len(data)}">'
        f'<mets:FLocat LOCTYPE="URL" xlink:href="{href}"/></mets:file>'
        for i, (href, data) in enumerate(entries)
    )
    return (
        '<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:xlink="http://www.w3.org/1999/xlink">'
        f"<mets:fileSec><mets:fileGrp>{files}</mets:fileGrp></mets:fileSec></mets:mets>"
    ).encode()


class FakeArgon:
    def __init__(self, job=None):
        self.calls = []
        self.job = job

    def call(self, name, body):
        self.calls.append((name, body))
        if name == "workerPull":
            job, self.job = self.job, None
            return {"ok": True, "job": job}
        return {"ok": True}

    def finished(self):
        return [body for name, body in self.calls if name == "workerFinish"]


class FakeCenpackager:
    """Imita a cenpackager: -c crea el paquete; -a añade un subpaquete <tipo>_<uuid> con un
    packingList.xml con los hashes de lo que copia."""

    def __init__(self):
        self.commands = []

    def __call__(self, args, cwd=None, timeout=None):
        self.commands.append(args)
        if "-c" in args:
            pkg = args[args.index("-c") + 1]
            os.makedirs(os.path.join(pkg, "metadata"))
            desc = b"<desc/>"
            write(os.path.join(pkg, "metadata", "descMD_x_0000.xml"), desc)
            write(os.path.join(pkg, "preservationPackingList.xml"), mets([("metadata/descMD_x_0000.xml", desc)]))
            return 0, "created"
        if "-a" in args:
            pkg, source, kind = args[args.index("-p") + 1], args[args.index("-a") + 1], args[args.index("-t") + 1]
            sub = os.path.join(pkg, f"{kind}_{uuid.uuid4()}")
            entries = []
            paths = [source] if os.path.isfile(source) else [os.path.join(r, n) for r, _d, ns in os.walk(source) for n in ns]
            for path in paths:
                data = open(path, "rb").read()
                rel = f"data/{os.path.basename(path)}"
                write(os.path.join(sub, rel), data)
                entries.append((rel, data))
            tech = b"<tech/>"
            write(os.path.join(sub, "metadata", "techMD_x_0000.xml"), tech)
            entries.append(("metadata/techMD_x_0000.xml", tech))
            write(os.path.join(sub, "packingList.xml"), mets(entries))
            return 0, "added"
        return 1, "unknown"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.project = os.path.join(self.root, "35DIAS")
        self.config = Config(media_root=self.root)
        self.settings = CppSettings(
            cenpackager_cmd="cenpackager",
            cappuschino_cmd="cappuschino --pkg {pkg}",
            xmllint_cmd="definitely-not-installed-xmllint",
            lto_mount_template=os.path.join(self.root, "ltfs", "{barcode}"),
        )

    def tearDown(self):
        shutil.rmtree(self.root)

    def worker(self, argon, runner):
        return CppWorker(self.config, self.settings, argon, runner=runner, worker_id="test-cpp")

    def build(self):
        write(os.path.join(self.project, "03-SOUND/PRINTMASTER/PM-L.wav"), b"left")
        write(os.path.join(self.project, "03-SOUND/PRINTMASTER/PM-R.wav"), b"right")
        write(os.path.join(self.project, "01-PICTURE/DSM/f.0001.exr"), b"frame1")
        write(os.path.join(self.project, "01-PICTURE/DSM/f.0002.exr"), b"frame2")
        write(os.path.join(self.project, "05-DOCS/EDL/cut.edl"), b"edl")
        job = {
            "id": "j1",
            "type": "cpp_build",
            "params": {
                "package_id": "p1",
                "server_folder": "35DIAS",
                "package_name": "35DIAS-ISAN-0000",
                "sources": [
                    {"slot": "sound_printmaster", "rel_path": "03-SOUND/PRINTMASTER/PM-L.wav", "subpackage": "soundPackage"},
                    {"slot": "sound_printmaster", "rel_path": "03-SOUND/PRINTMASTER/PM-R.wav", "subpackage": "soundPackage"},
                    {"slot": "picture_dsm", "rel_path": "01-PICTURE/DSM/f.0001.exr", "subpackage": "imagePackage"},
                    {"slot": "picture_dsm", "rel_path": "01-PICTURE/DSM/f.0002.exr", "subpackage": "imagePackage"},
                    {"slot": "docs_edl", "rel_path": "05-DOCS/EDL/cut.edl", "subpackage": "extraPackage"},
                ],
                "work": {"title": "35 días"},
            },
        }
        argon = FakeArgon(job)
        runner = FakeCenpackager()
        self.worker(argon, runner).run_once()
        return argon, runner


class BuildTests(Base):
    def test_build_groups_sources_and_reports_subpackages(self):
        argon, runner = self.build()
        result = argon.finished()[0]
        self.assertEqual(result["status"], "done", result)
        types = sorted(sub["type"] for sub in result["result"]["subpackages"])
        # 2 WAV (uno por archivo) + 1 secuencia de imagen (por carpeta) + 1 extras
        self.assertEqual(types, ["extraPackage", "imagePackage", "soundPackage", "soundPackage"])
        self.assertEqual(result["result"]["cpp_key"], "99-CPP/35DIAS-ISAN-0000")
        self.assertGreater(result["result"]["total_bytes"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.project, "99-CPP/.staging/35DIAS-ISAN-0000")))
        self.assertTrue(os.path.exists(os.path.join(self.project, "99-CPP/35DIAS-ISAN-0000.argon-work.json")))

    def test_rebuild_keeps_previous_package(self):
        self.build()
        self.build()
        previous = os.listdir(os.path.join(self.project, "99-CPP/.previous"))
        self.assertEqual(len(previous), 1)

    def test_missing_source_fails_the_job(self):
        job = {"id": "j2", "type": "cpp_build", "params": {
            "package_id": "p1", "server_folder": "35DIAS", "package_name": "X-1",
            "sources": [{"slot": "subs", "rel_path": "04-SUBS/es/none.srt", "subpackage": "timedTextPackage"}]}}
        argon = FakeArgon(job)
        self.worker(argon, FakeCenpackager()).run_once()
        self.assertEqual(argon.finished()[0]["status"], "failed")
        self.assertIn("Source not found", argon.finished()[0]["error"])
        self.assertFalse(os.path.exists(os.path.join(self.project, "99-CPP/X-1")))

    def test_bad_package_name_is_rejected(self):
        job = {"id": "j3", "type": "cpp_build", "params": {"package_id": "p1", "server_folder": "35DIAS",
                                                            "package_name": "../../etc", "sources": [{}]}}
        argon = FakeArgon(job)
        self.worker(argon, FakeCenpackager()).run_once()
        self.assertEqual(argon.finished()[0]["status"], "failed")


class ChecksumTests(Base):
    def test_expected_checksums_and_fixity(self):
        self.build()
        pkg = os.path.join(self.project, "99-CPP/35DIAS-ISAN-0000")
        expected = expected_checksums(pkg)
        self.assertIn("metadata/descMD_x_0000.xml", expected)
        self.assertTrue(any(rel.endswith("data/PM-L.wav") for rel in expected))
        checked, mismatched, missing = verify_tree(pkg, expected)
        self.assertEqual((mismatched, missing), ([], []))
        wav = next(rel for rel in expected if rel.endswith("PM-L.wav"))
        write(os.path.join(pkg, wav), b"tampered")
        os.remove(os.path.join(pkg, next(rel for rel in expected if rel.endswith("PM-R.wav"))))
        _checked, mismatched, missing = verify_tree(pkg, expected)
        self.assertEqual(len(mismatched), 1)
        self.assertEqual(len(missing), 1)

    def test_fixity_job(self):
        self.build()
        argon = FakeArgon({"id": "f1", "type": "fixity", "params": {
            "package_id": "p1", "server_folder": "35DIAS", "cpp_key": "99-CPP/35DIAS-ISAN-0000", "location": "rocky"}})
        self.worker(argon, FakeCenpackager()).run_once()
        result = argon.finished()[0]["result"]
        self.assertEqual(result["mismatched"], [])
        self.assertGreater(result["checked"], 5)

    def test_cpp_key_outside_99_cpp_is_rejected(self):
        argon = FakeArgon({"id": "f2", "type": "fixity", "params": {
            "package_id": "p1", "server_folder": "35DIAS", "cpp_key": "03-SOUND", "location": "rocky"}})
        self.worker(argon, FakeCenpackager()).run_once()
        self.assertEqual(argon.finished()[0]["status"], "failed")


class LtoTests(Base):
    def test_writes_and_verifies_mounted_tapes_and_reports_missing_ones(self):
        self.build()
        os.makedirs(os.path.join(self.root, "ltfs", "OXD045L9"))
        argon = FakeArgon({"id": "l1", "type": "lto_write", "params": {
            "package_id": "p1", "server_folder": "35DIAS", "cpp_key": "99-CPP/35DIAS-ISAN-0000",
            "copies": [{"copy": "A", "barcode": "OXD045L9", "site": "vault"},
                       {"copy": "B", "barcode": "OXD046L9", "site": "offsite"}]}})
        self.worker(argon, FakeCenpackager()).run_once()
        copies = argon.finished()[0]["result"]["copies"]
        self.assertTrue(copies[0]["ok"])
        self.assertFalse(copies[1]["ok"])
        self.assertIn("not mounted", copies[1]["error"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "ltfs/OXD045L9/35DIAS-ISAN-0000/preservationPackingList.xml")))


class ValidateTests(Base):
    def test_svrl_parsing(self):
        svrl = ('<svrl:schematron-output xmlns:svrl="http://purl.oclc.org/dsdl/svrl">'
                '<svrl:failed-assert test="x"><svrl:text>Exactly one mdRef (cf Table 6)</svrl:text></svrl:failed-assert>'
                '<svrl:failed-assert test="y" role="warning"><svrl:text>just a warning</svrl:text></svrl:failed-assert>'
                '</svrl:schematron-output>')
        self.assertEqual(parse_svrl(svrl), (1, 1, ["Exactly one mdRef (cf Table 6)"]))

    def test_validate_job_runs_cappuschino_per_xml(self):
        self.build()
        pkg = os.path.join(self.project, "99-CPP/35DIAS-ISAN-0000")
        kinds = [kind for kind, _rel in validation_targets(pkg)]
        self.assertIn("preservationPackingList", kinds)
        self.assertIn("descMD_work", kinds)
        self.assertIn("techMD_soundSubpackage", kinds)
        self.assertIn("techMD_imageSubpackage", kinds)
        self.assertNotIn("techMD_extraSubpackage", kinds)

        calls = []

        def cappuschino(args, cwd=None, timeout=None):
            calls.append(args)
            bad = args[-1].endswith("preservationPackingList.xml")
            body = '<svrl:failed-assert><svrl:text>broken</svrl:text></svrl:failed-assert>' if bad else ""
            return (1 if bad else 0), f'<svrl:schematron-output xmlns:svrl="x">{body}</svrl:schematron-output>'

        argon = FakeArgon({"id": "v1", "type": "cpp_validate", "params": {
            "package_id": "p1", "server_folder": "35DIAS", "cpp_key": "99-CPP/35DIAS-ISAN-0000", "profile": "cst"}})
        self.worker(argon, cappuschino).run_once()
        result = argon.finished()[0]["result"]
        self.assertFalse(result["valid"])
        self.assertEqual(result["failed_asserts"], 1)
        self.assertEqual(calls[0][:3], ["cappuschino", "--pkg", pkg])
        self.assertTrue(result["report_key"].startswith("99-CPP/35DIAS-ISAN-0000.reports/"))
        self.assertGreaterEqual(result["warnings"], 1)  # aviso: XSD omitido (sin xmllint)


class StatusBoardTests(Base):
    """El worker CPP escribe su estado para el tablero /status/ de Rocky."""

    def setUp(self):
        super().setUp()
        self.status = os.path.join(self.root, "status", "cpp-worker.json")
        os.makedirs(os.path.dirname(self.status))
        self.settings.status_file = self.status

    def read(self):
        with open(self.status, encoding="utf-8") as handle:
            return json.load(handle)

    def test_empty_pull_marks_idle(self):
        self.worker(FakeArgon(), FakeCenpackager()).run_once()
        data = self.read()
        self.assertEqual(data["state"], "idle")
        self.assertEqual(data["kind"], "cpp")
        self.assertEqual(data["types"], cpp_worker.CPP_JOB_TYPES)
        self.assertEqual((data["pulls"], data["empty_pulls"]), (1, 1))

    def test_finished_build_goes_to_history_with_counts(self):
        self.build()
        data = self.read()
        self.assertEqual(data["state"], "idle")
        self.assertIsNone(data["job"])
        entry = data["history"][0]
        self.assertEqual((entry["type"], entry["status"], entry["project"]), ("cpp_build", "done", "35DIAS"))
        self.assertEqual(entry["package"], "35DIAS-ISAN-0000")
        self.assertEqual(entry["counts"]["subpackages"], 4)

    def test_failed_job_records_error_and_history_survives_restart(self):
        job = {"id": "j9", "type": "cpp_build", "params": {
            "server_folder": "35DIAS", "package_name": "X-1",
            "sources": [{"rel_path": "nope.wav", "subpackage": "soundPackage"}]}}
        self.worker(FakeArgon(job), FakeCenpackager()).run_once()
        self.worker(FakeArgon(), FakeCenpackager()).run_once()  # un worker nuevo conserva el historial
        entry = self.read()["history"][0]
        self.assertEqual(entry["status"], "failed")
        self.assertIn("Source not found", entry["error"])

    def test_progress_updates_current_job(self):
        worker = self.worker(FakeArgon(), FakeCenpackager())
        worker.board.job_started({"id": "j5", "type": "fixity", "params": {"server_folder": "35DIAS"}})
        worker.board._last_write = 0
        cpp_worker.Heartbeat(worker.argon, "j5", worker.board).set(40, "hash")
        job = self.read()["job"]
        self.assertEqual((job["progress"], job["message"], job["type"]), (40, "hash", "fixity"))

    def test_app_error_is_shown(self):
        worker = self.worker(FakeArgon(), FakeCenpackager())
        worker.board.pulled(None, error="ArGON 401: Invalid worker key")
        data = self.read()
        self.assertEqual(data["state"], "app_error")
        self.assertIn("401", data["app_error"])

    def test_unwritable_status_never_breaks_the_worker(self):
        self.settings.status_file = os.path.join(self.root, "no-such-dir", "cpp-worker.json")
        argon, _runner = self.build()
        self.assertEqual(argon.finished()[0]["status"], "done")


if __name__ == "__main__":
    unittest.main()
