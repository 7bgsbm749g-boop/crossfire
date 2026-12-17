"""Crossfire dashboard indexing and privacy checks."""

import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
import crossfire_stats as stats


class DashboardTest(unittest.TestCase):
    def test_record_updates_the_same_private_finding_and_exports_only_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {"database": str(root / "db"), "export": str(root / "snapshot.json")}
            (root / "dashboard.json").write_text(json.dumps(config))
            (root / "config.json").write_text(json.dumps({"record_dir": str(root / "records")}))
            payload = root / "in.json"

            def record(n, data):
                payload.write_text(json.dumps(data))
                out = subprocess.check_output(
                    [sys.executable, str(BIN / "crossfire"), "record", "--repo", "owner/private",
                     "--pr", "14", "--round", str(n), "--head", str(n) * 40,
                     "--repo-dir", tmp, "--input", str(payload)],
                    cwd=tmp, env={**os.environ, "CROSSFIRE_CONFIG": tmp},
                )
                self.assertEqual(json.loads(out)["warnings"], [])
                return json.loads(Path(config["export"]).read_bytes())

            finding = {"id": "secret", "title": "owner private", "severity": "P1",
                       "file": "private.py", "line": 5,
                       "found_by": ["GPT-6.3 Astra", "gpt-6.3-astra", "private label"]}
            record(1, {"findings": [finding]})
            resolved = {"resolved": [{"id": "secret", "outcome": "fixed"}],
                        "declined": [{"id": "other", "severity": "P2", "title": "private"}]}
            record(2, resolved)
            result = record(2, resolved)
            self.assertNotIn("private", json.dumps(result))
            self.assertNotIn("secret", json.dumps(result))
            self.assertEqual(len(result["prs"][0]["rounds"]), 2)
            self.assertEqual([r[2] for r in result["findings"]], ["fixed", "declined"])
            self.assertEqual(result["findings"][0][3], ["GPT-6.3 Astra", "Other"])

    def test_changed_lines_and_repeated_files(self):
        patch = io.BytesIO(b"diff --git a/file b/file\n+++ b/file\n@@ -1,0 +2,3 @@\n@@ -8 +10,0 @@\n")
        ranges, growth = stats.read_patch(patch)
        self.assertEqual(growth, [3, 1])
        self.assertTrue(stats.in_fix(ranges, "file", 4))
        self.assertFalse(stats.in_fix(ranges, "file", 5))
        self.assertIsNone(stats.in_fix(None, "file", 4))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        rows = [["org/project", "pr:1", str(n), "2025-03-04", "P1", "fixed", [], "2", n,
                 n > 1, "Public title", None, "file"] for n in range(1, 4)]
        batch = {"prs": [["org/project", "pr:1", "Public PR", "2"]], "rounds": [], "findings": rows}
        stats.index(db, [batch])
        rows[0][7], rows[0][5] = "1", "open"
        stats.index(db, [batch])
        data = stats.snapshot(db)
        self.assertEqual(data["prs"][0]["number"], 1)
        self.assertEqual([row[-1] for row in data["findings"]], [False, False, True])
        self.assertEqual(data["findings"][0][2], "fixed")
