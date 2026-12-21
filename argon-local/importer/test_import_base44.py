import json
import tempfile
import unittest
from pathlib import Path

import import_base44 as imp


class NamesAndSchemas(unittest.TestCase):
    def test_table_name(self):
        self.assertEqual(imp.table_name("CcslShot"), "ccsl_shot")
        self.assertEqual(imp.table_name("User"), "user")
        self.assertEqual(imp.table_name("WorkVersion"), "work_version")

    def test_table_name_rejects_sql(self):
        for bad in ["ccsl", "Shot; DROP", "A-b", ""]:
            with self.assertRaises(ValueError):
                imp.table_name(bad)

    def test_strip_jsonc_keeps_urls_in_strings(self):
        text = '{\n // nota\n "url": "https://x.y/a//b", /* bloque */ "n": 1,\n}'
        self.assertEqual(json.loads(imp.strip_jsonc(text)), {"url": "https://x.y/a//b", "n": 1})

    def test_strip_jsonc_escaped_quote(self):
        text = '{"a": "dice \\"// no\\" aqui"}'
        self.assertEqual(json.loads(imp.strip_jsonc(text))["a"], 'dice "// no" aqui')

    def test_digest_ignores_order(self):
        a, b = {"id": "1", "x": 1}, {"id": "2", "y": [1, 2]}
        self.assertEqual(imp.digest([a, b]), imp.digest([b, a]))
        self.assertNotEqual(imp.digest([a]), imp.digest([b]))

    def test_ddl_promotes_columns(self):
        sql = imp.ddl("CcslShot")
        self.assertIn("CREATE TABLE IF NOT EXISTS \"ccsl_shot\"", sql)
        for col in imp.PROMOTED:
            self.assertIn(f"{col} text GENERATED ALWAYS AS (data->>'{col}') STORED", sql)


class ExportFiles(unittest.TestCase):
    def test_read_export_detects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            recs = [{"id": "a", "v": 1}]
            (folder / "Work.jsonl").write_text(imp.canonical(recs[0]) + "\n")
            (folder / "manifest.json").write_text(json.dumps(
                {"entities": {"Work": {"count": 1, "sha256": imp.digest(recs)}}}))
            _, data = imp.read_export(folder)
            self.assertEqual(data["Work"], recs)
            (folder / "Work.jsonl").write_text(imp.canonical({"id": "a", "v": 2}) + "\n")
            with self.assertRaises(SystemExit):
                imp.read_export(folder)


if __name__ == "__main__":
    unittest.main()
