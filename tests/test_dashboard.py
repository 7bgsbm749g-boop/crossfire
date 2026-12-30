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
                        "declined": [{"id": "other", "severity": "P2", "title": "private",
                                      "found_by": ["GPT-6.3 Astra"]}]}
            record(2, resolved)
            result = record(2, resolved)
            self.assertNotIn("private", json.dumps(result))
            self.assertNotIn("secret", json.dumps(result))
            self.assertEqual(len(result["prs"][0]["rounds"]), 2)
            self.assertEqual([r[2] for r in result["findings"]], ["fixed", "declined"])
            self.assertEqual(result["findings"][0][3], ["GPT-6.3 Astra", "Other"])

    def test_review_methods_are_kept_and_unattributed_findings_are_left_out(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        ref = ["o/r", "pr:1"]
        known = ref + [1, "2025-03-03", 3, ["Claude Opus 5.5", "GPT-6.3 Astra"], "1", None, None, "a", None,
                       {"Claude Opus 5.5": "opus-review", "GPT-6.3 Astra": "", "private label": "x"}]
        # An older client resends the round without methods; the known methods stay.
        resent = known[:11]
        resent[6] = "2"
        stray = ref + ["S", "2025-03-03", "P1", "open", [], "1", 1, None, None, None, "a.txt", 1]
        stats.index(db, [{"prs": [ref + [None, "1"]], "rounds": [known], "findings": [stray]},
                         {"prs": [], "rounds": [resent], "findings": []}])
        data = stats.snapshot(db)
        self.assertEqual(data["prs"][0]["rounds"][0][6], {"Claude Opus 5.5": "opus-review", "GPT-6.3 Astra": ""})
        self.assertEqual(data["findings"], [])

    def test_changed_lines_and_repeated_files(self):
        patch = io.BytesIO(b"diff --git a/file b/file\n+++ b/file\n@@ -1,0 +2,3 @@\n@@ -8 +10,0 @@\n")
        ranges, growth = stats.read_patch(patch)
        self.assertEqual(growth, [3, 1])
        self.assertTrue(stats.in_fix(ranges, "file", 4))
        self.assertFalse(stats.in_fix(ranges, "file", 5))
        self.assertIsNone(stats.in_fix(None, "file", 4))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        rows = [["org/project", "pr:1", str(n), "2025-03-04", "P1", "fixed", ["GPT-6.3 Astra"], "2", n,
                 n > 1, "Public title", None, "file"] for n in range(1, 4)]
        batch = {"prs": [["org/project", "pr:1", "Public PR", "2"]], "rounds": [], "findings": rows}
        stats.index(db, [batch])
        rows[0][7], rows[0][5] = "1", "open"
        stats.index(db, [batch])
        data = stats.snapshot(db)
        self.assertEqual(data["prs"][0]["number"], 1)
        self.assertEqual([row[-1] for row in data["findings"]], [False, False, True])
        self.assertEqual(data["findings"][0][2], "fixed")

    def test_offline_discovery_after_resolution_and_local_replay(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        ref = ["owner/project", "pr:7"]
        resolution = ref + ["A", None, None, "fixed", [], "2", None, None, None, None, None, 2]
        discovery = ref + ["A", "2025-03-04", "P1", "open", ["Claude Opus 5.5", "Claude Opus 5.5 implementer"],
                           "1", 1, None, "Published", "discussion_r1", "a.txt", 1]
        for row, title, stamp in ((resolution, None, ""), (discovery, "Project", "1"),
                                  (discovery[:7] + ["3"] + discovery[8:], None, "")):
            stats.index(db, [{"prs": [ref + [title, stamp]], "rounds": [], "findings": [row]}])
        data = stats.snapshot(db)
        self.assertEqual(data["prs"][0]["title"], "Project")
        self.assertEqual(data["findings"][0][:4], ["2025-03-04", "P1", "fixed", ["Claude Opus 5.5"]])
        self.assertEqual(data["findings"][0][7:9], ["Published", "discussion_r1"])
        stats.index(db, [{"prs": [ref + [None, "4"]], "rounds": [], "findings": []}])
        self.assertNotIn("Published", json.dumps(stats.snapshot(db)))

    def test_replacing_snapshot_invalidates_comparisons(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        ref = ["owner/project", "pr:7"]
        first = ref + [1, "2025-03-04", 3, ["custom"], "1", None, 100, "a", None]
        second = ref + [2, "2025-03-04", 4, [], "2", [2, 3], 105, "b", "a"]
        finding = ref + ["B", "2025-03-04", "P1", "open", ["GPT-6.3 Astra"], "2", 2, True, None, None, "a.txt", 2]
        resolved = ref + ["B", None, None, "fixed", [], "3", None, None, None, None, None, 3]
        stats.index(db, [{"prs": [ref + [None, "1"]], "rounds": [], "findings": [resolved]},
                         {"prs": [], "rounds": [first, second], "findings": [finding]}])
        self.assertTrue(stats.snapshot(db)["findings"][0][6])
        stale = finding.copy()
        stale[7], stale[9] = "1", False
        stats.index(db, [{"prs": [], "rounds": [first, second], "findings": [stale]}])
        self.assertTrue(stats.snapshot(db)["findings"][0][6])
        replay = second.copy()
        replay[3], replay[6] = "2025-04-01", "4"
        stats.index(db, [{"prs": [], "rounds": [replay], "findings": []}])
        self.assertEqual(stats.snapshot(db)["prs"][0]["rounds"][1][1], "2025-03-04")
        self.assertEqual(stats.snapshot(db)["prs"][0]["rounds"][0][3], ["Other"])
        stats.index(db, [{"prs": [], "rounds": [first[:6] + ["3", None, None, "c", None]], "findings": []}])
        data = stats.snapshot(db)
        self.assertIsNone(data["prs"][0]["rounds"][0][5])
        self.assertIsNone(data["prs"][0]["rounds"][1][4])
        self.assertIsNone(data["findings"][0][6])

    def test_review_order_uses_first_submission_without_exporting_times(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)

        def submit(num, clock):
            key = ["owner/project", f"pr:{num}"]
            stamp = "2026-01-01T" + clock + "Z"
            stats.index(db, [{"prs": [key + [None, stamp]], "findings": [],
                              "rounds": [key + [1, stamp[:10], 5, [], stamp, None, None]]}])

        submit(1, "12:30:00")
        submit(2, "09:15:00")
        submit(2, "16:00:00")
        result = stats.snapshot(db)
        self.assertEqual([pr["order"] for pr in result["prs"]], [2, 1])
        self.assertNotIn("09:15", json.dumps(result))
        self.assertNotIn("owner", json.dumps(result))

    def test_gemini_neon_and_tracked_p2_export(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        record = {
            "repo": "org/project", "pr": 9, "updated_at": "2026-12-29T10:00:00Z",
            "rounds": [{"round": 1, "head": "a" * 40, "score": 5, "open": [], "tracked": ["S1"],
                        "recorded_at": "2026-12-29T10:00:00Z"}],
            "reviews": [{"round": 1, "model": "Gemini Neon", "method": None},
                        {"round": 1, "model": "Claude Opus 5.6", "method": "opus-review"}],
            "findings": [{"id": "S1", "first_round": 1, "last_round": 1, "resolved_round": 1,
                          "claim": "Minor retry delay", "final": "P2", "outcome": "tracked",
                          "issue": "#154", "file": "src/a.py", "line": 10,
                          "finders": [{"model": "gemini-4-neon-high", "severity": "P2"}]}],
        }
        pub = {"status": "posted", "comment_url": "https://gh/pr/9#pullrequestreview-10",
               "findings": [], "tracked": ["S1"], "titles": {}}
        batch = stats.record_batch(record, ".", 1, public_title="Public PR", publication=pub)
        stats.index(db, [batch])
        data = stats.snapshot(db)
        self.assertEqual(data["prs"][0]["rounds"][0][3], ["Claude Opus 5.6", "Gemini Neon"])
        self.assertEqual(data["prs"][0]["rounds"][0][6], {"Claude Opus 5.6": "opus-review", "Gemini Neon": ""})
        self.assertEqual(len(data["findings"]), 1)
        row = data["findings"][0]
        self.assertEqual(row[:4], ["2026-12-29", "P2", "tracked", ["Gemini Neon"]])
        self.assertEqual(row[7:9], ["Minor retry delay", "pullrequestreview-10"])

    def test_same_model_plain_and_method_variant_coexist_in_one_round(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        record = {
            "repo": "org/project", "pr": 12, "updated_at": "2026-12-30T01:00:00Z",
            "rounds": [{"round": 1, "head": "b" * 40, "score": 3, "open": ["S1", "S2"],
                        "recorded_at": "2026-12-30T01:00:00Z"}],
            "reviews": [
                {"round": 1, "model": "GPT-6.3 Astra", "method": None},
                {"round": 1, "model": "Gemini Neon", "method": None},
                {"round": 1, "model": "Claude Opus 5.6", "method": None},
                {"round": 1, "model": "Claude Opus 5.6 + opus-review", "method": "opus-review"},
            ],
            "findings": [
                {"id": "S1", "first_round": 1, "last_round": 1, "claim": "Plain find", "final": "P1",
                 "outcome": "open", "file": "src/a.py", "line": 1,
                 "finders": [{"model": "Claude Opus 5.6", "severity": "P1"}]},
                {"id": "S2", "first_round": 1, "last_round": 1, "claim": "Method find", "final": "P2",
                 "outcome": "open", "file": "src/b.py", "line": 2,
                 "finders": [{"model": "Claude Opus 5.6 + opus-review", "severity": "P2"},
                             {"model": "private label + opus-review", "severity": "P2"}]},
            ],
        }
        batch = stats.record_batch(record, ".", 1)
        stats.index(db, [batch])
        data = stats.snapshot(db)
        rnd = data["prs"][0]["rounds"][0]
        self.assertEqual(rnd[3], ["Claude Opus 5.6", "Claude Opus 5.6 + opus-review", "GPT-6.3 Astra", "Gemini Neon"])
        self.assertEqual(rnd[6], {"Claude Opus 5.6": "", "GPT-6.3 Astra": "", "Gemini Neon": ""})
        by_sev = {f[1]: f[3] for f in data["findings"]}
        self.assertEqual(by_sev["P1"], ["Claude Opus 5.6"])
        self.assertEqual(by_sev["P2"], ["Claude Opus 5.6 + opus-review", "Other"])
