"""Unit tests for bin/crossfire. All network and subprocess calls are mocked."""

from __future__ import annotations

import argparse
import collections
import difflib
import hashlib
import importlib.machinery
import importlib.util
import itertools
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("crossfire", str(ROOT / "bin" / "crossfire"))
_spec = importlib.util.spec_from_loader("crossfire", _loader)
ppr = importlib.util.module_from_spec(_spec)
sys.modules["crossfire"] = ppr
_loader.exec_module(ppr)

_ISOLATED = tempfile.TemporaryDirectory()
_ENV = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": _ISOLATED.name})


def setUpModule():
    # Never read the real user config: it may set record_dir and the tests would write there.
    _ENV.start()


def tearDownModule():
    _ENV.stop()
    _ISOLATED.cleanup()


SHA = "a" * 40
SHA2 = "b" * 40
PATCH = "@@ -1,3 +1,4 @@\n line1\n-old\n+new2\n+new3\n line4\n@@ -20,2 +21,2 @@\n ctx21\n-gone\n+here22\n\\ No newline at end of file"


def F(fid="S1", sev="P1", file="src/app.py", line=2, title="Null deref", body="Fix it."):
    return {"id": fid, "severity": sev, "file": file, "line": line, "title": title, "body": body}


def blob_id(text):
    return hashlib.sha1(text.encode()).hexdigest()


class FakeGitHub(ppr.Client):
    """In-memory stand-in for the GitHub REST and GraphQL APIs used by the CLI."""

    mode = "fake"

    def __init__(self, files=None, owner="o", repo="r", pr=1, head=SHA):
        self.base = f"/repos/{owner}/{repo}"
        self.pr = pr
        self.head = head
        self.login = "octo"
        self.files = files if files is not None else [{"filename": "src/app.py", "status": "modified", "patch": PATCH}]
        self.issue_comments: list[dict] = []
        self.reviews: list[dict] = []
        self.threads: list[dict] = []   # {id, resolved, comments:[{id, body, url}], path, line}
        self.calls: list[tuple[str, str, object]] = []
        self.dismissals: list[tuple[int, dict]] = []
        self.next_id = 100
        self.refuse_approve = False
        self.refuse_inline = False
        self.refuse_submit = False
        self.refuse_delete = False
        self.comment_limit: int | None = None           # longest issue comment that is accepted
        self.refuse_comment: str | None = None          # GitHub's reason to refuse every issue comment
        self.hidden: set[int] = set()                   # review comments that the list of a review leaves out
        self.versions: dict[tuple[str, str], str] = {}  # (commit, path) -> the file's text at that commit
        self.refuse_objects = False
        self.base_sha: str | None = None
        # (from sha, to sha) -> changed lines in src/app.py, or a whole compare response
        self.compare: dict[tuple[str, str], int | dict] = {}
        self.lockfile_lines = 0

    def _id(self):
        self.next_id += 1
        return self.next_id

    def _send(self, method, path, body):
        self.calls.append((method, path, body))
        clean, _, query = path.partition("?")
        m = re.search(r"(?:^|&)page=(\d+)", query)
        page = int(m.group(1)) if m else 1
        pr = f"{self.base}/pulls/{self.pr}"
        if method == "GET" and clean == "/user":
            return {"login": self.login}
        if method == "GET" and clean == pr:
            return {"number": self.pr, "head": {"sha": self.head},
                    **({"base": {"sha": self.base_sha}} if self.base_sha else {})}
        if method == "GET" and clean == f"{self.base}/issues/{self.pr}/comments":
            return list(self.issue_comments) if page == 1 else []
        if method == "POST" and clean == f"{self.base}/issues/{self.pr}/comments":
            if self.refuse_comment:
                raise ppr.ApiError(422, self.refuse_comment)
            if self.comment_limit is not None and len(body["body"]) > self.comment_limit:
                raise ppr.ApiError(422, "Validation Failed (body is too long)")
            c = {"id": self._id(), "body": body["body"], "created_at": f"t{self.next_id}"}
            c["html_url"] = f"https://gh/pr/1#issuecomment-{c['id']}"
            self.issue_comments.append(c)
            return c
        m = re.fullmatch(rf"{self.base}/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)", clean)
        if method == "GET" and m:
            if (m.group(1), m.group(2)) not in self.compare:
                raise ppr.ApiError(404, "Not Found")
            if isinstance(self.compare[(m.group(1), m.group(2))], dict):
                return self.compare[(m.group(1), m.group(2))]
            return {"files": [{"filename": "src/app.py", "additions": self.compare[(m.group(1), m.group(2))],
                               "deletions": 0},
                              {"filename": "web/package-lock.json", "additions": self.lockfile_lines, "deletions": 0}]}
        if method == "GET" and clean == f"{pr}/files":
            return list(self.files) if page == 1 else []
        if method == "GET" and clean == f"{pr}/reviews":
            return list(self.reviews) if page == 1 else []
        if method == "POST" and clean == f"{pr}/reviews":
            event = body.get("event")
            if event == "APPROVE" and self.refuse_approve:
                raise ppr.ApiError(422, "Can not approve your own pull request")
            if any(r["state"] == "PENDING" for r in self.reviews):
                raise ppr.ApiError(422, "User can only have one pending review per pull request")
            if self.refuse_inline and body["comments"]:
                raise ppr.ApiError(422, "Unprocessable Entity (Line could not be resolved)")
            rid = self._id()
            state = {"APPROVE": "APPROVED", "COMMENT": "COMMENTED", None: "PENDING"}[event]
            r = {"id": rid, "node_id": f"R{rid}", "state": state, "body": body["body"], "commit_id": body["commit_id"],
                 "html_url": f"https://gh/pr/1#pullrequestreview-{rid}", "user": {"login": "bot[bot]"},
                 "comments": []}
            self.reviews.append(r)
            for c in body["comments"]:
                cid = self._id()
                url = f"https://gh/pr/1#discussion_r{cid}"
                self.threads.append({"id": f"T{cid}", "resolved": False, "path": c["path"], "line": c["line"],
                                     "review": rid, "comments": [{"id": cid, "body": c["body"], "url": url}]})
                r["comments"].append({"id": cid, "body": c["body"], "html_url": url})
            return r
        m = re.fullmatch(rf"{pr}/reviews/(\d+)/comments", clean)
        if method == "GET" and m:
            r = next(r for r in self.reviews if r["id"] == int(m.group(1)))
            return [c for c in r["comments"] if c["id"] not in self.hidden] if page == 1 else []
        m = re.fullmatch(rf"{pr}/reviews/(\d+)/events", clean)
        if method == "POST" and m:
            r = next(r for r in self.reviews if r["id"] == int(m.group(1)))
            assert r["state"] == "PENDING"
            if self.refuse_submit:
                raise ppr.ApiError(422, "Unprocessable Entity")
            r["state"] = {"COMMENT": "COMMENTED", "APPROVE": "APPROVED"}[body["event"]]
            r["body"] = body["body"]
            return r
        m = re.fullmatch(rf"{pr}/reviews/(\d+)", clean)
        if method == "DELETE" and m:
            r = next(r for r in self.reviews if r["id"] == int(m.group(1)))
            assert r["state"] == "PENDING"              # GitHub deletes only a review that is not submitted
            if self.refuse_delete:
                raise ppr.ApiError(403, "Resource not accessible by integration")
            self.threads = [t for t in self.threads if t.get("review") != r["id"]]
            self.reviews.remove(r)
            return r
        m = re.fullmatch(rf"{pr}/reviews/(\d+)/dismissals", clean)
        if method == "PUT" and m:
            self.dismissals.append((int(m.group(1)), body))
            for r in self.reviews:
                if r["id"] == int(m.group(1)):
                    r["state"] = "DISMISSED"
            return {}
        m = re.fullmatch(rf"{pr}/comments/(\d+)/replies", clean)
        if method == "POST" and m:
            cid = self._id()
            for t in self.threads:
                if t["comments"][0]["id"] == int(m.group(1)):
                    t["comments"].append({"id": cid, "body": body["body"], "url": f"https://gh/r{cid}"})
                    return {"id": cid, "html_url": f"https://gh/r{cid}"}
            raise ppr.ApiError(404, "Not Found")
        if method == "POST" and clean == "/graphql":
            return self._graphql(body["query"], body["variables"])
        raise AssertionError(f"unexpected call {method} {path}")

    def put(self, commit, files):
        """The text of each path at a commit (None: no file there)."""
        for path, text in files.items():
            self.versions.pop((commit, path), None)
            if text is not None:
                self.versions[(commit, path)] = text

    def comparison(self, base, head, status="ahead", merge_base=None, renames=()):
        """Set GitHub's answer for `base...head` from the files given with `put`. `renames`: (old path, new path)."""
        merge_base = merge_base or base
        moved = dict(renames)
        files = []
        for path in sorted({p for c, p in self.versions if c in (merge_base, head)} - set(moved)):
            prev = next((o for o, n in moved.items() if n == path), None)
            old, new = self.versions.get((merge_base, prev or path)), self.versions.get((head, path))
            if old == new and not prev:
                continue
            ops = difflib.SequenceMatcher(None, ppr.text_lines(old or ""), ppr.text_lines(new or ""),
                                          autojunk=False).get_opcodes()
            files.append({"filename": path, "sha": blob_id(new if new is not None else old),
                          "status": "renamed" if prev else "added" if old is None else "removed" if new is None
                          else "modified",
                          "deletions": sum(i2 - i1 for t, i1, i2, _, _ in ops if t != "equal"),
                          "additions": sum(j2 - j1 for t, _, _, j1, j2 in ops if t != "equal"),
                          **({"previous_filename": prev} if prev else {}),
                          **({} if "\0" in (old or "") + (new or "") else {"patch": "@@ -1 +1 @@"})})
        self.compare[(base, head)] = {"status": status, "merge_base_commit": {"sha": merge_base}, "files": files}

    def _objects(self, q, v):
        if self.refuse_objects:
            return {"errors": [{"message": "Something went wrong"}]}
        texts = {blob_id(t): t for t in self.versions.values()}
        out = {}
        for key, expr in v.items():
            if not re.fullmatch(r"e\d+", key):
                continue
            commit, colon, path = expr.partition(":")
            text = self.versions.get((commit, path)) if colon else texts.get(expr)
            obj = None
            if text is not None:
                obj = {"__typename": "Blob", "oid": blob_id(text), "byteSize": len(text.encode()),
                       "isBinary": "\0" in text}
                if " text" in q:
                    obj.update(isTruncated=False, text=None if "\0" in text else text)
            elif not colon and any(c == expr for c, _ in self.versions):
                obj = {"__typename": "Commit", "oid": expr}
            out["o" + key[1:]] = obj
        return {"data": {"repository": out}}

    def _graphql(self, q, v):
        if "object(expression" in q:
            return self._objects(q, v)
        if "resolveReviewThread" in q or "unresolveReviewThread" in q:
            want = "unresolveReviewThread" not in q
            for t in self.threads:
                if t["id"] == v["id"]:
                    t["resolved"] = want
                    key = "resolveReviewThread" if want else "unresolveReviewThread"
                    return {"data": {key: {"thread": {"id": t["id"], "isResolved": want}}}}
            return {"errors": [{"message": "not found"}]}
        if "PullRequestReview" in q:
            r = next((r for r in self.reviews if r["node_id"] == v["id"]), None)
            return {"data": {"node": r and {"state": r["state"], "body": r["body"],
                                            "comments": {"totalCount": len(r["comments"])}}}}
        pending = {r["id"] for r in self.reviews if r["state"] == "PENDING"}    # only their author sees them
        nodes = [{"id": t["id"], "isResolved": t["resolved"], "isOutdated": False, "path": t["path"],
                  "line": t["line"], "comments": {"nodes": [{
                      "databaseId": t["comments"][0]["id"], "url": t["comments"][0]["url"],
                      "body": t["comments"][0]["body"], "author": {"login": "bot[bot]"},
                      "state": "PENDING" if t.get("review") in pending else "SUBMITTED"}]}}
                 for t in self.threads]
        return {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}}

    def posts(self, suffix):
        return [c for c in self.calls if c[0] in ("POST", "PUT") and c[1].endswith(suffix)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, data):
        p = Path(self.tmp.name) / name
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return str(p)

    def run_round(self, gh, data, k=1, head=SHA, auth_mode="app", login="bot[bot]", **kw):
        args = argparse.Namespace(**{"repo": "o/r", "pr": 1, "head": head, "round": k,
                                     "reviewers": "Model A, Model B", "input": self.write(f"in{k}.json", data),
                                     **kw})
        auth = ppr.Auth(gh, auth_mode, login, "App not installed on o/r" if auth_mode == "gh" else "")
        return ppr.cmd_round(args, auth)


class TestScore(unittest.TestCase):
    def score(self, *sevs):
        return ppr.compute_score([ppr.Finding(f"S{i}", s, "f", 1, "t", "") for i, s in enumerate(sevs)])

    def test_bands(self):
        self.assertEqual(self.score(), 5)
        self.assertEqual(self.score("P2"), 4)
        self.assertEqual(self.score("P2", "P2", "P2"), 4)
        self.assertEqual(self.score("P1"), 3)
        self.assertEqual(self.score("P1", "P2", "P2"), 3)
        self.assertEqual(self.score("P1", "P1"), 2)
        self.assertEqual(self.score("P1", "P1", "P1", "P2"), 2)
        self.assertEqual(self.score("P0"), 1)
        self.assertEqual(self.score("P0", "P1", "P1"), 1)
        self.assertEqual(self.score("P2", "P0"), 1)

    def test_event_only_approves_at_5(self):
        self.assertEqual([ppr.review_event(s) for s in range(1, 6)],
                         ["COMMENT", "COMMENT", "COMMENT", "COMMENT", "APPROVE"])

    def test_input_score_is_ignored(self):
        inp = ppr.load_round_input({"findings": [F(sev="P0")], "score": 5})
        self.assertEqual(ppr.compute_score(inp.findings), 1)


class TestInput(unittest.TestCase):
    def test_rejects_bad_severity_and_duplicates(self):
        with self.assertRaises(ppr.CliError):
            ppr.load_round_input({"findings": [F(sev="P3")]})
        with self.assertRaises(ppr.CliError):
            ppr.load_round_input({"findings": [F(), F()]})
        with self.assertRaises(ppr.CliError):
            ppr.load_round_input({"findings": [F(fid="bad id")]})
        with self.assertRaises(ppr.CliError):
            ppr.load_round_input({"findings": [F(line=0)]})

    def test_normalises(self):
        inp = ppr.load_round_input({"findings": [F(title="  a \n b ", line=None)], "resolved": ["S0", "S0", "S1"],
                                    "note": "one\nline"})
        self.assertEqual(inp.findings[0].title, "a b")
        self.assertIsNone(inp.findings[0].line)
        self.assertEqual(inp.resolved, ["S0"])  # S1 is still open, so it is not resolved
        self.assertEqual(inp.note, "one line")


class TestDiff(unittest.TestCase):
    def test_patch_lines(self):
        self.assertEqual(ppr.patch_right_lines(PATCH), {1, 2, 3, 4, 21, 22})
        self.assertEqual(ppr.patch_right_lines(None), set())
        self.assertEqual(ppr.patch_right_lines("@@ -0,0 +1,2 @@\n+a\n+b\n"), {1, 2})

    def test_in_diff(self):
        diff = ppr.diff_line_map([{"filename": "a.py", "status": "modified", "patch": PATCH},
                                  {"filename": "gone.py", "status": "removed", "patch": "@@ -1 +0,0 @@\n-x"},
                                  {"filename": "bin.png", "status": "added"}])
        f = lambda file, line: ppr.Finding("S1", "P1", file, line, "t", "")
        self.assertTrue(ppr.in_diff(f("a.py", 22), diff))
        self.assertFalse(ppr.in_diff(f("a.py", 10), diff))   # between hunks
        self.assertFalse(ppr.in_diff(f("a.py", None), diff))
        self.assertFalse(ppr.in_diff(f("gone.py", 1), diff))
        self.assertFalse(ppr.in_diff(f("bin.png", 1), diff))
        self.assertFalse(ppr.in_diff(f("other.py", 1), diff))


class TestMarkers(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(ppr.parse_round_marker("x\n" + ppr.round_marker(3, SHA) + "\n"), (3, SHA))
        self.assertEqual(ppr.parse_review_marker(ppr.review_marker(2, SHA)), (2, SHA))
        self.assertEqual(ppr.parse_finding_marker("body " + ppr.finding_marker("S1.a-2")), "S1.a-2")
        self.assertIsNone(ppr.parse_round_marker("<!-- crossfire:round:1:abc -->"))
        self.assertIsNone(ppr.parse_finding_marker("no marker"))
        self.assertIsNone(ppr.parse_round_marker(None))
        self.assertEqual(ppr.parse_score("### Confidence Score: 4/5"), 4)


class TestRendering(unittest.TestCase):
    def test_a_long_paragraph_keeps_what_fits(self):
        frame = len(ppr.DETAILS_OPEN) + len(ppr.DETAILS_CLOSE)
        cut = ppr.fit_details({"S1": "  A heading\n\n  " + "word " * 4000}, 5000)["S1"]
        self.assertTrue(4500 < len(cut) <= 5000 - frame, len(cut))
        self.assertTrue(cut.endswith("word" + ppr.DETAILS_CUT))            # cut at a word, not at the heading
        # Too little room for a useful text: left out.
        self.assertEqual(ppr.fit_details({"S1": "word " * 4000}, 150 + frame), {"S1": ""})

    def test_inline(self):
        f = ppr.Finding("S1", "P0", "a.py", 3, "Use *after* free [x]", "Explain.\n\nFix.")
        body = ppr.render_inline(f, 2)
        self.assertIn(ppr.ASSET_BASE + "badges/p0.svg", body)
        self.assertIn(r"**Use \*after\* free \[x\]**", body)
        self.assertIn("Explain.\n\nFix.", body)
        self.assertTrue(body.endswith(ppr.finding_marker("S1")))
        self.assertEqual(ppr.parse_finding_marker(body), "S1")

    def test_round_comment(self):
        fs = [ppr.Finding("S2", "P2", "b.py", 9, "Nit", "nit body"),
              ppr.Finding("S1", "P1", "a.py", 3, "Bug", "bug body"),
              ppr.Finding("S3", "P2", "c.py", 50, "Far away", "far body")]
        body = ppr.render_round_comment(
            k=2, sha=SHA, score=3, note="Close, one P1 left.", reviewers="Model A, Model B", findings=fs,
            links={"S1": "https://u/1", "S2": "https://u/2"}, inline={"S1", "S2"}, resolved=["S0", "S9"],
            resolved_info={"S0": {"url": "https://u/0", "title": "Old bug"}})
        self.assertTrue(body.startswith("### Confidence Score: 3/5\n\nClose, one P1 left."))
        self.assertIn("#### Open findings (3: 1 P1 · 2 P2)", body)
        self.assertLess(body.index("Bug"), body.index("Nit"))       # P1 before P2
        self.assertIn("[**Bug**](https://u/1) — `a.py:3` · S1", body)
        self.assertIn("**Far away** — `c.py:50` · S3 · outside the diff", body)
        self.assertIn("far body", body)                               # out-of-diff body is shown here
        self.assertNotIn("bug body", body)                            # inline bodies live in threads
        self.assertIn("#### Resolved since last round", body)
        self.assertIn("- ✅ [S0 · Old bug](https://u/0)", body)
        self.assertIn("- ✅ S9", body)
        self.assertIn(f"<sub>Round 2 · `aaaaaaa` · reviewed by Model A, Model B · crossfire</sub>", body)
        self.assertTrue(body.endswith(ppr.round_marker(2, SHA)))
        for word in ("Summary", "mermaid", "```"):
            self.assertNotIn(word, body)

    def test_found_by(self):
        data = {"findings": [
            {"id": "S1", "severity": "P1", "file": "a.py", "line": 3, "title": "Bug", "body": "b",
             "found_by": ["GPT-6.2 Sol", "Claude Fable 5.2", "GPT-6.2 Sol"]},
            {"id": "S2", "severity": "P2", "file": "b.py", "line": 4, "title": "Nit", "found_by": "Claude Opus 5.5"},
            {"id": "S3", "severity": "P2", "file": "c.py", "line": 5, "title": "Old"}]}
        fs = ppr.load_round_input(data).findings
        self.assertEqual(fs[0].found_by, ["GPT-6.2 Sol", "Claude Fable 5.2"])
        self.assertEqual(fs[1].found_by, ["Claude Opus 5.5"])
        self.assertEqual(fs[2].found_by, [])
        inline = ppr.render_inline(fs[0], 1)
        self.assertIn("<sub>Found by GPT-6.2 Sol and Claude Fable 5.2 · S1 · round 1 · crossfire</sub>", inline)
        self.assertIn("<sub>S3 · round 1 · crossfire</sub>", ppr.render_inline(fs[2], 1))
        three = ppr.Finding("S4", "P1", "d.py", 1, "T", "", ["A", "B", "C"])
        self.assertEqual(ppr.found_by_text(three), "Found by A, B and C")
        body = ppr.render_round_comment(k=1, sha=SHA, score=3, note="", reviewers="A", findings=fs[:1],
                                        links={"S1": "https://u/1"}, inline={"S1"}, resolved=[], resolved_info={})
        self.assertIn("· S1 · found by GPT-6.2 Sol and Claude Fable 5.2", body)
        with self.assertRaises(ppr.CliError):
            ppr.load_round_input({"findings": [dict(data["findings"][0], found_by=[1])]})

    def test_clean_round(self):
        body = ppr.render_round_comment(k=1, sha=SHA, score=5, note="", reviewers="A", findings=[],
                                        links={}, inline=set(), resolved=[], resolved_info={})
        self.assertIn("No open findings.", body)
        self.assertNotIn("Resolved since", body)

    def test_reply_prefix_exact(self):
        self.assertEqual(ppr.reply_prefix("Claude Opus 5.5", "octocat"),
                         "> [!NOTE]\n> 🤖 **Claude Opus 5.5 responding on behalf of octocat**\n\n")

    def test_fallback_note(self):
        note = ppr.fallback_note("octo", "App not installed on o/r")
        self.assertIn("@octo's account", note)
        self.assertTrue(note.startswith("> [!NOTE]"))


class TestRound(Base):
    def test_first_round_posts_one_review_with_the_score_card(self):
        gh = FakeGitHub()
        res = self.run_round(gh, {"findings": [F("S1", "P1", line=2), F("S2", "P2", line=50, title="Elsewhere")],
                                  "note": "One real bug."})
        self.assertEqual(res["status"], "posted")
        self.assertEqual(res["score"], 3)
        self.assertEqual(res["event"], "COMMENT")
        review = gh.posts("/pulls/1/reviews")[0][2]
        self.assertNotIn("event", review)                              # created pending
        self.assertEqual(review["commit_id"], SHA)
        submit = gh.posts("/events")
        self.assertEqual(len(submit), 1)
        self.assertEqual(submit[0][2]["event"], "COMMENT")
        self.assertEqual([c["path"] + ":" + str(c["line"]) for c in review["comments"]], ["src/app.py:2"])
        self.assertEqual(review["comments"][0]["side"], "RIGHT")
        self.assertEqual(ppr.parse_finding_marker(review["comments"][0]["body"]), "S1")
        by_id = {f["id"]: f for f in res["findings"]}
        self.assertTrue(by_id["S1"]["inline"] and by_id["S1"]["url"].startswith("https://gh/pr/1#discussion_r"))
        self.assertFalse(by_id["S2"]["inline"])
        self.assertIsNone(by_id["S2"]["url"])
        self.assertEqual(gh.issue_comments, [])                       # no separate short comment
        comment = gh.reviews[0]["body"]
        self.assertTrue(comment.startswith("### Confidence Score: 3/5\n\nOne real bug."))
        self.assertIn("#### Open findings (2: 1 P1 · 1 P2)", comment)
        self.assertIn(by_id["S1"]["url"], comment)
        self.assertIn("outside the diff", comment)
        self.assertNotIn("new inline", comment)
        self.assertNotIn("Tokens", comment)
        self.assertEqual(gh.reviews[0]["state"], "COMMENTED")
        self.assertEqual(ppr.parse_round_marker(comment), (1, SHA))
        self.assertEqual(ppr.parse_review_marker(comment), (1, SHA))
        self.assertEqual(res["comment_url"], res["review_url"])

    def test_idempotent_same_round_and_sha(self):
        gh = FakeGitHub()
        data = {"findings": [F()]}
        first = self.run_round(gh, data)
        n_calls = len([c for c in gh.calls if c[0] != "GET" and c[1] != "/graphql"])
        again = self.run_round(gh, data)
        self.assertEqual(again["status"], "exists")
        self.assertEqual(again["comment_url"], first["comment_url"])
        self.assertEqual(again["findings"][0]["url"], first["findings"][0]["url"])
        self.assertEqual(len([c for c in gh.calls if c[0] != "GET" and c[1] != "/graphql"]), n_calls)
        self.assertEqual(len(gh.issue_comments), 0)
        self.assertEqual(len(gh.reviews), 1)

    def test_new_card_every_round_and_threads_linked_not_reposted(self):
        gh = FakeGitHub()
        r1 = self.run_round(gh, {"findings": [F("S1", "P1"), F("S2", "P2", line=3, title="Small")]})
        gh.head = SHA2
        r2 = self.run_round(gh, {"findings": [F("S1", "P1"), F("S3", "P2", line=22, title="New nit")],
                                 "resolved": ["S2"]}, k=2, head=SHA2)
        self.assertEqual(len(gh.reviews), 2)                          # never edits the old one
        self.assertFalse([c for c in gh.calls if c[0] == "PATCH"])
        second = gh.posts("/pulls/1/reviews")[1][2]
        self.assertEqual([ppr.parse_finding_marker(c["body"]) for c in second["comments"]], ["S3"])
        self.assertEqual(r2["findings"][0]["url"], r1["findings"][0]["url"])
        body = gh.reviews[-1]["body"]
        self.assertIn("Resolved since last round", body)
        self.assertIn("S2 · Small", body)
        self.assertIn(r1["findings"][0]["url"], body)                  # carried-over thread is linked
        # A round with no new inline finding posts the card as a plain comment.
        gh.head = SHA
        self.run_round(gh, {"findings": [F("S1", "P1")], "resolved": ["S3"]}, k=3)
        self.assertEqual(len(gh.reviews), 2)
        self.assertTrue(gh.issue_comments[-1]["body"].startswith("### Confidence Score: 3/5"))

    def test_idempotent_review_after_interrupted_run(self):
        gh = FakeGitHub()
        data = {"findings": [F()]}
        real = gh._send

        def fail_comment(method, path, body):
            if method == "POST" and path.endswith("/events"):
                raise ppr.ApiError(502, "Bad Gateway")
            return real(method, path, body)

        with mock.patch.object(gh, "_send", side_effect=fail_comment):
            with self.assertRaises(ppr.ApiError):
                self.run_round(gh, data)
        self.assertEqual(gh.reviews[0]["state"], "PENDING")
        res = self.run_round(gh, data)                                 # submits the pending review
        self.assertEqual(res["status"], "posted")
        self.assertEqual(len(gh.reviews), 1)
        self.assertEqual(gh.reviews[0]["state"], "COMMENTED")
        self.assertIn("Confidence Score: 3/5", gh.reviews[0]["body"])
        self.assertEqual(len(gh.threads), 1)
        self.assertEqual(len(gh.issue_comments), 0)

    def test_a_refused_submit_posts_the_round_as_a_card(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": []})                            # an approval, which round 2 dismisses
        gh.refuse_submit = True
        data = {"findings": [F(body="Why it breaks.")]}
        res = self.run_round(gh, data, k=2)
        self.assertEqual((res["status"], res["event"], res["review_url"]), ("posted", "NONE", None))
        self.assertEqual(res["findings"], [{"id": "S1", "severity": "P1", "url": None, "inline": False,
                                            "new_thread": False}])
        self.assertTrue(any("review refused" in w for w in res["warnings"]))
        self.assertEqual([r["state"] for r in gh.reviews], ["DISMISSED"])       # no pending review is left
        self.assertEqual((len(gh.threads), len(gh.dismissals)), (0, 1))
        body = gh.issue_comments[-1]["body"]
        self.assertIn("· S1 · inline comment refused", body)
        self.assertIn("Why it breaks.", body)
        self.assertEqual((ppr.parse_round_marker(body), ppr.parse_open(body)), ((2, SHA), {"S1": "P1"}))
        self.assertEqual(self.run_round(gh, data, k=2)["status"], "exists")
        self.assertEqual(len(gh.issue_comments), 1)

    def interrupted(self, gh, data, **kw):
        """A run that stops after it created the pending review."""
        real = gh._send

        def fail_submit(method, path, body):
            if method == "POST" and path.endswith("/events"):
                raise ppr.ApiError(502, "Bad Gateway")
            return real(method, path, body)

        with mock.patch.object(gh, "_send", side_effect=fail_submit):
            with self.assertRaises(ppr.ApiError):
                self.run_round(gh, data, **kw)
        self.assertEqual(gh.reviews[-1]["state"], "PENDING")

    def test_a_pending_review_that_is_refused_again_is_removed(self):
        gh = FakeGitHub()
        data = {"findings": [F(), F("S2", "P2", line=22)]}
        self.interrupted(gh, data)
        gh.hidden = {gh.reviews[0]["comments"][0]["id"]}                # GitHub's list of the comments is not complete,
        del gh.reviews[0]["comments"][1]["html_url"]                    # and does not always give the link
        gh.refuse_submit = True
        res = self.run_round(gh, data)                                  # finds the pending review; GitHub refuses it
        self.assertEqual((res["status"], len(gh.reviews), len(gh.threads), len(gh.issue_comments)),
                         ("posted", 0, 0, 1))
        self.assertEqual([(f["url"], f["inline"]) for f in res["findings"]], [(None, False)] * 2)
        self.assertEqual(gh.issue_comments[0]["body"].count("inline comment refused"), 2)
        self.assertEqual(self.run_round(gh, data)["status"], "exists")
        self.assertEqual(len(gh.issue_comments), 1)

    def test_a_refused_submit_keeps_the_threads_of_earlier_rounds(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F()]})
        gh.refuse_submit = True
        res = self.run_round(gh, {"findings": [F(), F("N1", "P2", line=22)]}, k=2)
        self.assertEqual({f["id"]: (f["inline"], bool(f["url"])) for f in res["findings"]},
                         {"S1": (True, True), "N1": (False, False)})
        self.assertEqual((len(gh.threads), len(gh.reviews)), (1, 1))
        body = gh.issue_comments[-1]["body"]
        self.assertIn(f"]({gh.threads[0]['comments'][0]['url']}) — `src/app.py:2` · S1", body)
        self.assertIn("· N1 · inline comment refused", body)

    def test_a_pending_review_that_cannot_be_deleted_is_a_warning(self):
        gh = FakeGitHub()
        gh.refuse_submit = gh.refuse_delete = True
        res = self.run_round(gh, {"findings": [F()]})
        self.assertEqual((res["status"], len(gh.issue_comments)), ("posted", 1))
        self.assertTrue(any("the pending review is still on the PR: GitHub did not delete it" in w
                            for w in res["warnings"]))

    def test_a_pending_review_that_stayed_is_deleted_before_the_next_round(self):
        gh = FakeGitHub()
        gh.refuse_submit = gh.refuse_delete = True
        self.run_round(gh, {"findings": [F()]})
        self.assertEqual([r["state"] for r in gh.reviews], ["PENDING"])
        clean = {"findings": [], "resolved": ["S1"]}
        # While it cannot be deleted, GitHub accepts no approval: the error names the pending review.
        with self.assertRaisesRegex(ppr.CliError, "has a pending review on the PR .*GitHub did not delete it"):
            self.run_round(gh, clean, k=2)
        gh.refuse_submit = gh.refuse_delete = False
        res = self.run_round(gh, clean, k=2)
        self.assertEqual((res["event"], [r["state"] for r in gh.reviews]), ("APPROVE", ["APPROVED"]))
        self.assertNotIn("discussion_r", gh.reviews[0]["body"])         # no link to the deleted comment
        # The same for the pending review of this round, when the round is now clean.
        gh = FakeGitHub()
        self.interrupted(gh, {"findings": [F()]})
        res = self.run_round(gh, {"findings": []})
        self.assertEqual((res["event"], [r["state"] for r in gh.reviews], gh.threads), ("APPROVE", ["APPROVED"], []))

    def test_a_pending_review_that_the_developer_wrote_in_is_kept(self):
        # With the developer's own account, the pending review is also where the developer drafts comments.
        own = dict(auth_mode="gh", login="octo")
        data = {"findings": [F(body="Why it breaks.")]}
        for change in ("added a comment", "changed a comment", "nothing"):
            gh = FakeGitHub()
            self.interrupted(gh, data, **own)
            draft = gh.reviews[0]
            if change == "added a comment":
                draft["comments"].append({"id": 7, "body": "My own note.", "html_url": "https://gh/pr/1#discussion_r7"})
            elif change == "changed a comment":
                draft["comments"][0]["body"] = draft["comments"][0]["body"].replace("Why it breaks.", "My words.")
            gh.refuse_submit = change != "nothing"
            res = self.run_round(gh, data, **own)
            if change == "nothing":                                     # all of it is crossfire's: published
                self.assertEqual((res["event"], draft["state"]), ("COMMENT", "COMMENTED"))
                continue
            self.assertEqual((res["status"], res["event"], draft["state"]), ("posted", "NONE", "PENDING"), change)
            self.assertEqual(len(draft["comments"]), 2 if change == "added a comment" else 1)
            self.assertFalse([c for c in gh.calls if c[0] == "DELETE" or c[1].endswith("/events")], change)
            self.assertTrue(any("crossfire did not write" in w for w in res["warnings"]), change)
            body = gh.issue_comments[-1]["body"]
            self.assertIn("· S1 · inline comment refused", body)
            self.assertIn("Why it breaks.", body)
            self.assertEqual(res["findings"][0]["url"], None)
            again = self.run_round(gh, data, **own)
            self.assertEqual((again["status"], again["findings"][0]["url"]), ("exists", None))
            # The next round has the finding open. Its comment is still pending, so nobody else can read
            # it: the card has no link to it and keeps the details.
            res = self.run_round(gh, data, k=2, **own)
            body = gh.issue_comments[-1]["body"]
            self.assertEqual((res["findings"][0]["url"], res["findings"][0]["inline"]), (None, False), change)
            self.assertIn("Why it breaks.", body)
            self.assertNotIn("discussion_r", body)
            self.assertTrue(any("pending review on the PR" in w for w in res["warnings"]), change)
            # A later round cannot delete it either, and says what blocks the review.
            with self.assertRaisesRegex(ppr.CliError, "pending review on the PR .*crossfire did not write"):
                self.run_round(gh, {"findings": [], "resolved": ["S1"]}, k=3, **own)
            self.assertEqual(draft["state"], "PENDING")

    def test_a_comment_that_the_developer_adds_during_the_run_is_kept(self):
        own = dict(auth_mode="gh", login="octo")
        data = {"findings": [F(body="Why it breaks.")]}
        note = {"id": 7, "body": "My own note.", "html_url": "https://gh/pr/1#discussion_r7"}
        for when in ("after the pending review is made", "after GitHub refused to publish it"):
            gh = FakeGitHub()
            gh.refuse_submit = when.startswith("after GitHub")
            real = gh._send

            def add_note(method, path, body):
                if method == "POST" and path.endswith("/events") and gh.refuse_submit:
                    gh.reviews[0]["comments"].append(note)
                res = real(method, path, body)
                if method == "POST" and path.endswith("/pulls/1/reviews") and not gh.refuse_submit:
                    res["comments"].append(note)
                return res

            with mock.patch.object(gh, "_send", side_effect=add_note):
                res = self.run_round(gh, data, **own)
            self.assertEqual((res["status"], res["event"]), ("posted", "NONE"), when)
            self.assertEqual((gh.reviews[0]["state"], len(gh.reviews[0]["comments"])), ("PENDING", 2), when)
            self.assertFalse([c for c in gh.calls if c[0] == "DELETE"], when)
            self.assertEqual(len(gh.posts("/events")), 1 if gh.refuse_submit else 0, when)
            self.assertTrue(any("crossfire did not write" in w for w in res["warnings"]), when)
            self.assertIn("Why it breaks.", gh.issue_comments[-1]["body"])

    def test_a_pending_review_is_read_again_before_it_is_published(self):
        own = dict(auth_mode="gh", login="octo")
        data = {"findings": [F(body="Why it breaks.")]}
        note = {"id": 7, "body": "My own note.", "html_url": "https://gh/pr/1#discussion_r7"}
        for what in ("the developer wrote a summary", "GitHub's list leaves out the developer's comment"):
            gh = FakeGitHub()
            real = gh._send

            def write(method, path, body):
                res = real(method, path, body)
                if method == "POST" and path.endswith("/pulls/1/reviews"):
                    res = dict(res)                                     # what the command got
                    if what.startswith("the developer"):
                        gh.reviews[0]["body"] += "\nMy summary."
                    else:
                        gh.reviews[0]["comments"].append(note)
                        gh.hidden = {7}
                return res

            with mock.patch.object(gh, "_send", side_effect=write):
                res = self.run_round(gh, data, **own)
            self.assertEqual((res["status"], res["event"]), ("posted", "NONE"), what)
            self.assertEqual(gh.reviews[0]["state"], "PENDING", what)
            self.assertFalse([c for c in gh.calls if c[0] == "DELETE"], what)
            self.assertFalse(gh.posts("/events"), what)
            # Text of the developer is named as such. A list that is not complete is not: nothing shows
            # who wrote the comment that it leaves out.
            kept = next(w for w in res["warnings"] if "stays as it is" in w)
            if what.startswith("the developer"):
                self.assertIn(ppr.NOT_OWN, kept)
            else:
                self.assertIn("it has 2 comments and GitHub's list of them has 1", kept)
                self.assertNotIn(ppr.NOT_OWN, kept)
            self.assertIn("Why it breaks.", gh.issue_comments[-1]["body"])

    def test_a_pending_review_that_cannot_be_read_again_is_kept_and_says_why(self):
        own = dict(auth_mode="gh", login="octo")
        data = {"findings": [F(body="Why it breaks.")]}
        for what, said in (("GitHub refuses the read", "GitHub did not show it again"),
                           ("GitHub gives no review", "GitHub did not show it again"),
                           ("the review is no longer pending", "it is no longer pending")):
            gh = FakeGitHub()
            real = gh._graphql

            def read(q, v):
                if "PullRequestReview" not in q:
                    return real(q, v)
                if what == "GitHub refuses the read":
                    return {"errors": [{"message": "Something went wrong"}]}
                node = real(q, v)["data"]["node"]
                return {"data": {"node": None if what == "GitHub gives no review" else {**node, "state": "COMMENTED"}}}

            with mock.patch.object(gh, "_graphql", side_effect=read):
                res = self.run_round(gh, data, **own)
                self.assertEqual((res["status"], res["event"], gh.reviews[0]["state"]), ("posted", "NONE", "PENDING"),
                                 what)
                self.assertFalse([c for c in gh.calls if c[0] == "DELETE" or c[1].endswith("/events")], what)
                # Nothing shows that the developer wrote in it, so the message does not say so.
                kept = next(w for w in res["warnings"] if "stays as it is" in w)
                self.assertIn(said, kept, what)
                self.assertNotIn(ppr.NOT_OWN, kept, what)
                self.assertIn("Why it breaks.", gh.issue_comments[-1]["body"])
                # The next round cannot delete it either, and gives the same reason.
                res = self.run_round(gh, data, k=2, **own)
                self.assertTrue(any("still on the PR" in w and said in w for w in res["warnings"]), what)
            # When GitHub shows the review again, the next run deletes it: all of it is crossfire's.
            self.run_round(gh, data, k=3, **own)
            self.assertEqual([r["state"] for r in gh.reviews], ["COMMENTED"], what)

    def test_a_comment_that_the_list_leaves_out_is_not_called_outside_the_diff(self):
        gh = FakeGitHub()
        data = {"findings": [F(body="Why it breaks."), F("S2", "P2", line=22)]}
        self.interrupted(gh, data)
        gh.hidden = {gh.reviews[0]["comments"][0]["id"]}                # GitHub's list of the comments is not complete
        res = self.run_round(gh, data)
        self.assertEqual((res["event"], gh.reviews[0]["state"]), ("COMMENT", "COMMENTED"))
        # The card is written before the review is public: it has the details and says what is known.
        body = gh.reviews[0]["body"]
        self.assertIn("· S1 · inline comment not found", body)
        self.assertIn("Why it breaks.", body)
        self.assertNotIn("outside the diff", body)
        # The thread is read after that, for the result.
        self.assertEqual([(f["url"], f["inline"], f["new_thread"]) for f in res["findings"]],
                         [(t["comments"][0]["url"], True, True) for t in gh.threads])
        # A finding that the pending review of the earlier run does not have gets no thread.
        gh = FakeGitHub()
        self.interrupted(gh, {"findings": [F()]})
        res = self.run_round(gh, {"findings": [F(), F("S2", "P2", line=22, body="Other words.")]})
        self.assertEqual([(f["inline"], f["new_thread"]) for f in res["findings"]], [(True, True), (False, False)])
        self.assertEqual(res["findings"][1]["url"], None)
        self.assertIn("· S2 · inline comment not found", gh.reviews[0]["body"])
        self.assertIn("Other words.", gh.reviews[0]["body"])

    def test_a_list_that_leaves_out_crossfires_own_comment_does_not_blame_the_developer(self):
        own = dict(auth_mode="gh", login="octo")
        gh = FakeGitHub()
        data = {"findings": [F(body="Why it breaks."), F("S2", "P2", line=22)]}
        self.interrupted(gh, data, **own)
        gh.hidden = {gh.reviews[0]["comments"][0]["id"]}                # every comment is crossfire's own
        res = self.run_round(gh, data, **own)
        self.assertEqual((res["status"], res["event"], gh.reviews[0]["state"]), ("posted", "NONE", "PENDING"))
        self.assertFalse([c for c in gh.calls if c[0] == "DELETE"])
        kept = next(w for w in res["warnings"] if "stays as it is" in w)
        self.assertIn("it has 2 comments and GitHub's list of them has 1", kept)
        self.assertNotIn(ppr.NOT_OWN, kept)
        # The next round cannot delete it either, and gives the same reason.
        res = self.run_round(gh, data, k=2, **own)
        self.assertTrue(any("still on the PR" in w and "GitHub's list of them has 1" in w for w in res["warnings"]))
        gh.hidden = set()
        self.run_round(gh, data, k=3, **own)                            # the whole list: all of it is crossfire's
        self.assertEqual([r["state"] for r in gh.reviews], ["COMMENTED"])

    def test_threads_that_cannot_be_read_after_the_publish_give_a_warning(self):
        gh = FakeGitHub()
        data = {"findings": [F(body="Why it breaks."), F("S2", "P2", line=22)]}
        self.interrupted(gh, data)
        gh.hidden = {gh.reviews[0]["comments"][0]["id"]}
        real, state = gh._graphql, {"published": False}

        def read(q, v):
            if "reviewThreads" in q and gh.reviews[0]["state"] != "PENDING":
                return {"errors": [{"message": "Something went wrong"}]}
            return real(q, v)

        with mock.patch.object(gh, "_graphql", side_effect=read):
            res = self.run_round(gh, data)
        self.assertEqual((res["event"], gh.reviews[0]["state"]), ("COMMENT", "COMMENTED"))
        # The comment is public, but the result cannot show its thread: it says so and says what to do.
        self.assertEqual([(f["url"] is None, f["inline"]) for f in res["findings"]], [(True, False), (False, True)])
        said = [w for w in res["warnings"] if "could not be read after it was published" in w]
        self.assertEqual(len(said), 1)
        self.assertIn("no link for S1", said[0])
        self.assertIn("crossfire status", said[0])
        # With no finding in doubt there is no such request and no warning.
        gh = FakeGitHub()
        res = self.run_round(gh, data)
        self.assertFalse([w for w in res["warnings"] if "could not be read" in w])

    def test_a_comment_without_a_link_gets_one_from_its_id(self):
        gh = FakeGitHub()
        data = {"findings": [F()]}
        self.interrupted(gh, data)
        comment = gh.reviews[0]["comments"][0]
        del comment["html_url"]
        res = self.run_round(gh, data)
        found = res["findings"][0]
        self.assertEqual((res["event"], found["inline"]), ("COMMENT", True))
        self.assertEqual(found["url"], f"https://gh/pr/1#discussion_r{comment['id']}")
        self.assertNotIn("outside the diff", gh.reviews[0]["body"])

    def test_a_card_that_is_too_long_keeps_what_fits_of_the_details(self):
        gh = FakeGitHub()
        gh.refuse_inline = True
        gh.comment_limit = 65536
        long = "\n".join(["```"] + [f"line {i} of a long text" for i in range(4000)] + ["```"])
        res = self.run_round(gh, {"findings": [F(body="A short one."), F("S2", "P2", line=22, body=long)]})
        self.assertTrue(any("too long for one comment" in w for w in res["warnings"]))
        body = gh.issue_comments[-1]["body"]
        self.assertTrue(60_000 < len(body) <= ppr.COMMENT_LIMIT, len(body))
        self.assertIn("A short one.", body)                             # the short text stays whole
        self.assertIn("line 2000 of a long text", body)
        self.assertNotIn("line 3999 of a long text", body)
        self.assertIn("  ```\n\n  … (cut here: the card was too long)\n\n  </details>", body)
        self.assertEqual(ppr.parse_open(body), {"S1": "P1", "S2": "P2"})

    def test_a_card_that_github_calls_too_long_is_posted_without_details(self):
        gh = FakeGitHub()
        gh.refuse_inline = True
        gh.comment_limit = 1200
        res = self.run_round(gh, {"findings": [F(body="long " * 400)]})
        self.assertEqual(res["status"], "posted")
        self.assertTrue(any("card refused" in w for w in res["warnings"]))
        body = gh.issue_comments[-1]["body"]
        self.assertIn("· S1 · inline comment refused · details left out (the card was too long)", body)
        self.assertNotIn("long long", body)
        self.assertEqual(ppr.parse_open(body), {"S1": "P1"})
        gh.comment_limit = 10                                           # no shorter card exists: the error stays
        with self.assertRaises(ppr.ApiError):
            self.run_round(gh, {"findings": [F(body="long " * 400)]}, k=2)
        # Another refusal is not a matter of length: the card is not posted in a shorter form.
        gh.comment_limit, gh.refuse_comment = None, "Validation Failed (was submitted too quickly)"
        tries = len(gh.posts("/issues/1/comments"))
        with self.assertRaisesRegex(ppr.ApiError, "too quickly"):
            self.run_round(gh, {"findings": [F(body="long " * 400)]}, k=2)
        self.assertEqual((len(gh.posts("/issues/1/comments")) - tries, len(gh.issue_comments)), (1, 1))

    def test_approve_only_at_5(self):
        for sevs, event in ((["P2"], "COMMENT"), ([], "APPROVE"), (["P1"], "COMMENT"),
                            (["P1", "P1"], "COMMENT"), (["P0"], "COMMENT")):
            gh = FakeGitHub()
            res = self.run_round(gh, {"findings": [F(f"S{i}", s) for i, s in enumerate(sevs)]})
            events = [c[2]["event"] for c in gh.posts("/pulls/1/reviews") + gh.posts("/events")
                      if "event" in c[2]]
            self.assertTrue(all(e == event for e in events), (sevs, events))
            if event == "APPROVE":
                self.assertEqual(events, ["APPROVE"])
                self.assertEqual(res["event"], "APPROVE")

    def test_clean_round_score_comment_is_the_approval(self):
        gh = FakeGitHub()
        res = self.run_round(gh, {"findings": [], "resolved": ["S1"], "note": "All P2 fixes confirmed."})
        self.assertEqual(res["score"], 5)
        self.assertEqual(res["event"], "APPROVE")
        reviews = gh.posts("/pulls/1/reviews")
        self.assertEqual(len(reviews), 1)
        review = reviews[0][2]
        self.assertEqual(review["event"], "APPROVE")
        self.assertEqual(review["comments"], [])
        self.assertTrue(review["body"].startswith("### Confidence Score: 5/5\n\nAll P2 fixes confirmed."))
        self.assertIn("No open findings.", review["body"])
        self.assertIn("Resolved since last round", review["body"])
        self.assertEqual(ppr.parse_round_marker(review["body"]), (1, SHA))
        self.assertEqual(ppr.parse_review_marker(review["body"]), (1, SHA))
        self.assertEqual(gh.issue_comments, [])                       # no separate comment
        self.assertEqual(res["comment_url"], res["review_url"])
        again = self.run_round(gh, {"findings": []})
        self.assertEqual(again["status"], "exists")
        self.assertEqual(len(gh.reviews), 1)

    def test_comment_round_without_new_threads_posts_no_empty_review(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(line=99)]})
        self.assertEqual(gh.posts("/pulls/1/reviews"), [])

    def test_dismisses_earlier_approval_when_score_drops(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": []})
        approved = gh.reviews[0]["id"]
        gh.reviews.append({"id": 7, "state": "APPROVED", "body": "LGTM", "user": {"login": "human"}})
        res = self.run_round(gh, {"findings": [F(sev="P0")]}, k=2, head=SHA2)
        self.assertEqual(res["dismissed_reviews"], [approved])        # the human's approval is untouched
        self.assertEqual(gh.dismissals[0][1], {"message": "Open findings in round 2", "event": "DISMISS"})

    def test_p2_round_also_dismisses_approval(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": []})
        res = self.run_round(gh, {"findings": [F(sev="P2")]}, k=2, head=SHA2)
        self.assertEqual(res["dismissed_reviews"], [gh.reviews[0]["id"]])

    def test_no_dismissal_when_still_clean(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": []})
        res = self.run_round(gh, {"findings": []}, k=2, head=SHA2)
        self.assertEqual(res["dismissed_reviews"], [])
        self.assertEqual(gh.dismissals, [])

    def test_gh_fallback_prefixes_and_approval_downgrade(self):
        gh = FakeGitHub()
        gh.refuse_approve = True
        res = self.run_round(gh, {"findings": []}, auth_mode="gh", login="octo")
        self.assertEqual(res["auth"], "gh")
        self.assertEqual(res["event"], "COMMENT")
        self.assertTrue(any("approval refused" in w for w in res["warnings"]))
        self.assertTrue(gh.reviews[0]["body"].startswith("> [!NOTE]\n> Posted from @octo's account"))
        self.assertIn("Confidence Score: 5/5", gh.reviews[0]["body"])
        gh2 = FakeGitHub()
        self.run_round(gh2, {"findings": [F(sev="P2")]}, auth_mode="gh", login="octo")
        self.assertTrue(gh2.reviews[0]["body"].startswith("> [!NOTE]\n> Posted from @octo's account"))
        inline = gh2.threads[0]["comments"][0]["body"]
        self.assertTrue(inline.startswith("<sub>Posted from @octo's account"))

    def test_reopens_resolved_thread_for_open_finding(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F()]})
        gh.threads[0]["resolved"] = True
        self.run_round(gh, {"findings": [F()]}, k=2, head=SHA2)
        self.assertFalse(gh.threads[0]["resolved"])
        self.assertEqual(len(gh.threads), 1)

    def test_bad_input_fails(self):
        with self.assertRaises(ppr.CliError):
            self.run_round(FakeGitHub(), {"findings": [F(sev="high")]})


class TestReplyAndStatus(Base):
    sid = "55df0e66-6556-4b70-a965-1878dc730541"

    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub()
        findings = [dict(F("S1"), found_by=["GPT-6.3 Astra"]), F("S2", "P2", line=3)]
        self.run_round(self.gh, {"findings": findings})
        self.enter_patch(mock.patch.object(ppr, "GhClient", return_value=self.gh))
        self.enter_patch(mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.tmp.name,
                                                      "CODEX_HOME": self.tmp.name,
                                                      "CLAUDE_CODE_SESSION_ID": "",
                                                      "CODEX_THREAD_ID": "", "CODEX_SESSION_ID": ""}))
        self.argv = ["reply", "--repo", "o/r", "--pr", "1", "--finding", "S1",
                     "--body-file", self.write("b.md", "Fixed in abc.\n")]

    def enter_patch(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def test_rejects_manual_attribution_before_posting(self):
        model, user = ["--model", "GPT-6.3 Astra"], ["--user", "other-project"]
        for flags in (model + user, model, user):
            with self.subTest(flags=flags):
                with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as err:
                    ppr.main(self.argv + flags + ["--resolve"])
                self.assertEqual(err.exception.code, 2)
        self.assertEqual(len(self.gh.threads[0]["comments"]), 1)
        self.assertFalse(self.gh.threads[0]["resolved"])

    def claude_session(self, project="other-project"):
        os.environ["CLAUDE_CODE_SESSION_ID"] = self.sid
        path = Path(self.tmp.name) / "projects" / project / f"{self.sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        event = {"type": "assistant", "sessionId": self.sid, "isSidechain": False,
                 "message": {"role": "assistant", "model": "claude-opus-4-8",
                             "content": [{"type": "tool_use", "name": "Bash"}]}}
        path.write_text(json.dumps(event) + "\n", encoding="utf-8")
        return path

    def test_reply_credits_implementer_and_authenticated_login_then_resolves(self):
        self.claude_session()
        os.environ["GIT_AUTHOR_NAME"] = "other-project"
        res = ppr.cmd_reply(ppr.build_parser().parse_args(self.argv + ["--resolve"]))
        self.assertIn("Found by GPT-6.3 Astra", self.gh.threads[0]["comments"][0]["body"])
        reply = self.gh.threads[0]["comments"][1]["body"]
        self.assertEqual(reply, "> [!NOTE]\n> 🤖 **Claude Opus 4.8 responding on behalf of octo**\n\nFixed in abc.")
        self.assertTrue(res["resolved"])
        self.assertTrue(self.gh.threads[0]["resolved"])
        # Resolve happens only after the reply succeeded.
        kinds = [c[1] for c in self.gh.calls[-2:]]
        self.assertTrue(kinds[0].endswith("/replies") and kinds[1] == "/graphql")

    def test_ambiguous_sessions_have_no_model(self):
        self.claude_session()
        os.environ["CODEX_THREAD_ID"] = self.sid
        self.assertIsNone(ppr.implementing_model())
        del os.environ["CODEX_THREAD_ID"]
        self.claude_session("other-copy")
        self.assertIsNone(ppr.implementing_model())

    def test_no_stale_claude_label(self):
        path = self.claude_session()
        old = path.read_text(encoding="utf-8")
        for latest in ('{"type":"user"}', '{"type":"assistant"', old.replace(self.sid, "wrong-id"),
                       old.replace("false", "true"), old.replace("claude-opus-4-8", "unknown")):
            with self.subTest(latest=latest):
                path.write_text(old + latest, encoding="utf-8")
                self.assertIsNone(ppr.implementing_model())

    def test_codex_uses_current_turn_only(self):
        os.environ["CODEX_THREAD_ID"] = self.sid
        path = Path(self.tmp.name) / "sessions/2026/11/23" / f"rollout-a-{self.sid}.jsonl"
        path.parent.mkdir(parents=True)
        events = [{"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}},
                  {"type": "token_usage_record", "payload": {"thread_id": self.sid, "model": "gpt-6.3-astra"}},
                  {"type": "event_msg", "payload": {"type": "task_started"}}]
        for event, expected in zip(events, ["GPT-6.2 Sol", "GPT-6.3 Astra", None]):
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event) + "\n")
            self.assertEqual(ppr.implementing_model(), expected)

    def test_reply_without_resolve(self):
        os.environ.update(ANTHROPIC_MODEL="claude-opus-4-8", USER="other-project")
        self.assertFalse(ppr.cmd_reply(ppr.build_parser().parse_args(self.argv))["resolved"])
        self.assertIn("Implementing agent responding on behalf of octo", self.gh.threads[0]["comments"][1]["body"])

    def test_missing_login_stops_reply(self):
        self.gh.login = ""
        with self.assertRaisesRegex(ppr.CliError, "gh user"):
            ppr.cmd_reply(ppr.build_parser().parse_args(self.argv + ["--resolve"]))
        self.assertEqual(len(self.gh.threads[0]["comments"]), 1)
        self.assertFalse(self.gh.threads[0]["resolved"])

    def test_reply_unknown_finding(self):
        args = ppr.build_parser().parse_args(self.argv)
        args.finding = "S9"
        with self.assertRaises(ppr.CliError):
            ppr.cmd_reply(args)

    def test_status(self):
        self.gh.threads[1]["resolved"] = True
        res = ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), self.gh)
        self.assertEqual(res["open"], ["S1"])
        self.assertEqual({f["id"]: f["resolved"] for f in res["findings"]}, {"S1": False, "S2": True})
        self.assertEqual(res["latest_round"], 1)
        self.assertEqual(res["latest_score"], 3)
        self.assertEqual(res["rounds"][0]["sha"], SHA)


class TestAuth(Base):
    def test_jwt_signed_by_openssl(self):
        key = Path(self.write("app.pem", "KEY"))
        with mock.patch.object(ppr.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, b"\x01sig", b"")) as run:
            jwt = ppr.make_jwt("123", key, "/usr/bin/openssl", now=1000)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd, ["/usr/bin/openssl", "dgst", "-sha256", "-sign", str(key)])
        header, payload, sig = jwt.split(".")
        pad = lambda s: s + "=" * (-len(s) % 4)
        import base64
        self.assertEqual(json.loads(base64.urlsafe_b64decode(pad(header))), {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(json.loads(base64.urlsafe_b64decode(pad(payload))), {"iat": 940, "exp": 1540, "iss": "123"})
        self.assertEqual(base64.urlsafe_b64decode(pad(sig)), b"\x01sig")
        self.assertEqual(run.call_args.kwargs["input"], f"{header}.{payload}".encode())

    def test_missing_config_falls_back_to_gh(self):
        with mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": self.tmp.name}, clear=False), \
                mock.patch.dict(os.environ, {"CROSSFIRE_APP_ID": ""}), \
                mock.patch.object(ppr, "user_client", return_value=(FakeGitHub(), "octo")):
            auth = ppr.resolve_auth("o", "r")
        self.assertEqual((auth.mode, auth.login, auth.reason), ("gh", "octo", "no App id configured"))
        self.assertIn("@octo's account", auth.prefix())

    def test_not_installed_falls_back(self):
        Path(self.tmp.name, "app.env").write_text("APP_ID=42\n")
        Path(self.tmp.name, "app.pem").write_text("KEY")

        def fake_send(self, method, path, body):
            if path == "/app":
                return {"slug": "crossfire-review"}
            raise ppr.ApiError(404, "Not Found")

        with mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": self.tmp.name, "CROSSFIRE_APP_ID": ""}), \
                mock.patch.object(ppr, "find_openssl", return_value="openssl"), \
                mock.patch.object(ppr, "make_jwt", return_value="jwt"), \
                mock.patch.object(ppr.RestClient, "_send", fake_send):
            client, _, reason = ppr.app_client("o", "r")
        self.assertIsNone(client)
        self.assertEqual(reason, "App not installed on o/r")

    def test_installed_uses_installation_token(self):
        Path(self.tmp.name, "app.env").write_text("APP_ID=42\n")
        Path(self.tmp.name, "app.pem").write_text("KEY")
        seen = []

        def fake_send(self, method, path, body):
            seen.append((method, path, self._auth))
            return {"/app": {"slug": "crossfire-review"}, "/repos/o/r/installation": {"id": 9},
                    "/app/installations/9/access_tokens": {"token": "ghs_x"}}[path]

        with mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": self.tmp.name, "CROSSFIRE_APP_ID": ""}), \
                mock.patch.object(ppr, "find_openssl", return_value="openssl"), \
                mock.patch.object(ppr, "make_jwt", return_value="jwt"), \
                mock.patch.object(ppr.RestClient, "_send", fake_send):
            client, login, reason = ppr.app_client("o", "r")
        self.assertEqual((login, reason), ("crossfire-review[bot]", ""))
        self.assertEqual(client._auth, "token ghs_x")
        self.assertEqual(seen[-1], ("POST", "/app/installations/9/access_tokens", "Bearer jwt"))

    def test_gh_client_errors_and_body(self):
        gh = ppr.GhClient("gh")
        ok = subprocess.CompletedProcess([], 0, b'{"id": 1}', b"")
        with mock.patch.object(ppr.subprocess, "run", return_value=ok) as run:
            self.assertEqual(gh.request("POST", "/repos/o/r/issues/1/comments", {"body": "hi"}), {"id": 1})
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:5], ["gh", "api", "--method", "POST", "repos/o/r/issues/1/comments"])
        self.assertIn("--input", cmd)
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"body": "hi"})
        bad = subprocess.CompletedProcess([], 1, b'{"message":"Not Found"}', b"gh: Not Found (HTTP 404)\n")
        with mock.patch.object(ppr.subprocess, "run", return_value=bad):
            with self.assertRaises(ppr.ApiError) as cm:
                gh.request("GET", "/repos/o/r/installation")
        self.assertEqual((cm.exception.status, cm.exception.api_message), (404, "Not Found"))

    def test_find_openssl_in_git_for_windows(self):
        git_root = Path(self.tmp.name, "Git")
        (git_root / "cmd").mkdir(parents=True)
        (git_root / "usr" / "bin").mkdir(parents=True)
        (git_root / "cmd" / "git.exe").write_text("")
        ossl = git_root / "usr" / "bin" / "openssl.exe"
        ossl.write_text("")

        def which(name):
            return str(git_root / "cmd" / "git.exe") if name == "git" else None

        with mock.patch.object(ppr.shutil, "which", side_effect=which), \
                mock.patch.dict(os.environ, {"CROSSFIRE_OPENSSL": ""}):
            self.assertEqual(Path(ppr.find_openssl()).resolve(), ossl.resolve())


class TestTokens(Base):
    def setUp(self):
        super().setUp()
        self.codex = Path(self.tmp.name) / "codex"
        self.claude = Path(self.tmp.name) / "claude"
        env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.codex), "CLAUDE_CONFIG_DIR": str(self.claude)})
        env.start()
        self.addCleanup(env.stop)

    def jl(self, path, objs):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(o) for o in objs) + "\n", encoding="utf-8")

    def make_sessions(self, run="myapp-pr52-r2-7f3a"):
        brief = f"[T3 Code: the agent in T3 thread \"x\" sent this message]\n\n{ppr.run_marker(run)}\nReview only."
        user = lambda t: {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                               "content": [{"type": "input_text", "text": t}]}}
        tc = lambda i, c, o, w=0: {"type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o,
                                  "cache_write_input_tokens": w}}}}
        self.jl(self.codex / "sessions/2026/11/23/rollout-a.jsonl",
                [{"type": "session_meta", "payload": {}}, user("# AGENTS.md instructions"), user(brief),
                 {"type": "turn_context", "payload": {"model": "gpt-6.2-astra"}},
                 tc(100_000, 60_000, 1_000), tc(300_000, 250_000, 1_300, 5)])
        asst = lambda mid, u: {"type": "assistant", "message": {"id": mid, "role": "assistant",
                                                                "model": "claude-fable-5-2", "usage": u}}
        u1 = {"input_tokens": 10, "cache_read_input_tokens": 2_000_000, "cache_creation_input_tokens": 40_000,
              "output_tokens": 500}
        u2 = {"input_tokens": 5, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0,
              "output_tokens": 29_000}
        self.jl(self.claude / "projects/-home-x/abc.jsonl",
                [{"type": "custom-title", "customTitle": "Crossfire r2"},
                 {"type": "queue-operation", "operation": "enqueue", "content": brief},
                 asst("m1", u1), asst("m1", u1), asst("m2", u2)])
        # The implementer's own session quotes the marker late (in a tool call): it must not count.
        later = [{"type": "user", "message": {"role": "user", "content": f"ask {i}"}} for i in range(4)]
        self.jl(self.claude / "projects/-home-x/implementer.jsonl",
                later + [{"type": "user", "message": {"role": "user", "content": brief}},
                         asst("m9", {"input_tokens": 9_999_999, "output_tokens": 9_999_999})])

    def test_find_and_sum(self):
        self.make_sessions()
        sessions = ppr.find_run_sessions(["myapp-pr52-r2-7f3a"])
        self.assertEqual(sorted(s["model"] for s in sessions), ["claude-fable-5-2", "gpt-6.2-astra"])
        self.assertEqual(ppr.sum_usage(sessions), {"input": 50_015, "cache_read": 3_250_000,
                                                   "cache_write": 40_005, "output": 30_800})
        self.assertEqual(ppr.find_run_sessions(["other-run-id"]), [])

    def test_round_has_no_tokens_line(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(sev="P2", line=99)]})
        self.assertNotIn("Tokens", gh.issue_comments[-1]["body"])
        self.assertFalse(hasattr(ppr, "tokens_line"))


class TestConfig(Base):
    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "src").mkdir()

    def config(self, d=None):
        return ppr.cmd_config(argparse.Namespace(repo_dir=str(d or self.repo / "src")))

    def test_defaults_only(self):
        res = self.config()
        self.assertEqual(res["config"]["reviewers"], [])
        self.assertEqual(res["config"]["limits"]["checkpoint_every"], 4)
        self.assertEqual(res["sources"], [str(ppr.DEFAULT_CONFIG)])

    def test_user_then_repo_override(self):
        sol = {"name": "Sol", "when": "always", "command": ["codex", "exec", "-"]}
        fable = {"name": "Fable", "when": "sensitive", "t3": {"model": "f"}}
        (self.user / "config.json").write_text(json.dumps(
            {"reviewers": [sol, fable], "limits": {"checkpoint_every": 6}, "record_dir": "/x"}), encoding="utf-8")
        (self.repo / ".crossfire.json").write_text(json.dumps({"reviewers": [sol]}), encoding="utf-8")
        res = self.config()
        cfg = res["config"]
        self.assertEqual([r["name"] for r in cfg["reviewers"]], ["Sol"])      # the repo list replaces
        self.assertEqual(cfg["limits"]["checkpoint_every"], 6)                # limits merge key by key
        self.assertEqual(cfg["limits"]["same_weakness"], 2)
        self.assertEqual(cfg["record_dir"], "/x")
        self.assertEqual(len(res["sources"]), 3)
        self.assertNotIn("$comment", cfg)

    def test_repo_file_stops_at_git_root(self):
        (Path(self.tmp.name) / ".crossfire.json").write_text('{"reviewers": "bad"}', encoding="utf-8")
        self.assertEqual(len(self.config()["sources"]), 1)                    # outside the repo: ignored

    def test_invalid_configs(self):
        bad = [({"reviewers": [{"name": "A"}]}, "needs at least one runner"),
               ({"reviewers": [{"name": "A", "when": "sometimes", "t3": {}}]}, "must be one of"),
               ({"reviewers": [{"name": "A", "command": "codex exec"}]}, "list of strings"),
               ({"reviewers": [{"name": "A", "t3": {}}, {"name": "A", "t3": {}}]}, "duplicate"),
               ({"limits": {"checkpoint_every": 0}}, "whole number")]
        for data, msg in bad:
            (self.user / "config.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ppr.CliError, msg):
                self.config()
        (self.user / "config.json").write_text("{nope", encoding="utf-8")
        with self.assertRaisesRegex(ppr.CliError, "invalid JSON"):
            self.config()

    def test_example_config_is_valid(self):
        data = json.loads((ppr.ROOT / "examples" / "config.json").read_text(encoding="utf-8"))
        ppr.validate_config(ppr.merge_config({"reviewers": []}, data))

    def test_badges_use_the_asset_base(self):
        self.assertTrue(ppr.ASSET_BASE.endswith("/assets/"))
        self.assertIn(ppr.ASSET_BASE + "badges/p0.svg", ppr.badge("P0"))


class TestRecord(Base):
    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        self.records = Path(self.tmp.name) / "records"
        (self.user / "config.json").write_text(json.dumps({"record_dir": str(self.records)}), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    def load(self, name="r-pr1.json"):
        return json.loads((self.records / name).read_text(encoding="utf-8"))

    def test_no_record_dir_writes_nothing(self):
        (self.user / "config.json").write_text("{}", encoding="utf-8")
        res = self.run_round(FakeGitHub(), {"findings": [F()]})
        self.assertNotIn("record", res)
        self.assertFalse(self.records.exists())

    def test_round_writes_and_merges_the_record(self):
        gh = FakeGitHub()
        f1 = F("S1", "P1")
        f1["found_by"] = [{"model": "Model A", "severity": "P0"}, "Model B"]
        f2 = F("S2", "P2", line=3)
        f2["found_by"] = ["Model B"]
        res = self.run_round(gh, {"findings": [f1, f2], "declined": [
            {"id": "S3", "title": "Invented input", "severity": "P1", "reason": "not reachable",
             "found_by": [{"model": "Model A", "severity": "P1"}]}]})
        self.assertEqual(res["record"], str(self.records / "r-pr1.json"))
        rec = self.load()
        self.assertEqual((rec["repo"], rec["pr"], rec["final_score"]), ("o/r", 1, 3))
        self.assertEqual([(r["round"], r["model"], r["options"]) for r in rec["reviews"]],
                         [(1, "Model A", {}), (1, "Model B", {})])
        by = {f["id"]: f for f in rec["findings"]}
        self.assertEqual(by["S1"]["finders"], [{"model": "Model A", "severity": "P0"},
                                               {"model": "Model B", "severity": None}])
        self.assertEqual((by["S1"]["final"], by["S1"]["outcome"], by["S1"]["unique"]), ("P1", "open", False))
        self.assertTrue(by["S2"]["unique"])
        self.assertEqual((by["S3"]["outcome"], by["S3"]["reason"]), ("declined", "not reachable"))

        # Round 2: S1 fixed, S2 still open; running the same round twice keeps one entry.
        data = {"findings": [f2], "resolved": [{"id": "S1", "outcome": "fixed"}], "kind": "fix"}
        self.run_round(gh, data, k=2, head=SHA2)
        self.run_round(gh, data, k=2, head=SHA2)
        rec = self.load()
        self.assertEqual([(r["round"], r["score"]) for r in rec["rounds"]], [(1, 3), (2, 4)])
        self.assertEqual(len(rec["reviews"]), 4)
        by = {f["id"]: f for f in rec["findings"]}
        self.assertEqual((by["S1"]["outcome"], by["S1"]["resolved_round"]), ("fixed", 2))
        self.assertEqual(by["S1"]["finders"][0]["severity"], "P0")
        self.assertEqual(rec["final_head"], SHA2)

    def test_keeps_older_hand_written_entries(self):
        self.records.mkdir()
        (self.records / "r-pr1.json").write_text(json.dumps({
            "repo": "o/r", "pr": 1, "reviews": [{"round": 1, "kind": "fix", "model": "old"}],
            "findings": [{"id": "S0", "claim": "x", "finders": [], "final": "P2", "outcome": "fixed"}]}),
            encoding="utf-8")
        self.run_round(FakeGitHub(), {"findings": [], "resolved": ["S0"]}, k=2)
        rec = self.load()
        self.assertEqual(rec["reviews"][0]["model"], "old")
        self.assertEqual({f["id"]: f["outcome"] for f in rec["findings"]}, {"S0": "fixed"})
        self.assertEqual(rec["final_score"], 5)

    def test_parse_reviewers_and_tokens_match(self):
        self.assertEqual(ppr.parse_reviewers("GPT-6.2 Sol (high), Claude Fable 5.2, unknown"),
                         [("GPT-6.2 Sol", "high"), ("Claude Fable 5.2", None)])
        inp = ppr.load_round_input({"findings": []})
        rec = ppr.merge_record({}, repo="o/r", pr=1, branch=None, k=1, sha=SHA, score=5,
                               reviewers="GPT-6.2 Sol (high), Claude Fable 5.2 (max)", inp=inp,
                               sessions=[{"model": "gpt-6.2-sol", "input": 5, "output": 1},
                                         {"model": "claude-fable-5-2", "input": 2, "cache_read": 9},
                                         {"model": "other-model", "input": 1}],
                               runs=["x-r1-abcd"], when="t")
        tokens = {r["model"]: r.get("tokens") for r in rec["reviews"]}
        self.assertEqual(tokens["GPT-6.2 Sol"]["input"], 5)
        self.assertEqual(tokens["Claude Fable 5.2"]["cache_read"], 9)
        self.assertEqual(rec["reviews"][1]["options"], {"effort": "max"})
        self.assertEqual(rec["rounds"][0]["unmatched_sessions"][0]["model"], "other-model")

    def test_review_method_comes_from_the_brief_then_the_config(self):
        inp = ppr.load_round_input({"findings": [], "reviews": [{"model": "Model C", "method": None}]})
        rec = ppr.merge_record({}, repo="o/r", pr=1, branch=None, k=1, sha=SHA, score=5,
                               reviewers="", inp=inp, sessions=[], runs=[], when="t", methods={})
        self.assertIsNone(rec["reviews"][0]["method"])
        inp = ppr.load_round_input({"findings": []})
        rec = ppr.merge_record({}, repo="o/r", pr=1, branch=None, k=1, sha=SHA, score=5,
                               reviewers="Claude Opus 5.5 (xhigh), GPT-6.3 Astra, Model B", inp=inp,
                               sessions=[{"model": "claude-opus-5-5", "method": "opus-review", "input": 1},
                                         {"model": "gpt-6.3-astra", "method": None, "input": 1}],
                               runs=["x-r1-abcd"], when="t",
                               methods={"gpt63astra": "opus-review", "modelb": "opus-review"})
        got = {r["model"]: (r.get("method"), "method_sha" in r) for r in rec["reviews"]}
        self.assertEqual(got, {"Claude Opus 5.5": ("opus-review", True), "GPT-6.3 Astra": (None, False),
                               "Model B": ("opus-review", True)})
        self.assertEqual(ppr.METHOD_LINE_RE.search(
            "Crossfire run: x\nMethod: before you review, read /a/skills/opus-review/SKILL.md and follow it.").group(1),
            "opus-review")
        old = ppr.merge_record({}, repo="o/r", pr=1, branch=None, k=1, sha=SHA, score=5,
                               reviewers="Model B", inp=inp, sessions=[], runs=[], when="t")
        self.assertNotIn("method", old["reviews"][0])

    def test_record_command_for_local_mode(self):
        inp = self.write("in.json", {"findings": [F(sev="P2")]})
        ns = lambda **kw: argparse.Namespace(**{"repo": "o/my.repo", "pr": None, "branch": "feat/x", "head": SHA,
                                               "round": 1, "reviewers": "Model A (high)", "input": inp,
                                               "run": [], "repo_dir": ".", **kw})
        res = ppr.cmd_record(ns())
        self.assertEqual((res["score"], Path(res["record"]).name), (4, "my.repo-feat-x.json"))
        with self.assertRaises(ppr.CliError):
            ppr.cmd_record(ns(pr=3))
        (self.user / "config.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ppr.CliError):
            ppr.cmd_record(ns())

    def test_unwritable_record_is_a_warning(self):
        self.records.write_text("not a folder", encoding="utf-8")
        res = self.run_round(FakeGitHub(), {"findings": []})
        self.assertEqual(res["status"], "posted")
        self.assertTrue(any("review record" in w for w in res["warnings"]))

    def test_narrowed_outcome_shows_on_the_card_and_in_the_record(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F()]})
        lost = "the early upload now starts only for notes with a remembered thread (user agreed in the thread)"
        self.run_round(gh, {"findings": [], "resolved": [{"id": "S1", "outcome": "narrowed", "narrowed": lost}]},
                       k=2, head=SHA2)
        body = gh.reviews[-1]["body"]
        self.assertIn("- ⚠️ [S1", body)
        self.assertIn("**narrowed with the user's approval:** " + lost, body)
        by = {f["id"]: f for f in self.load()["findings"]}
        self.assertEqual((by["S1"]["outcome"], by["S1"]["narrowed"]), ("narrowed", lost))
        with self.assertRaises(ppr.CliError):                         # what users lose must be named
            ppr.load_round_input({"resolved": [{"id": "S1", "outcome": "narrowed"}]})

    def test_bad_record_input(self):
        for bad in ({"resolved": [{"id": "S1", "outcome": "maybe"}]}, {"kind": "other"},
                    {"declined": [{"title": "no id"}]}, {"reviews": [{"effort": "high"}]},
                    {"findings": [dict(F(), found_by=[{"model": "A", "severity": "P5"}])]}):
            with self.assertRaises(ppr.CliError):
                ppr.load_round_input(bad)


SHA3 = "c" * 40


class TestCoverage(Base):
    """A 5/5 approval needs every round 1 reviewer to have reviewed the final code."""

    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub()
        self.run_round(self.gh, {"findings": [F()]}, reviewers="Model A (high), Model B (high)")

    def posted(self):
        return len(self.gh.reviews) + len(self.gh.issue_comments)

    def test_footer_roles_round_trip(self):
        body = ppr.render_round_comment(k=3, sha=SHA, score=5, note="", reviewers="A (high)", findings=[],
                                        links={}, inline=set(), resolved=[], resolved_info={},
                                        confirmers="C (high)", coverage="B (max)")
        self.assertIn("reviewed by A (high) · coverage review by B (max) · confirmed by C (high) · crossfire", body)
        self.assertEqual(ppr.parse_footer(body), {"reviewed": ["A"], "coverage": ["B"], "confirmed": ["C"]})
        old = "<sub>Round 1 · `aaaaaaa` · reviewed by A (high), B (high) · crossfire</sub><br>\n<sub>Tokens</sub>"
        self.assertEqual(ppr.parse_footer(old)["reviewed"], ["A", "B"])

    def test_small_change_missed_is_fine(self):
        self.gh.compare[(SHA, SHA2)] = 150
        self.gh.lockfile_lines = 5000   # lockfiles never count
        res = self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A")
        self.assertEqual((res["score"], res["event"], res["coverage_gaps"]), (5, "APPROVE", []))

    def test_large_change_missed_blocks_approval(self):
        self.gh.compare[(SHA, SHA2)] = 250
        before = self.posted()
        with self.assertRaises(ppr.CliError) as e:
            self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A")
        self.assertIn("Model B has not reviewed 250 changed lines since round 1", str(e.exception))
        self.assertEqual(self.posted(), before)   # nothing posted

    def test_gap_is_reported_before_approval_and_a_coverage_review_clears_it(self):
        self.gh.compare[(SHA, SHA2)] = 250
        res = self.run_round(self.gh, {"findings": [F("S2")], "resolved": ["S1"]}, k=2, head=SHA2,
                             reviewers="Model A")
        self.assertEqual(res["score"], 3)
        self.assertEqual([(g["reviewer"], g["changed_lines"], g["since_sha"], g["missed_rounds"])
                          for g in res["coverage_gaps"]], [("Model B", 250, SHA, [2])])
        # Fix round 3 by Model A only, plus Model B catching up on everything since round 1.
        self.gh.compare[(SHA2, SHA3)] = 40
        res = self.run_round(self.gh, {"findings": [], "resolved": ["S2"]}, k=3, head=SHA3,
                             reviewers="Model A (high)", coverage="Model B (high)")
        self.assertEqual((res["score"], res["event"], res["coverage_gaps"]), (5, "APPROVE", []))
        self.assertIn("coverage review by Model B (high)", self.gh.reviews[-1]["body"])

    def test_coverage_review_on_the_same_head(self):
        self.gh.compare[(SHA, SHA2)] = 250
        self.run_round(self.gh, {"findings": [F(sev="P2")], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A")
        res = self.run_round(self.gh, {"findings": [], "resolved": ["S1"], "kind": "confirm"}, k=3, head=SHA2,
                             reviewers="Model A", coverage="Model B")
        self.assertEqual(res["event"], "APPROVE")

    def test_a_fix_round_review_does_not_clear_an_earlier_gap(self):
        self.gh.compare[(SHA, SHA2)] = 250
        self.gh.compare[(SHA2, SHA3)] = 10
        self.run_round(self.gh, {"findings": [F("S2")], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A")
        with self.assertRaises(ppr.CliError):
            self.run_round(self.gh, {"findings": [], "resolved": ["S2"]}, k=3, head=SHA3,
                           reviewers="Model A, Model B")

    def test_confirmers_do_not_count_as_review(self):
        self.gh.compare[(SHA, SHA2)] = 250
        self.run_round(self.gh, {"findings": [F(sev="P2")], "resolved": ["S1"]}, k=2, head=SHA2,
                       reviewers="Model A, Model B")
        self.gh.compare[(SHA2, SHA3)] = 300
        # The old way: a confirmation round lists its confirmers in --reviewers with kind "confirm".
        with self.assertRaises(ppr.CliError) as e:
            self.run_round(self.gh, {"findings": [], "resolved": ["S1"], "kind": "confirm"}, k=3, head=SHA3,
                           reviewers="Model A")
        self.assertIn("Model A has not reviewed 300", str(e.exception))
        self.assertIn("Model B has not reviewed 300", str(e.exception))

    def test_accept_stale_approves_and_says_so(self):
        self.gh.compare[(SHA, SHA2)] = 250
        res = self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A",
                             accept_stale="The user chose to stop.")
        self.assertEqual(res["event"], "APPROVE")
        body = self.gh.reviews[-1]["body"]
        self.assertIn("Approved without a final review by every round 1 reviewer", body)
        self.assertIn("Model B has not reviewed 250 changed lines since round 1", body)
        self.assertIn("Reason: The user chose to stop.", body)

    def test_unknown_size_counts_as_a_gap(self):
        res = self.run_round(self.gh, {"findings": [F("S2")]}, k=2, head=SHA2, reviewers="Model A")
        self.assertEqual(res["coverage_gaps"][0]["changed_lines"], None)

    def test_status_lists_gaps(self):
        self.gh.compare[(SHA, SHA2)] = 250
        self.run_round(self.gh, {"findings": [F("S2")], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A")
        res = ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), self.gh)
        self.assertEqual([g["reviewer"] for g in res["coverage_gaps"]], ["Model B"])

    def test_limit_comes_from_the_config(self):
        user = Path(self.tmp.name) / "user"
        user.mkdir()
        (user / "config.json").write_text(json.dumps({"limits": {"new_change_lines": 300}}), encoding="utf-8")
        self.gh.compare[(SHA, SHA2)] = 250
        with mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(user)}):
            res = self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2,
                                 reviewers="Model A")
        self.assertEqual(res["event"], "APPROVE")

    def test_record_lists_roles(self):
        user = Path(self.tmp.name) / "user2"
        user.mkdir()
        rec_dir = Path(self.tmp.name) / "rec"
        (user / "config.json").write_text(json.dumps({"record_dir": str(rec_dir)}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(user)}):
            self.run_round(self.gh, {"findings": [F(sev="P2")], "resolved": ["S1"]}, k=2, head=SHA,
                           reviewers="Model A (high)", coverage="Model B (max)", confirmers="Model C")
        rec = json.loads((rec_dir / "r-pr1.json").read_text(encoding="utf-8"))
        self.assertEqual([(r["model"], r["kind"]) for r in rec["reviews"] if r["round"] == 2],
                         [("Model A", "fix"), ("Model B", "coverage"), ("Model C", "confirm")])


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


class TestMissWatch(Base):
    URL = "https://hooks.example/secret-token-123"
    OPUS = "Claude Opus 5.5"

    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        self.records = Path(self.tmp.name) / "records"
        self.url_file = Path(self.tmp.name) / "miss-url"
        self.url_file.write_text(self.URL + "\n", encoding="utf-8")
        self.watch = {"model": self.OPUS, "min_severity": "P1", "url_file": str(self.url_file)}
        self.set_config()
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)
        self.sent: list = []
        self.fail: Exception | None = None

        def urlopen(req, timeout=None, context=None):
            if self.fail:
                raise self.fail
            self.sent.append((req.full_url, json.loads(req.data.decode("utf-8"))))
            return FakeResponse()

        patcher = mock.patch.object(ppr.urllib.request, "urlopen", side_effect=urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_config(self, **watch):
        (self.user / "config.json").write_text(json.dumps(
            {"record_dir": str(self.records), "miss_watch": {**self.watch, **watch}}), encoding="utf-8")

    def record(self, data, k=1, head=SHA, reviewers="Model A (high), Claude Opus 5.5 (xhigh)", base=None,
               confirmers=""):
        args = argparse.Namespace(repo="o/r", pr=None, branch="feat", head=head, round=k, reviewers=reviewers,
                                  input=self.write(f"in{k}.json", data), run=[], repo_dir=self.tmp.name,
                                  confirmers=confirmers, coverage="", base=base)
        return ppr.cmd_record(args)

    def load(self):
        return json.loads((self.records / "r-feat.json").read_text(encoding="utf-8"))

    def found(self, fid="S1", sev="P1", by=("Model A",)):
        f = F(fid, sev, body="The token is checked after the write.")
        f["found_by"] = list(by)
        return f

    def test_missed_p1_sends_one_event(self):
        self.record({"findings": [self.found()]}, base="c" * 40)
        self.assertEqual(self.sent, [])
        res = self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=2, head=SHA2,
                          reviewers="Model A (high)")
        self.assertEqual(res["miss_events"], [{"id": "S1", "severity": "P1", "sent": True}])
        self.assertEqual(len(self.sent), 1)
        url, ev = self.sent[0]
        self.assertEqual(url, self.URL)
        self.assertEqual((ev["kind"], ev["model"], ev["repo"], ev["branch"]), ("crossfire.miss", self.OPUS, "o/r", "feat"))
        self.assertEqual((ev["base"], ev["found_round"], ev["found_head"], ev["resolved_round"], ev["resolved_head"]),
                         ("c" * 40, 1, SHA, 2, SHA2))
        self.assertEqual(ev["found_reviewers"], ["Claude Opus 5.5", "Model A"])
        self.assertEqual((ev["finding"]["id"], ev["finding"]["severity"], ev["finding"]["outcome"]), ("S1", "P1", "fixed"))
        self.assertEqual(ev["finding"]["body"], "The token is checked after the write.")
        self.assertNotIn("test", ev)
        rec = self.load()
        miss = rec["findings"][0]["miss"]
        self.assertEqual((miss["sent"], miss["event_id"]), (True, ev["event_id"]))
        self.assertEqual(rec["findings"][0]["body"], "The token is checked after the write.")
        self.assertEqual(rec["rounds"][0]["base"], "c" * 40)
        # Recording the same round again, or a later round, never sends the event again.
        self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=2, head=SHA2,
                    reviewers="Model A (high)")
        self.record({"findings": []}, k=3, head=SHA2, reviewers="Model A (high)")
        self.assertEqual(len(self.sent), 1)

    def test_no_event_when_not_a_miss(self):
        cases = [
            ("found by the watched model too", {"by": ("Model A", "Claude Opus 5.5")}, "fixed", None),
            ("declined", {}, "declined", None),
            ("disagree", {}, "disagree", None),
            ("watched model did not review", {}, "fixed", "Model A (high)"),
        ]
        for name, kw, outcome, reviewers in cases:
            with self.subTest(name):
                if self.records.exists():
                    for f in self.records.iterdir():
                        f.unlink()
                self.record({"findings": [self.found(**kw)]},
                            reviewers=reviewers or "Model A (high), Claude Opus 5.5 (xhigh)")
                res = self.record({"findings": [], "resolved": [{"id": "S1", "outcome": outcome}]}, k=2, head=SHA2)
                self.assertNotIn("miss_events", res)
                self.assertNotIn("miss", self.load()["findings"][0])
        self.assertEqual(self.sent, [])

    def test_confirm_only_review_is_not_a_review(self):
        self.record({"findings": [self.found()]}, reviewers="Model A (high)")
        self.record({"findings": [self.found()]}, k=2, reviewers="Model A (high)",
                    confirmers="Claude Opus 5.5 (xhigh)")
        res = self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=3, head=SHA2)
        self.assertNotIn("miss_events", res)

    def test_narrowed_counts_and_p2_is_only_marked(self):
        self.record({"findings": [self.found("S1", "P1"), self.found("S2", "P2")]})
        res = self.record({"findings": [], "resolved": [
            {"id": "S1", "outcome": "narrowed", "narrowed": "old exports stop working; user agreed"},
            {"id": "S2", "outcome": "fixed"}]}, k=2, head=SHA2)
        self.assertEqual(sorted((m["id"], m["sent"]) for m in res["miss_events"]), [("S1", True), ("S2", False)])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][1]["finding"]["narrowed"], "old exports stop working; user agreed")
        by = {f["id"]: f for f in self.load()["findings"]}
        self.assertEqual(by["S2"]["miss"]["skipped"], "below P1")

    def test_send_failure_is_a_warning_and_retried(self):
        self.record({"findings": [self.found()]})
        self.fail = ppr.urllib.error.URLError(OSError("refused " + self.URL))
        res = self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=2, head=SHA2)
        self.assertEqual(res["miss_events"][0]["sent"], False)
        self.assertTrue(any("not sent" in w for w in res["warnings"]))
        self.assertFalse(any("secret-token" in w for w in res["warnings"]))
        self.assertNotIn("secret-token", json.dumps(self.load()))
        self.fail = None
        res = self.record({"findings": []}, k=3, head=SHA2)
        self.assertEqual(res["miss_events"], [{"id": "S1", "severity": "P1", "sent": True}])
        self.assertEqual(len(self.sent), 1)

    def test_missing_url_file_does_not_fail_the_round(self):
        self.url_file.unlink()
        self.record({"findings": [self.found()]})
        res = self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=2, head=SHA2)
        self.assertEqual(res["status"], "recorded")
        self.assertTrue(any("cannot read the miss_watch url_file" in w for w in res["warnings"]))

    def test_test_flag_marks_the_event(self):
        self.set_config(test=True)
        self.record({"findings": [self.found()]})
        self.record({"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}]}, k=2, head=SHA2)
        self.assertTrue(self.sent[0][1]["test"])

    def test_pr_round_reports_misses(self):
        gh = FakeGitHub()
        f = self.found()
        self.run_round(gh, {"findings": [f]}, reviewers="Model A (high), Claude Opus 5.5 (xhigh)")
        res = self.run_round(gh, {"findings": [], "resolved": [{"id": "S1", "outcome": "fixed"}], "kind": "fix"},
                             k=2, head=SHA2, reviewers="Model A (high)", coverage="Claude Opus 5.5 (xhigh)")
        self.assertEqual(res["miss_events"][0]["id"], "S1")
        self.assertEqual(self.sent[0][1]["pr"], 1)

    def test_config_checks(self):
        for watch, msg in (({"model": ""}, "needs a \"model\""), ({"min_severity": "P3"}, "min_severity"),
                           ({"url_file": ""}, "url_file")):
            (self.user / "config.json").write_text(json.dumps({"miss_watch": {**self.watch, **watch}}),
                                                   encoding="utf-8")
            with self.assertRaisesRegex(ppr.CliError, msg):
                ppr.cmd_config(argparse.Namespace(repo_dir=self.tmp.name))


class TestMethod(Base):
    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    def config(self, reviewer):
        (self.user / "config.json").write_text(json.dumps({"reviewers": [reviewer]}), encoding="utf-8")
        return ppr.cmd_config(argparse.Namespace(repo_dir=self.tmp.name))["config"]

    def test_method_path_is_printed(self):
        cfg = self.config({"name": "Opus", "t3": {}, "method": "opus-review"})
        path = cfg["reviewers"][0]["method_path"]
        self.assertTrue(path.endswith("skills/opus-review/SKILL.md"))
        self.assertTrue(Path(path).is_file())

    def test_bad_methods(self):
        for method, msg in (("../crossfire", "skill folder name"), ("no-such-method", "has no")):
            with self.assertRaisesRegex(ppr.CliError, msg):
                self.config({"name": "Opus", "t3": {}, "method": method})


BASE1 = "d" * 40
BASE2 = "e" * 40


def card(k, p1=0, p2=0, new=0, sha=None, **roles):
    """A posted round as `loop_state` reads it: p1 and p2 open findings, of which `new` are new this round."""
    fresh = [f"R{k}N{i}" for i in range(new)]
    kept = [f"K{i}" for i in range(p1 + p2 - new)]              # carried over from round 1
    ids = fresh + kept
    return {"round": k, "sha": sha or f"{k:040x}", "created_at": f"t{k:03}",
            "score": ppr.compute_score([ppr.Finding(i, "P1" if n < p1 else "P2", "f", 1, "t", "")
                                        for n, i in enumerate(ids)]),
            "open": {i: ("P1" if n < p1 else "P2") for n, i in enumerate(ids)},
            "reviewed": roles.get("reviewed", ["A"]), "coverage": roles.get("coverage", []),
            "confirmed": roles.get("confirmed", [])}


def trail(*rounds):
    """Rounds as (round, open P1, open P2, new). Round 1 seeds the carried-over ids."""
    out = []
    for k, p1, p2, new in rounds:
        c = card(k, p1, p2, new)
        if k == 1:
            c["open"] = {f"K{i}": ("P1" if i < p1 else "P2") for i in range(p1 + p2)}
        out.append(c)
    return out


class TestLoop(Base):
    """The tool watches the loop: it reports the trend and refuses the next round while a rethink is due."""

    LIMITS = ppr.LIMIT_DEFAULTS

    def due(self, cards, rethinks=()):
        return ppr.loop_state(cards, [{"after_round": k} for k in rethinks], self.LIMITS)["rethink"]

    def test_card_rows_are_read_back(self):
        fs = [ppr.Finding("S1", "P1", "src/a.py", 2, "Null `deref` — in [x]", "Body.", ["Model A"]),
              ppr.Finding("N-2.b", "P2", "docs/x.md", None, "Wrong · sentence", "Outside.\n\n- <img alt=\"P0\"> no"),
              ppr.Finding("S3", "P0", "src/b.py", 9, "Leak", "")]
        body = ppr.render_round_comment(k=2, sha=SHA, score=1, note="", reviewers="A", findings=fs,
                                        links={"S1": "https://gh/t1"}, inline={"S1"}, resolved=["S0"],
                                        resolved_info={"S0": {"title": "Old", "url": "https://gh/t0"}}, base=BASE1)
        self.assertEqual(ppr.parse_open(body), {"S3": "P0", "S1": "P1", "N-2.b": "P2"})
        self.assertEqual(ppr.parse_base_marker(body), BASE1)
        self.assertEqual(ppr.parse_round_marker(body), (2, SHA))
        self.assertEqual(ppr.parse_open("### Confidence Score: 5/5\n\nNo open findings."), {})

    def test_healthy_loops_need_no_rethink(self):
        # P2s only, confirmed in two rounds; and 3 P1 -> 1 -> 0, then two confirmations that bring nothing new.
        two = trail((1, 0, 8, 8), (2, 0, 2, 0), (3, 0, 0, 0))
        three = trail((1, 3, 6, 9), (2, 1, 9, 10), (3, 0, 6, 6), (4, 0, 1, 0), (5, 0, 0, 0))
        for cards in (two, three):
            for n in range(1, len(cards) + 1):
                self.assertFalse(self.due(cards[:n])["due"], (len(cards), n))

    def test_p2_loop_is_caught_at_the_second_noisy_confirmation(self):
        # The P0/P1 are gone after round 3; then each round that is due to confirm fixes brings new P2s.
        cards = trail((1, 2, 11, 13), (2, 1, 5, 6), (3, 0, 4, 4), (4, 0, 3, 3), (5, 0, 1, 1), (6, 0, 1, 1))
        self.assertFalse(self.due(cards[:4])["due"])
        r = self.due(cards[:5])
        self.assertEqual((r["due"], r["after_round"]), (True, 5))
        self.assertIn("P2 loop: rounds 4, 5 were due to confirm fixes, and each left a finding open", r["reasons"][0])
        # A fix that two confirmations in a row did not confirm brings nothing new, and it counts the same.
        stuck = trail((1, 1, 3, 4), (2, 0, 2, 0), (3, 0, 1, 0), (4, 0, 1, 0))
        self.assertFalse(self.due(stuck[:3])["due"])
        self.assertEqual(self.due(stuck)["after_round"], 4)
        # A round number that was refused (round 3 here) leaves no card: the count does not need it.
        cards = trail((1, 4, 12, 16), (2, 0, 8, 7), (4, 0, 4, 4), (5, 0, 2, 1))
        self.assertEqual(self.due(cards)["after_round"], 5)

    def test_not_converging_is_caught_after_round_3(self):
        # Open P1 per round: 1, 2, 1, 3, 4.
        cards = trail((1, 1, 10, 11), (2, 2, 6, 6), (3, 1, 5, 4), (4, 3, 1, 4), (5, 4, 2, 5))
        self.assertFalse(self.due(cards[:2])["due"])
        r = self.due(cards[:3])
        self.assertEqual((r["due"], r["after_round"]), (True, 3))
        self.assertIn("not converging: 1 P0/P1 open after round 3, 1 after round 1", r["reasons"])
        self.assertEqual(ppr.loop_state(cards, [], self.LIMITS)["trend"],
                         "P0/P1 per round: r1 1, r2 2, r3 1, r4 3, r5 4")

    def test_long_loop_and_falling_counts(self):
        cards = trail((1, 5, 0, 5), (2, 4, 0, 1), (3, 3, 0, 1), (4, 2, 0, 1))
        self.assertFalse(self.due(cards[:3])["due"])                    # falling: no rethink yet
        self.assertEqual(self.due(cards)["reasons"],
                         ["long loop: 4 rounds of review and fixes, and a P0/P1 is still open"])
        # A P0/P1 found after a round without one is a new start, not three rounds without progress.
        self.assertFalse(self.due(trail((1, 1, 0, 1), (2, 0, 2, 2), (3, 1, 0, 1)))["due"])

    def test_a_rethink_starts_the_counts_again_and_no_number_of_rethinks_ends_the_loop(self):
        cards = trail((1, 1, 0, 1), (2, 1, 0, 1), (3, 1, 0, 1), (4, 1, 0, 1), (5, 1, 0, 1), (6, 1, 0, 1))
        self.assertFalse(self.due(cards[:3], rethinks=[3])["due"])
        self.assertFalse(self.due(cards[:5], rethinks=[3])["due"])      # rounds 4 and 5: two rounds only
        r = self.due(cards, rethinks=[3])
        self.assertEqual((r["due"], r["after_round"]), (True, 6))
        first = ppr.rethink_text(ppr.loop_state(cards, [{"after_round": 3}], self.LIMITS))
        # A rethink that is due after earlier ones is due in the same way. Nothing asks for an end of the
        # review, also when the config still has the limit that did so.
        more = cards + trail((7, 1, 0, 1), (8, 1, 0, 1), (9, 1, 0, 1))
        for limits in (self.LIMITS, {**self.LIMITS, "rethinks": 1}):
            state = ppr.loop_state(more, [{"after_round": 3}, {"after_round": 6}], limits)
            self.assertEqual(sorted(state["rethink"]), ["after_round", "due", "reasons"])
            self.assertEqual((state["rethink"]["due"], state["rethink"]["after_round"]), (True, 9))
            text = ppr.rethink_text(state)
            self.assertEqual(text.replace("round 9", "round 6").replace("round 7", "round 4"), first)
            # The text says who decides what: the strategists how the review goes on, the user its end.
            self.assertIn("their verdict (continue, change-approach), or the user's decision if they advise to end"
                          " the review", text)
            self.assertNotIn("must end", text)
            self.assertNotIn("already ran", text)

    def test_unreadable_old_card_uses_its_score(self):
        old = {"round": 1, "sha": SHA, "score": 2, "open": {}, "created_at": "t1"}
        self.assertEqual(ppr.loop_state([old], [], self.LIMITS)["rounds"][0]["p0p1"], 2)

    def rethink(self, gh, after=3, verdict="change-approach", by="Model S (xhigh)", **kw):
        inp = self.write("rethink.json", {"verdict": verdict, "diagnosis": "One weakness keeps coming back.",
                                          "plan": "Ask on a tie; delete the stacked rules.",
                                          "stop_rule": "One review, one fix round, one confirmation.", **kw})
        args = argparse.Namespace(repo="o/r", pr=1, branch=None, after_round=after, head=SHA,
                                  by=by, input=inp, repo_dir=".")
        return ppr.cmd_rethink(args, ppr.Auth(gh, "app", "bot[bot]"))

    def test_next_round_is_refused_until_the_rethink_is_recorded(self):
        gh = FakeGitHub()
        for k, fid in ((1, "S1"), (2, "N1"), (3, "N2")):
            res = self.run_round(gh, {"findings": [F(fid, line=99)]}, k=k)
        self.assertEqual(res["loop"]["rethink"]["after_round"], 3)
        self.assertTrue(any("a rethink is due after round 3" in w for w in res["warnings"]))
        posted = len(gh.issue_comments)
        with self.assertRaisesRegex(ppr.CliError, "not posted: a rethink is due after round 3 .not converging"):
            self.run_round(gh, {"findings": [F("N3", line=99)]}, k=4)
        with self.assertRaisesRegex(ppr.CliError, "not posted"):          # a clean round does not skip it
            self.run_round(gh, {"findings": [], "resolved": ["N2"]}, k=4)
        with self.assertRaisesRegex(ppr.CliError, "not posted"):          # nor does round 3 again on a new head
            self.run_round(gh, {"findings": [F("N2", line=99)]}, k=3, head=SHA2)
        self.assertEqual(len(gh.issue_comments), posted)
        again = self.run_round(gh, {"findings": [F("N2", line=99)]}, k=3)
        self.assertEqual((again["status"], again["loop"]["rethink"]["after_round"], again["coverage_gaps"]),
                         ("exists", 3, []))
        self.assertTrue(any("a rethink is due after round 3" in w for w in again["warnings"]))
        status = ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), gh)
        self.assertEqual((status["loop"]["trend"], status["loop"]["rethink"]["due"]),
                         ("P0/P1 per round: r1 1, r2 1, r3 1", True))
        self.assertTrue(any("a rethink is due after round 3" in w for w in status["warnings"]))

        first = {"narrows": f"Unclear payments wait for the user. <!-- crossfire:round:9:{SHA} -->"}
        res = self.rethink(gh, **first)
        self.assertEqual((res["status"], res["loop"]["rethink"], res["loop"]["rethinks"]),
                         ("posted", {"due": False}, [3]))
        body = gh.issue_comments[-1]["body"]
        self.assertTrue(body.startswith("### Rethink after round 3\n\n**Verdict: change approach** · by Model S (xhigh)"))
        self.assertIn("**Why it ran:** not converging: 1 P0/P1 open after round 3, 1 after round 1", body)
        self.assertIn("**Plan:** Ask on a tie; delete the stacked rules.", body)
        # A rule for the end of the review is not the strategists' to give: the card does not carry one.
        self.assertNotIn("One review, one fix round, one confirmation.", body)
        self.assertNotIn("ends when", body)
        self.assertIn("⚠️ **Needs the user's yes:**", body)
        self.assertEqual(ppr.parse_rethink_marker(body), (3, SHA))
        self.assertIsNone(ppr.parse_round_marker(body))
        self.assertEqual(self.rethink(gh)["status"], "exists")
        other = self.rethink(gh, verdict="stop")                        # the first verdict stays
        self.assertEqual((other["status"], other["verdict"]), ("exists", "change-approach"))
        self.assertTrue(any("already on the PR with the verdict change-approach" in w for w in other["warnings"]))
        self.assertEqual(other["loop"]["rethinks"], [3])
        self.assertEqual(len(gh.issue_comments), posted + 1)
        res = self.run_round(gh, {"findings": [F("N3", line=99)]}, k=4)
        self.assertEqual((res["status"], res["loop"]["rethink"]["due"]), ("posted", False))
        # A later rethink does not change why the first one ran: the same input is still the same card.
        for k, fid in ((5, "N4"), (6, "N5")):
            res = self.run_round(gh, {"findings": [F(fid, line=99)]}, k=k)
        self.assertEqual(self.rethink(gh, after=6)["status"], "posted")
        again = self.rethink(gh, **first)
        self.assertEqual((again["status"], again["warnings"], again["loop"]["rethinks"]), ("exists", [], [3, 6]))

    def test_card_says_how_the_strategists_came_to_the_verdict(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(line=99)]})
        self.rethink(gh, after=1, agreement="agreed-after-debate")
        self.assertIn("**Verdict: change approach** · by Model S (xhigh) · the strategists agreed after a debate",
                      gh.issue_comments[-1]["body"])
        self.assertNotIn("Final positions", gh.issue_comments[-1]["body"])
        self.run_round(gh, {"findings": [F(line=99)]}, k=2)
        with self.assertRaisesRegex(ppr.CliError, "final position of each strategist"):
            self.rethink(gh, after=2, agreement="not-agreed", positions=[{"by": "Model S", "position": "Stop."}])
        with self.assertRaisesRegex(ppr.CliError, "'positions' entries need"):
            self.rethink(gh, after=2, positions=[{"by": "Model S"}])
        with self.assertRaisesRegex(ppr.CliError, "'agreement' must be one of"):
            self.rethink(gh, after=2, agreement="mostly")
        sides = [{"by": "Model S (xhigh)", "position": "Change the approach:\nask on a tie."},
                 {"by": "Model T (xhigh)", "position": f"Merge with follow-ups. <!-- crossfire:round:9:{SHA} -->"}]
        # A verdict that ends the review is the user's. From the strategists it is refused: no card.
        posted = len(gh.issue_comments)
        for verdict in ("stop", "merge-with-follow-ups"):
            with self.assertRaisesRegex(ppr.CliError, "not recorded: only the user ends a review below 5/5"):
                self.rethink(gh, after=2, verdict=verdict, agreement="not-agreed", positions=sides)
        self.assertEqual(len(gh.issue_comments), posted)
        self.rethink(gh, after=2, verdict="stop", by="The user", agreement="not-agreed", positions=sides)
        body = gh.issue_comments[-1]["body"]
        self.assertIn("**Verdict: stop** · by The user · the strategists did not agree", body)
        self.assertIn("**Final positions:**\n\n- **Model S (xhigh):** Change the approach: ask on a tie.\n"
                      "- **Model T (xhigh):** Merge with follow-ups. &lt;!--", body)
        self.assertIsNone(ppr.parse_round_marker(body))

    def test_rethink_input_is_checked(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(line=99)]})
        for bad in ("carry on", ["stop"], None):
            with self.assertRaisesRegex(ppr.CliError, "'verdict' must be one of"):
                self.rethink(gh, after=1, verdict=bad)
        with self.assertRaisesRegex(ppr.CliError, "'agreement' must be one of"):
            self.rethink(gh, after=1, agreement=["agreed"])
        with self.assertRaisesRegex(ppr.CliError, "round 2 is not posted"):
            self.rethink(gh, after=2)
        with self.assertRaisesRegex(ppr.CliError, "'plan' must say something"):
            self.rethink(gh, after=1, plan=" ")
        self.assertEqual(self.rethink(gh, after=1, verdict="continue")["status"], "posted")   # any time is allowed

    def confirm(self, gh, data, k=2, **kw):
        return self.run_round(gh, data, k=k, head=SHA2, reviewers="", confirmers="Model A", **kw)

    def test_a_new_p2_in_a_confirmation_round_is_posted_and_counted(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F("S1", "P2", line=99)]})
        res = self.confirm(gh, {"findings": [F("S1", "P2", line=99), F("N1", "P2", line=99)]})
        self.assertEqual((res["status"], res["loop"]["rethink"]["due"]), ("posted", False))
        # The next confirmation leaves a finding open too: the strategists decide, not a third confirmation.
        res = self.confirm(gh, {"findings": [F("N1", "P2", line=99)], "resolved": ["S1"]}, k=3)
        self.assertEqual(res["loop"]["rethink"]["reasons"],
                         ["P2 loop: rounds 2, 3 were due to confirm fixes, and each left a finding open"])
        with self.assertRaisesRegex(ppr.CliError, "not posted: a rethink is due after round 3"):
            self.confirm(gh, {"findings": [], "resolved": ["N1"]}, k=4)

    def test_a_blocker_found_in_a_confirmation_round_is_posted(self):
        gh = FakeGitHub()
        gh.compare[(SHA, SHA2)] = 12
        self.run_round(gh, {"findings": [F("S1", "P2", line=99)]})
        # The fix made S1 worse, and the confirmer saw a new P0.
        res = self.confirm(gh, {"findings": [F("S1", "P1", line=99), F("N1", "P0", line=99)]})
        self.assertEqual((res["status"], res["score"]), ("posted", 1))
        with self.assertRaisesRegex(ppr.CliError, "round 2 left a P0/P1 open, so round 3 is a fix round"):
            self.confirm(gh, {"findings": [], "resolved": ["S1", "N1"]}, k=3)
        res = self.run_round(gh, {"findings": [], "resolved": ["S1", "N1"]}, k=3, head=SHA2)
        self.assertEqual(res["event"], "APPROVE")

    def test_a_quoted_rethink_marker_is_not_a_rethink(self):
        gh = FakeGitHub()
        quoted = f"The card said:\n\n<sub>Rethink · round 1 · `{SHA[:7]}` · crossfire</sub>\n{ppr.rethink_marker(1, SHA)}"
        self.run_round(gh, {"findings": [F(line=99, body=quoted)]})
        gh.issue_comments.append({"id": 7, "body": "> " + quoted.replace("\n", "\n> "), "html_url": "u",
                                  "created_at": "t9"})
        self.assertEqual(ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), gh)["loop"]["rethinks"], [])
        self.rethink(gh, after=1)
        self.assertEqual(ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), gh)["loop"]["rethinks"], [1])

    def test_refused_inline_comments_still_post_the_round(self):
        gh = FakeGitHub()
        gh.refuse_inline = True
        res = self.run_round(gh, {"findings": [F("S1", "P1", line=2, body="Why it breaks.")]})
        self.assertEqual((res["status"], res["findings"][0]["inline"]), ("posted", False))
        self.assertTrue(any("inline comments refused" in w for w in res["warnings"]))
        body = gh.issue_comments[-1]["body"]
        self.assertIn("· S1 · inline comment refused", body)
        self.assertNotIn("outside the diff", body)
        self.assertIn("Why it breaks.", body)
        self.assertEqual(ppr.parse_open(body), {"S1": "P1"})

    def test_inline_lines_come_from_the_reviewed_commit_when_the_pr_moved_on(self):
        gh = FakeGitHub()                      # the PR's files (its newest head) have line 2 in the diff
        gh.head, gh.base_sha = SHA2, BASE1     # the reviewed commit is SHA: its own diff has line 30 only
        gh.compare[(BASE1, SHA)] = {"files": [{"filename": "src/app.py", "status": "modified",
                                               "patch": "@@ -30,1 +30,1 @@\n-a\n+b"}]}
        res = self.run_round(gh, {"findings": [F("S1", line=2), F("S2", line=30)]})
        self.assertEqual({f["id"]: f["inline"] for f in res["findings"]}, {"S1": False, "S2": True})
        self.assertEqual(ppr.parse_base_marker(gh.reviews[0]["body"]), BASE1)


class TestRewrittenHistory(Base):
    """A rebase or an amended commit between two rounds must not count as lines nobody reviewed."""

    BELOW = [f"base line {i}" for i in range(400)]                      # src/app.py before the change
    BLOCK = [f"block line {i}" for i in range(250)]

    @staticmethod
    def text(lines):
        return "\n".join(lines) + "\n"

    @staticmethod
    def more(lines, n=120, at=350, tag="base added"):
        """The lines with `n` new lines before line `at`."""
        return lines[:at] + [f"{tag} {i}" for i in range(n)] + lines[at:]

    @staticmethod
    def moved(lines, start, end, to):
        """The lines with the block from `start` to `end` before line `to`."""
        return lines[:start] + lines[end:to] + lines[start:end] + lines[to:]

    def setUp(self):
        super().setUp()
        self.gh = gh = FakeGitHub()
        gh.base_sha = BASE1
        gh.put(BASE1, {"src/app.py": self.text(self.BELOW), "src/same.py": "one\n", "yarn.lock": "v1\n"})
        # The change: two lines added before line 10, and line 40 changed.
        self.old = self.BELOW[:10] + ["+one", "+two"] + self.BELOW[10:40] + ["line 40, changed"] + self.BELOW[41:]
        gh.put(SHA, {"src/app.py": self.text(self.old), "src/same.py": "one\ntwo\n", "yarn.lock": "v2\n" * 9000})
        gh.comparison(BASE1, SHA)
        self.run_round(gh, {"findings": [F()]}, reviewers="Model A (high), Model B (high)")
        gh.base_sha = BASE2                                             # the branch below moved: a rebase
        # The commits differ by the whole change and by what the new base brought in.
        gh.compare[(SHA, SHA2)] = {"status": "diverged", "files": [
            {"filename": "src/app.py", "additions": 3000, "deletions": 400}]}

    def rebase(self, app, below=None, base=None, head=None, renames=(), base_renames=()):
        """The new base and the change on top of it. `app`: src/app.py at the new head; `below`: the same
        file at the new base, when the base changed it. `renames`: by the change; `base_renames`: by the
        base branch. Returns the changed lines between the two heads."""
        gh = self.gh
        new_base = {"src/app.py": self.text(below or self.BELOW), "src/same.py": "one\n", "yarn.lock": "v3\n",
                    "base/new.py": "x\n" * 500, **(base or {})}
        gh.put(BASE2, new_base)
        gh.put(SHA2, {**new_base, "src/app.py": self.text(app), "src/same.py": "one\ntwo\n",
                      "yarn.lock": "v4\n" * 9000, **(head or {})})
        gh.comparison(BASE2, SHA2, renames=renames)
        gh.comparison(BASE1, BASE2, renames=base_renames)
        return ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)

    def approve(self, **kw):
        return self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A",
                              **kw)

    def object_queries(self, gh=None):
        return [c for c in (gh or self.gh).calls if c[1] == "/graphql" and "object(expression" in c[2]["query"]]

    BASES = ("complete", "cut off", "diverged")

    @classmethod
    def count(cls, trees, base="complete", renames=((), (), ()), github=None, lookup=True):
        """The changed lines between two versions of a change, from four trees: the old base, the old
        head, the new base and the new head. `base`: GitHub's list of what the base branch changed is
        complete, is cut off, or is not given because the two bases diverged. `renames`: by the old
        version, by the new version and by the base branch. `github`: a list that gets the fake.
        `lookup`: GitHub gives the file versions."""
        gh = FakeGitHub()
        gh.refuse_objects = not lookup
        for commit, tree in zip((BASE1, SHA, BASE2, SHA2), trees):
            gh.put(commit, tree)
        gh.comparison(BASE1, SHA, renames=renames[0])
        gh.comparison(BASE2, SHA2, renames=renames[1])
        gh.comparison(BASE1, BASE2, renames=renames[2], status="diverged" if base == "diverged" else "ahead")
        if base == "cut off":
            gh.compare[(BASE1, BASE2)] = cls.MANY
        gh.compare[(SHA, SHA2)] = {"status": "diverged", "files": []}
        if github is not None:
            github.append(gh)
        return ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)

    def test_a_pure_rebase_changes_nothing(self):
        # The new base changed the same file in another place.
        below = self.BELOW[:300] + ["base added"] + self.BELOW[300:]
        self.assertEqual(self.rebase(self.old[:302] + ["base added"] + self.old[302:], below), 0)
        self.assertEqual(len(self.object_queries()), 2)                 # the blob ids, then the texts
        res = self.approve()
        self.assertEqual((res["event"], res["coverage_gaps"]), ("APPROVE", []))

    def test_only_the_changes_own_lines_count(self):
        # Model B missed round 2: one added line dropped, 250 lines added. The base changed other files only.
        app = self.BELOW[:10] + ["+one"] + self.old[12:] + [f"n{i}" for i in range(250)]
        self.assertEqual(self.rebase(app), 251)
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed 251 changed lines"):
            self.approve()

    def test_a_block_that_moved_as_a_whole_counts(self):
        below, block = self.BELOW, self.BLOCK
        self.gh.put(SHA, {"src/app.py": self.text(below[:5] + block + below[5:])})      # the change adds a block
        self.gh.comparison(BASE1, SHA)
        # The rebased change has the block in another place, and nothing else differs in the file.
        self.assertEqual(self.rebase(below[:350] + block + below[350:]), 500)
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed 500 changed lines"):
            self.approve()
        # The same when the new base changed the file too.
        moved = below[:350] + block + below[350:380] + ["base added"] + below[380:]
        self.assertEqual(self.rebase(moved, below[:380] + ["base added"] + below[380:]), 500)
        # The new base has the block where the change had it, and the change adds it once more elsewhere.
        twice = below[:5] + block + below[5:350] + block + below[350:]
        self.assertEqual(self.rebase(twice, below[:5] + block + below[5:]), 250)

    def test_changes_next_to_each_other_are_no_change_by_the_author(self):
        # The new base changed the line just below the two added lines. Git stops at such a rebase; the
        # author then kept both changes.
        below = self.BELOW[:10] + ["line 10, by the base"] + self.BELOW[11:]
        self.assertEqual(self.rebase(self.old[:12] + ["line 10, by the base"] + self.old[13:], below), 0)
        # The same when the new base removed the line just above them.
        self.assertEqual(self.rebase(self.old[:9] + self.old[10:], self.BELOW[:9] + self.BELOW[10:]), 0)

    def test_a_conflict_that_the_author_resolved_counts_little(self):
        # The new base changed line 40, which the change also changed.
        below = self.BELOW[:40] + ["line 40, by the base"] + self.BELOW[41:]
        resolved = lambda line: self.old[:42] + [line] + self.old[43:]
        self.assertEqual(self.rebase(resolved("line 40, by both"), below), 3)      # both lines went, one came
        self.assertEqual(self.rebase(resolved("line 40, by the base"), below), 1)  # the change's own line went
        self.assertEqual(self.rebase(resolved("line 40, changed"), below), 1)      # the base's line went

    def test_a_renamed_file_is_compared_with_its_earlier_name(self):
        gh = self.gh
        lib = [f"lib {i}" for i in range(30)]
        edited = lib[:5] + ["lib 5, changed"] + lib[6:]
        gh.put(BASE1, {"old/lib.py": self.text(lib)})
        gh.put(SHA, {"new/lib.py": self.text(edited)})                  # the change renames the file and edits it
        gh.comparison(BASE1, SHA, renames=[("old/lib.py", "new/lib.py")])
        n = self.rebase(self.old, base={"old/lib.py": self.text(lib + ["base added"])},
                        head={"old/lib.py": None, "new/lib.py": self.text(edited + ["base added"])},
                        renames=[("old/lib.py", "new/lib.py")])
        self.assertEqual(n, 0)

    def test_a_rename_by_the_base_branch_is_no_change(self):
        gh = self.gh
        lib = [f"lib {i}" for i in range(300)]
        edited = lib[:5] + [f"new {i}" for i in range(250)] + lib[5:]
        gh.put(BASE1, {"old/lib.py": self.text(lib)})
        gh.put(SHA, {"old/lib.py": self.text(edited)})                  # the change adds 250 lines to the file
        gh.comparison(BASE1, SHA)
        moved = dict(base={"new/lib.py": self.text(lib + ["base added"])}, base_renames=[("old/lib.py", "new/lib.py")])
        # The base branch renamed the file and changed it. Git carries the change's lines to the new path.
        self.assertEqual(self.rebase(self.old, head={"new/lib.py": self.text(edited + ["base added"])}, **moved), 0)
        # One more line by the author counts, and nothing else.
        head = {"new/lib.py": self.text(edited + ["base added", "by the author"])}
        self.assertEqual(self.rebase(self.old, head=head, **moved), 1)

    def test_a_rename_that_only_one_version_has_counts_no_line(self):
        gh = self.gh
        lib = [f"lib {i}" for i in range(300)]
        edited = lib[:5] + ["lib 5, changed"] + lib[6:]
        there = {"old/lib.py": self.text(lib), "docs/a.md": None, "docs/b.md": None}
        rename = [("old/lib.py", "new/lib.py")]
        gh.put(BASE1, there)
        # The first version edits the file in place. The second one also renames it.
        gh.put(SHA, {"old/lib.py": self.text(edited)})
        gh.comparison(BASE1, SHA)
        renamed = {"old/lib.py": None, "new/lib.py": self.text(edited)}
        self.assertEqual(self.rebase(self.old, base=there, head=renamed, renames=rename), 0)
        # The first version renames the file. The second one edits it in place.
        gh.put(SHA, renamed)
        gh.comparison(BASE1, SHA, renames=rename)
        gh.put(SHA2, {"new/lib.py": None})
        self.assertEqual(self.rebase(self.old, base=there, head={"old/lib.py": self.text(edited)}), 0)
        # The first version does not touch the file. The second one renames it and changes one line.
        gh.put(SHA, {"old/lib.py": self.text(lib), "new/lib.py": None})
        gh.comparison(BASE1, SHA)
        self.assertEqual(self.rebase(self.old, base=there, head=renamed, renames=rename), 2)
        # A file that the change adds has another name in the second version.
        gh.put(SHA, {"docs/a.md": "text\n" * 300})
        gh.comparison(BASE1, SHA)
        gh.put(SHA2, {"new/lib.py": None})
        self.assertEqual(self.rebase(self.old, base=there, head={"docs/b.md": "text\n" * 300}), 0)

    def test_a_rename_that_becomes_a_removal_counts_the_file(self):
        gh = self.gh
        lib = self.text([f"lib {i}" for i in range(300)])
        there, rename = {"old/lib.py": lib}, [("old/lib.py", "new/lib.py")]
        gh.put(BASE1, there)
        # The first version renames the file. The second one removes it.
        gh.put(SHA, {"old/lib.py": None, "new/lib.py": lib})
        gh.comparison(BASE1, SHA, renames=rename)
        self.assertEqual(self.rebase(self.old, base=there, head={"old/lib.py": None}), 300)
        # The first version removes the file. The second one renames it.
        gh.put(SHA, {"new/lib.py": None})
        gh.comparison(BASE1, SHA)
        head = {"old/lib.py": None, "new/lib.py": lib}
        self.assertEqual(self.rebase(self.old, base=there, head=head, renames=rename), 300)

    def test_a_move_that_becomes_a_copy_counts_the_file_that_is_back(self):
        gh = self.gh
        lib = self.text([f"lib {i}" for i in range(300)])
        there, rename = {"old/lib.py": lib}, [("old/lib.py", "new/lib.py")]
        gh.put(BASE1, there)
        # The first version moves the file. The second one keeps it and adds the copy.
        gh.put(SHA, {"old/lib.py": None, "new/lib.py": lib})
        gh.comparison(BASE1, SHA, renames=rename)
        self.assertEqual(self.rebase(self.old, base=there, head={"new/lib.py": lib}), 300)
        # The first version keeps the file and adds a copy. The second one moves the file.
        gh.put(SHA, {"old/lib.py": lib, "new/lib.py": lib})
        gh.comparison(BASE1, SHA)
        head = {"old/lib.py": None, "new/lib.py": lib}
        self.assertEqual(self.rebase(self.old, base=there, head=head, renames=rename), 300)

    MANY = {"status": "ahead", "files": [{"filename": f"f{i}.py", "status": "modified"}
                                         for i in range(ppr.COMPARE_FILE_LIMIT)]}

    def test_a_large_added_file_that_the_new_base_took_counts_only_what_differs(self):
        z = {"z": "z\n"}
        big = self.text([f"line {i}" for i in range(6001)])
        mine = {**z, "big.py": big}
        # The change adds the file, and the base branch took all of it.
        self.assertEqual(self.count((z, mine, mine, mine)), 0)
        # The base branch has another line in the middle, and the new version has the author's line.
        took = {**z, "big.py": big.replace("line 3000\n", "line 3000, as the base has it\n")}
        self.assertEqual(self.count((z, mine, took, mine)), 1)

    def test_an_added_file_with_another_name_counts_no_line_with_each_list_of_the_base(self):
        z, up = {"z": "z\n"}, {"z": "z\n", "up": "u\n"}
        page = self.text([f"row {i}" for i in range(133)])
        for base in self.BASES:
            # The change adds a file, and the new version has it under another name.
            self.assertEqual(self.count((z, {**z, "a/index.html": page}, up, {**up, "a/page.html": page}), base),
                             0, base)
            # The base branch took the file, and the new version adds a copy of it.
            took = {**z, "a/index.html": page}
            self.assertEqual(self.count((z, took, took, {**took, "a/page.html": page}), base), 133, base)
            # Two added files with the same content, and both have another name.
            self.assertEqual(self.count((z, {**z, "a0": page, "a1": page}, up, {**up, "b0": page, "b1": page}),
                                        base), 0, base)
            # One of the two has another name, and one more file with that content is added.
            self.assertEqual(self.count((z, {**z, "a0": page, "a1": page}, up,
                                         {**up, "a0": page, "b1": page, "b2": page}), base), 133, base)

    def test_many_added_files_with_other_names_count_no_line(self):
        z, up = {"z": "z\n"}, {"z": "z\n", "up": "u\n"}
        page = self.text([f"row {i}" for i in range(133)])
        for files, same in ((101, False), (201, False), (201, True)):
            for base in self.BASES:
                old = {f"a{i}": page if same else page + f"{i}\n" for i in range(files)}
                new = {f"b{i}": text for i, text in enumerate(old.values())}
                github = []
                self.assertEqual(self.count((z, {**z, **old}, up, {**up, **new}), base, github=github), 0,
                                 (files, same, base))
                # GitHub is asked for the blob ids of the files, and for no text.
                self.assertLessEqual(len(self.object_queries(github[0])), 1 + 2 * files * 3 // ppr.OBJECTS_PER_QUERY)

    def test_another_file_at_the_old_path_of_a_renamed_file_counts_alone(self):
        page = self.text([f"row {i}" for i in range(133)])
        other = self.text([f"other {i}" for i in range(21)])
        # The change renames x to y. The new version keeps y, and has another file at x: GitHub then
        # lists y as an added file and x as a changed one.
        for base in self.BASES:
            self.assertEqual(self.count(({"x": page}, {"y": page}, {"x": page}, {"y": page, "x": other}), base,
                                        renames=([("x", "y")], (), ())), 21, base)
        # The same when the base branch changed the file: its line is in y, as a rebase alone leaves it.
        below = page.replace("row 100\n", "row 100, by the base\n")
        self.assertEqual(self.count(({"x": page}, {"y": page}, {"x": below}, {"y": below, "x": other}),
                                    renames=([("x", "y")], (), ())), 21)
        # The change adds y as a copy of x. The new version removes x: GitHub then lists a rename.
        self.assertEqual(self.count(({"x": page}, {"x": page, "y": page}, {"x": page}, {"y": page}),
                                    renames=((), [("x", "y")], ())), 133)

    def test_a_file_that_moves_to_a_path_that_became_free_counts_no_line(self):
        doc = self.text([f"row {i}" for i in range(131)])
        was = self.text([f"old {i}" for i in range(80)])
        away = ((), (), [("p", "q")])
        for base in self.BASES:
            # The change adds a file. The base branch renames another file away, and the new version has
            # the added file at the path that is now free.
            trees = ({"p": was}, {"p": was, "a": doc}, {"q": was})
            self.assertEqual(self.count((*trees, {"q": was, "p": doc}), base, renames=away), 0, base)
            # The added file stays where it was too: the file at the free path is a copy.
            self.assertEqual(self.count((*trees, {"q": was, "a": doc, "p": doc}), base, renames=away), 131, base)
            # The change itself removed the file at that path, or renamed it away.
            self.assertEqual(self.count(({"p": was}, {"a": doc}, {"p": was}, {"p": doc}), base), 0, base)
            self.assertEqual(self.count(({"p": was}, {"r": was, "a": doc}, {"p": was}, {"r": was, "p": doc}), base,
                                        renames=([("p", "r")], (), ())), 0, base)
            self.assertEqual(self.count(({"p": was}, {"a": doc}, {"p": was}, {"a": doc, "p": doc}), base), 131, base)
        # The change also edited the file that the base branch renamed away.
        edit = was.replace("old 5\n", "old 5, by the change\n")
        self.assertEqual(self.count(({"p": was}, {"p": edit, "a": doc}, {"q": was}, {"q": edit, "p": doc}),
                                    renames=away), 0)
        # GitHub does not give the file versions: the lists alone say that the two added files are one.
        z, up = {"z": "z\n"}, {"z": "z\n", "up": "u\n"}
        self.assertEqual(self.count((z, {**z, "a/old.md": doc}, up, {**up, "a/new.md": doc}), lookup=False), 0)
        self.assertEqual(self.count((z, {**z, "a/old.md": doc}, up, {**up, "a/old.md": doc, "a/new.md": doc}),
                                    lookup=False), 131)

    def test_a_file_that_both_sides_edited_counts_no_line_at_another_path(self):
        a = self.text([f"a {i}" for i in range(130)])
        mine, theirs = a.replace("a 5\n", "a 5, by the change\n"), a.replace("a 100\n", "a 100, by the base\n")
        both = mine.replace("a 100\n", "a 100, by the base\n")
        q = self.text([f"q {i}" for i in range(80)])
        # The change edits a and renames q to r. The base branch edits a in another place. The new
        # version has a, with both edits, at the path q: GitHub lists a as removed and q as changed.
        trees = ({"a": a, "q": q}, {"a": mine, "r": q}, {"a": theirs, "q": q})
        for base in self.BASES:
            self.assertEqual(self.count((*trees, {"q": both, "r": q}), base, renames=([("q", "r")], (), ())), 0, base)
            # The author also adds a line to it.
            self.assertEqual(self.count((*trees, {"q": both + "by the author\n", "r": q}), base,
                                        renames=([("q", "r")], (), ())), 1, base)
            self.assertEqual(self.count((*trees, {"a": both, "r": q}), base,
                                        renames=([("q", "r")], [("q", "r")], ())), 0, base)

    def test_a_file_that_the_change_moves_to_a_path_that_the_new_base_has_is_there_once(self):
        x = self.text([f"x {i}" for i in range(300)])
        # The change moves f to n. The base branch then has another file at n. A rebase alone has the
        # file of the change there.
        trees = ({"f": x}, {"n": x}, {"f": x, "n": x.replace("x 7\n", "x 7, earlier\n")})
        moved = [("f", "n")]
        for base in self.BASES:
            self.assertEqual(self.count((*trees, {"n": x}), base, renames=(moved, (), ())), 0, base)
            # The new version also has a copy: GitHub lists the copy as the renamed file.
            copy = (*trees, {"n": x, "c": x})
            self.assertEqual(self.count(copy, base, renames=(moved, [("f", "c")], ())), 300, base)
        # The copy cannot be read. The diffs that GitHub lists do not have the lines of the file that
        # the base branch had at n: no count.
        with mock.patch.object(ppr, "FILE_SIZE_LIMIT", 50):
            self.assertIsNone(self.count(copy, renames=(moved, [("f", "c")], ())))

    def test_files_at_each_others_paths_are_compared_by_path_when_that_counts_less(self):
        x = self.text([f"line {i}" for i in range(180)])
        first, later = x.replace("line 20\n", "line 20, first\n"), x.replace("line 150\n", "line 150, later\n")
        # One version renames p to r and adds a. The other one renames p to a and adds r. The file at
        # a path differs by one line from the file that the other version has there.
        one, other = ({"a": first, "r": x}, [("p", "r")]), ({"a": x, "r": later}, [("p", "a")])
        for (old, old_renames), (new, new_renames) in ((one, other), (other, one)):
            self.assertEqual(self.count(({"p": x}, old, {"p": x}, new), renames=(old_renames, new_renames, ())), 4)
        # Two files exchanged their paths: no line.
        y = self.text([f"other {i}" for i in range(90)])
        self.assertEqual(self.count(({"z": "z\n"}, {"z": "z\n", "a": x, "b": y}, {"z": "z\n"},
                                     {"z": "z\n", "a": y, "b": x})), 0)

    def test_files_that_are_almost_the_same_are_compared_at_their_own_paths(self):
        block = self.BLOCK

        def with_block(lines, at):
            return self.text(lines[:at] + block + lines[at:])

        for size in (400, 100):                                         # the files are longer than the block, or shorter
            one = self.BELOW[:size]
            other = ["another first line"] + one[1:]
            a, b, near, far = self.text(one), self.text(other), size // 8, size - size // 8
            for kind in self.BASES:
                # The change adds the same block to two files that differ by one line. The new version has
                # the block in another place in each, and b now has the first line of a. By their lines
                # alone, the two files exchanged their names and one line changed.
                trees = ({"a": a, "b": b}, {"a": with_block(one, near), "b": with_block(other, far)}, {"a": a, "b": b},
                         {"a": with_block(one, far), "b": with_block(one, near)})
                moved = 2 * min(len(block), far - near)                 # a block that moved, as a diff counts it
                self.assertEqual(self.count(trees, kind), 2 * moved + 2, (size, kind))
                # The two files have the same text: each one is now what the other one was.
                trees = ({"a": a, "b": a}, {"a": with_block(one, near), "b": with_block(one, far)}, {"a": a, "b": a},
                         {"a": with_block(one, far), "b": with_block(one, near)})
                self.assertEqual(self.count(trees, kind), 2 * moved, (size, kind))
                # The change adds the block to a. The new version has it in b, and b has the text of a.
                trees = ({"a": a, "b": b}, {"a": with_block(one, near), "b": b}, {"a": a, "b": b},
                         {"a": a, "b": with_block(one, near)})
                self.assertEqual(self.count(trees, kind), 502, (size, kind))
        # Two files with no line in common, each with a line that the change added, exchanged their paths.
        p, r = self.text([f"p {i}" for i in range(150)]), self.text([f"r {i}" for i in range(120)])
        for kind in self.BASES:
            self.assertEqual(self.count(({"a": p, "b": r}, {"a": p + "mine\n", "b": r + "mine\n"}, {"a": p, "b": r},
                                         {"a": r + "mine\n", "b": p + "mine\n"}), kind), 0, kind)

    def test_a_file_at_the_path_that_a_file_like_it_left_is_compared_with_that_file(self):
        block, one = self.BLOCK, self.BELOW
        other = ["another first line"] + one[1:]

        def with_block(lines, at):
            return self.text(lines[:at] + block + lines[at:])

        a, b, renamed = self.text(one), self.text(other), ((), [("y", "x")], ())
        for kind in self.BASES:
            # The change adds the same block to two files. The new version has the block in another
            # place in each, and the second file under a new name. That file is then the same as the
            # first one was: by the files alone, the first file went to the new name.
            trees = ({"a": a, "y": b}, {"a": with_block(one, 50), "y": with_block(other, 350)}, {"a": a, "y": b},
                     {"a": with_block(one, 350), "x": with_block(one, 50)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 1002, kind)
            trees = ({"a": a, "y": a}, {"a": with_block(one, 50), "y": with_block(one, 350)}, {"a": a, "y": a},
                     {"a": with_block(one, 350), "x": with_block(one, 50)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 1000, kind)
            # The change adds the block to a. The new version has it in the second file, under a new name.
            trees = ({"a": a, "y": b}, {"a": with_block(one, 50), "y": b}, {"a": a, "y": b},
                     {"a": a, "x": with_block(one, 50)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 502, kind)
        # The same two trees come from files that only moved. The change edits f and adds a copy of it
        # with one more edit. The new version has f under a new name and the copy at the path of f. The
        # data does not say which it was, so the file at f is compared with the one that was there: the
        # lines by which the two differ count, for f and for the file that moved away.
        f = self.text([f"f {i}" for i in range(150)])
        mine = f.replace("f 5\n", "f 5, by the change\n")
        copy = mine.replace("f 9\n", "f 9, in the copy\n")
        self.assertEqual(self.count(({"f": f}, {"f": mine, "n": copy}, {"f": f}, {"m": mine, "f": copy})), 4)
        w = [f"w {i}" for i in range(300)]
        far = self.text(w[:100] + [f"other {i}" for i in range(120)] + w[220:])
        mine = self.text(w + ["by the change"])
        self.assertEqual(self.count(({"f": self.text(w)}, {"f": mine, "n": far}, {"f": self.text(w)},
                                     {"m": mine, "f": far})), 482)

    def test_files_that_are_almost_the_same_are_compared_with_themselves_under_new_names(self):
        block, one = self.BLOCK, self.BELOW
        other = ["another first line"] + one[1:]

        def with_block(lines, at):
            return self.text(lines[:at] + block + lines[at:])

        a, b, renamed = self.text(one), self.text(other), ((), [("a", "dir/a"), ("b", "dir/b")], ())
        for kind in self.BASES:
            # The change adds the same block to two files. The new version has both files in another
            # folder and the block in another place in each, and the second file has the first line of
            # the first one. By the files alone, each file went to the new name of the other one.
            # GitHub lists each file under its own new name, so each one is compared with itself.
            trees = ({"a": a, "b": b}, {"a": with_block(one, 50), "b": with_block(other, 350)}, {"a": a, "b": b},
                     {"dir/a": with_block(one, 350), "dir/b": with_block(one, 50)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 1002, kind)
            # The block moves the same way in both: no file has the text that another one had.
            trees = ({"a": a, "b": b}, {"a": with_block(one, 50), "b": with_block(other, 50)}, {"a": a, "b": b},
                     {"dir/a": with_block(one, 350), "dir/b": with_block(other, 350)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 1000, kind)
            # The files only have new names.
            trees = ({"a": a, "b": b}, {"a": with_block(one, 50), "b": with_block(other, 350)}, {"a": a, "b": b},
                     {"dir/a": with_block(one, 50), "dir/b": with_block(other, 350)})
            self.assertEqual(self.count(trees, kind, renames=renamed), 0, kind)

    def test_files_that_the_new_base_took_are_compared_with_themselves(self):
        block, one = self.BLOCK, self.BELOW

        def with_block(lines, at):
            return self.text(lines[:at] + block + lines[at:])

        a, keep = self.text(one), {"s": "kept\n"}
        old = {**keep, "a": with_block(one, 50), "b": with_block(one, 350)}
        new = {**keep, "a": with_block(one, 350), "b": with_block(one, 50)}
        for kind in self.BASES:
            # The change adds two files that differ only in the place of a block. The base branch takes
            # them, without the block or with it. The new version has the block in the other place in
            # each: each file now has the text that the other one had. A file that the change adds is the
            # file that the new base has at that path, so each one is compared with itself.
            self.assertEqual(self.count((keep, old, {**keep, "a": a, "b": a}, new), kind), 1000, kind)
            self.assertEqual(self.count((keep, old, old, new), kind), 1000, kind)
            # The files are as they were: a rebase alone.
            self.assertEqual(self.count((keep, old, {**keep, "a": a, "b": a}, old), kind), 0, kind)
            self.assertEqual(self.count((keep, old, old, old), kind), 0, kind)

    def test_a_block_that_moves_in_files_that_are_almost_the_same_is_never_lost(self):
        # Two files that are the same or differ by one line, each with a block that the change adds. The
        # files are in the old base, or the change adds them and the base branch can take them. The
        # author moves the block in a file, gives the second file the first line of the first one, and
        # moves files to another folder when GitHub can list that as a rename. Each file is then known
        # by GitHub's lists, so the count is the lines by which each file differs from itself, also when
        # a file now has the text that the other one had.
        rng = random.Random(31)
        one = [f"line {i}" for i in range(60)]
        block = [f"block {i}" for i in range(40)]

        def with_block(lines, at):
            return self.text(lines[:at] + block + lines[at:])

        seen = collections.Counter()
        for i in range(400):
            other = list(one) if rng.random() < 0.5 else ["another first line"] + one[1:]
            before = {"a": (one, rng.choice([5, 50])), "b": (other, rng.choice([5, 50]))}
            after = {p: (one if p == "b" and rng.random() < 0.5 else lines, rng.choice([5, 50]))
                     for p, (lines, at) in before.items()}
            old = {"s": "kept\n", **{p: with_block(*v) for p, v in before.items()}}
            origin = rng.choice(["in the base", "added", "added and taken", "added and taken with the block"])
            base = {"s": "kept\n"} if origin.startswith("added") else {"s": "kept\n", "a": self.text(one), "b": self.text(other)}
            new_base = {"added and taken": {**base, "a": self.text(one), "b": self.text(other)},
                        "added and taken with the block": dict(old)}.get(origin, base)
            # A new name is in GitHub's list only for a file that the new base has.
            moves = [] if origin == "added" else rng.choice([[], ["b"], ["a", "b"]])
            new = {"s": "kept\n", **{("dir/" + p if p in moves else p): with_block(*v) for p, v in after.items()}}
            differ = sum(ppr.line_changes(ppr.text_lines(with_block(*before[p])), ppr.text_lines(with_block(*after[p])))
                         for p in before)
            exchanged = with_block(*after["a"]) == with_block(*before["b"]) != with_block(*before["a"])
            seen[origin, len(moves), exchanged] += 1
            for kind in self.BASES:
                count = self.count((base, old, new_base, new), kind, renames=((), [(p, "dir/" + p) for p in moves], ()))
                about = f"case {i}: {origin}, {kind}, new names {moves}, {before} to {after}"
                self.assertIn(count, (differ,) if kind == "complete" else (differ, None), about)
        # Each origin has cases with no, one and two new names (not "added"), and cases where a file has
        # the text that the other one had.
        self.assertEqual(len({k[0] for k in seen if k[2]}), 4)
        self.assertEqual(len({k[:2] for k in seen}), 10)

    def test_a_removed_file_that_the_base_branch_changed_counts_the_lines_that_go_with_it(self):
        f = [f"l {i}" for i in range(100)]
        more = self.text(f[:50] + [f"new {i}" for i in range(30)] + f[50:])
        gone = ({"t": self.text(f), "s": "s\n"}, {"s": "s\n"})
        for kind in self.BASES:
            # The change removes a file. The base branch adds 30 lines to it, and the author keeps the
            # removal: those 30 lines go too, and no reviewer saw them go.
            self.assertEqual(self.count((*gone, {"t": more, "s": "s\n"}, {"s": "s\n"}), kind), 30, kind)
            # The base branch did not change the file, or only removed lines from it.
            self.assertEqual(self.count((*gone, {"t": self.text(f), "s": "s\n"}, {"s": "s\n"}), kind), 0, kind)
            self.assertEqual(self.count((*gone, {"t": self.text(f[:60]), "s": "s\n"}, {"s": "s\n"}), kind), 0, kind)
            # The base branch removed the file too. Only a complete list of its changes says that it did
            # not rename the file.
            self.assertEqual(self.count((*gone, {"s": "s\n", "u": "u\n"}, {"s": "s\n", "u": "u\n"}), kind),
                             0 if kind == "complete" else None, kind)
            # The author brings the file back as the base branch has it: the 100 lines that the old
            # version removed.
            self.assertEqual(self.count((*gone, {"t": more, "s": "s\n"}, {"t": more, "s": "s\n"}), kind), 100, kind)

    def test_a_file_that_moves_to_the_path_of_a_removed_file_is_not_that_file(self):
        f, g = [f"l {i}" for i in range(100)], [f"g {i}" for i in range(100)]
        # The change removes `t`. The base branch adds the same line to `t` and to `g`.
        old = ({"t": self.text(f), "g": self.text(g), "s": "s\n"}, {"g": self.text(g), "s": "s\n"})
        new_base = {"t": self.text(["header"] + f), "g": self.text(["header"] + g), "s": "s\n"}
        for kind in self.BASES:
            # A rebase alone: the new line of `t` goes with the file.
            self.assertEqual(self.count((*old, new_base, {"g": new_base["g"], "s": "s\n"}), kind), 1, kind)
            # The author also moves `g` to the path of `t`: a move adds no line to that.
            self.assertEqual(self.count((*old, new_base, {"t": new_base["g"], "s": "s\n"}), kind), 1, kind)
            # A copy of `g` at the path of `t`: the 100 lines that `t` did not have.
            self.assertEqual(self.count((*old, new_base, {"t": new_base["g"], "g": new_base["g"], "s": "s\n"}), kind),
                             100, kind)

    def test_a_renamed_file_and_its_copy_are_compared_at_their_paths(self):
        block, one = self.BLOCK, self.BELOW

        def with_block(at):
            return self.text(one[:at] + block + one[at:])

        # The change renames `source` to `a` and adds `b`: the same file with the block at another place.
        # The new version has the text of `b` in `a` and the text of `a` in `b`, so GitHub lists `b` as
        # the renamed file there. A block moved in each file, or the two exchanged their names: the two
        # paths are in both versions, so each file is compared with the file at its path.
        a, b = with_block(50), with_block(350)
        old = ({"source": a, "s": "s\n"}, {"a": a, "b": b, "s": "s\n"}, {"source": a, "s": "s\n"})
        for kind in self.BASES:
            listed = ([("source", "a")], [("source", "b")], ())
            self.assertEqual(self.count((*old, {"a": b, "b": a, "s": "s\n"}), kind, renames=listed), 1000, kind)
            self.assertEqual(self.count((*old, {"a": b + "one more\n", "b": a, "s": "s\n"}), kind, renames=listed),
                             1001, kind)
            # No change by the author.
            self.assertEqual(self.count((*old, {"a": a, "b": b, "s": "s\n"}), kind,
                                        renames=([("source", "a")], [("source", "a")], ())), 0, kind)

    def test_renamed_files_that_exchange_their_texts_next_to_copies_count_by_path(self):
        block, one = self.BLOCK, self.BELOW
        a, b = (self.text(one[:at] + block + one[at:]) for at in (50, 350))
        # The change renames two files that are almost the same and adds an equal copy of each. The new
        # version has the texts of the two renamed files exchanged, and GitHub lists each under the
        # name of the other one. A block moved in each of the two: the copies do not change that.
        old = ({"s": a, "t": b}, {"a": a, "b": b, "c": a, "d": b}, {"s": a, "t": b})
        listed = ([("s", "a"), ("t", "b")], [("s", "b"), ("t", "a")], ())
        self.assertEqual(self.count((*old, {"a": b, "b": a, "c": a, "d": b}), renames=listed), 1000)
        self.assertEqual(self.count((*old, {"a": b + "one more\n", "b": a, "c": a, "d": b}), renames=listed), 1001)
        # GitHub does not give the file versions. One path then has two different files of the base
        # in the two lists, and nothing says how much the two differ: no count.
        for kind in self.BASES:
            self.assertIsNone(self.count((*old, {"a": b, "b": a, "c": a, "d": b}), kind, renames=listed,
                                         lookup=False), kind)

    def test_a_rebase_alone_counts_no_line_when_the_list_names_the_copy(self):
        was = [f"x {i}" for i in range(300)]
        onto = was[:100] + [f"base {i}" for i in range(100, 220)] + was[220:]
        v1, v2, edit = self.text(was), self.text(onto), "# edit\n"
        # The change renames a file to `a`, adds one line to it, and adds a copy of the first text as
        # `b`. The base branch changes 120 lines of the file. GitHub lists the copy as the renamed file
        # in the old version: it is the nearer one. A rebase gives the lines of the base branch to `a`,
        # the file that Git renamed, and GitHub lists `a` in the new version.
        old = ({"src": v1}, {"a": edit + v1, "b": v1}, {"src": v2})
        listed = ([("src", "b")], [("src", "a")], ())
        self.assertEqual(self.count((*old, {"a": edit + v2, "b": v1}), renames=listed), 0)
        # One more line by the author counts, in either file, and nothing else.
        self.assertEqual(self.count((*old, {"a": edit + v2 + "one more\n", "b": v1}), renames=listed), 1)
        self.assertEqual(self.count((*old, {"a": edit + v2, "b": v1 + "one more\n"}), renames=listed), 1)
        # The author also gives the file another name.
        self.assertEqual(self.count((*old, {"dir/a": edit + v2, "b": v1}),
                                    renames=([("src", "b")], [("src", "dir/a")], ())), 0)
        # The same for two files of the base at a time.
        z1 = self.text([f"z {i}" for i in range(200)])
        z2 = z1 + "by the base\n"
        two = ({"src": v1, "lib": z1}, {"a": edit + v1, "b": v1, "la": edit + z1, "lb": z1}, {"src": v2, "lib": z2})
        listed = ([("src", "b"), ("lib", "lb")], [("src", "a"), ("lib", "la")], ())
        head = {"a": edit + v2, "b": v1, "la": edit + z2, "lb": z1}
        self.assertEqual(self.count((*two, head), renames=listed), 0)
        self.assertEqual(self.count((*two, {**head, "la": edit + z2 + "one more\n"}), renames=listed), 1)
        # The change renames two equal files, and the base branch changes one of them. The old list
        # names each as the other one, the new list does not: still a rebase alone.
        a, a2 = self.text(self.BELOW), self.text(self.more(self.BELOW))
        trees = ({"s": a, "t": a}, {"a": a, "b": a}, {"s": a2, "t": a}, {"a": a2, "b": a})
        self.assertEqual(self.count(trees, renames=([("t", "a"), ("s", "b")], [("s", "a"), ("t", "b")], ())), 0)

    def test_long_files_that_exchange_their_texts_count_in_full(self):
        lines = [f"line {i}" for i in range(6001)]                      # too long to compare line by line
        x, y = self.text(lines), self.text(lines[250:] + lines[:250])
        same = ({"s": x, "t": y}, {"a": x, "b": y}, {"s": x, "t": y})
        old_list = [("s", "a"), ("t", "b")]
        # The change renames two files. The new version has their texts exchanged. No list of GitHub has
        # the diff of one of these files with the other one, so all their lines count.
        listed = (old_list, [("s", "b"), ("t", "a")], ())
        self.assertEqual(self.count((*same, {"a": y, "b": x}), renames=listed), 4 * 6001)
        self.assertIsNone(self.count((*same, {"a": y, "b": x}), renames=listed, lookup=False))
        # No change by the author.
        self.assertEqual(self.count((*same, {"a": x, "b": y}), renames=(old_list, old_list, ())), 0)

    def test_an_empty_file_at_the_old_path_of_a_renamed_file_counts_no_line(self):
        v1 = self.text([f"x {i}" for i in range(300)])
        listed = ([("src", "a")], [("src", "b")], ())
        # The change renames a file to `a`. The new version has it as `b`, and a file with no line at
        # `a`: the file moved once more, and the file with no line is not that file.
        self.assertEqual(self.count(({"src": v1}, {"a": v1}, {"src": v1}, {"a": "", "b": v1}), renames=listed), 0)
        self.assertEqual(self.count(({"src": v1}, {"a": v1}, {"src": v1}, {"a": "other\n", "b": v1}),
                                    renames=listed), 1)

    def test_a_copy_that_exchanges_its_text_with_the_renamed_file_counts_by_path(self):
        text, one, block = self.text, self.BELOW, self.BLOCK
        a = [f"line {i}" for i in range(400)]
        # The change renames a file to `b` and adds `a`, the same file with a moved block. The base
        # branch adds 60 lines to the file. The new version has the two texts exchanged, and GitHub
        # lists `a` as the renamed file there. The two are in both versions: each is compared with itself.
        t = self.moved(a, 20, 170, 300)
        near, onto = self.moved(t, 30, 180, 320), self.more(t, 60)
        trees = ({"t": text(t)}, {"a": text(near), "b": text(t)}, {"t": text(onto)}, {"a": text(onto), "b": text(near)})
        self.assertEqual(self.count(trees, renames=([("t", "b")], [("t", "a")], ())), 2 * ppr.line_changes(near, onto))
        # The same next to another file that the change edits.
        other = ["first line, other"] + a[1:]
        t = self.moved(other, 20, 170, 300)
        near, onto, edited = self.moved(a, 30, 180, 320), self.more(t, 60), text(["# edit"] + a)
        trees = ({"s": text(a), "t": text(t)}, {"s": edited, "a": text(near), "b": text(t)},
                 {"s": text(a), "t": text(onto)}, {"s": edited, "a": text(onto), "b": text(near)})
        self.assertEqual(self.count(trees, renames=([("t", "b")], [("t", "a")], ())), 2 * ppr.line_changes(near, onto))
        # The renamed file and the file with the moved block exchange their texts under new names,
        # next to a copy that does not change: a block moved in each of the two, with each change of
        # the base branch.
        rng = random.Random(31)
        for i in range(120):
            by_base = rng.choice(["", "base added\n"])
            x, y = (text(one[:at] + block + one[at:]) for at in (rng.randrange(75), rng.randrange(325, 400)))
            trees = ({"src/a": text(one)}, {"pkg/a": x, "pkg/b": y, "pkg/c": x}, {"src/a": text(one) + by_base},
                     {"lib/a": y + by_base, "lib/b": x, "pkg/c": x})
            self.assertEqual(self.count(trees, renames=([("src/a", "pkg/a")], [("src/a", "lib/a")], ())), 1000, i)

    def test_files_that_exchange_their_whole_texts_under_new_names_are_renamed_files(self):
        a = [f"line {i}" for i in range(400)]
        x, y = self.text(a), self.text(self.moved(a, 20, 170, 300))
        # The new version has two files that are almost the same in another folder, each with the whole
        # text of the other one. No path is in both versions, and GitHub lists each text under its new
        # name: two renamed files. The same trees come from a block that moved in each file; the data
        # does not say which it was.
        trees = ({"s": x, "t": y}, {"s": x, "t": y, "x": "2\n"}, {"s": x, "t": y}, {"dir/s": y, "dir/t": x, "x": "2\n"})
        self.assertEqual(self.count(trees, renames=((), [("s", "dir/t"), ("t", "dir/s")], ())), 0)

    def test_two_files_do_not_give_the_changes_of_the_base_branch_to_one_file(self):
        text, a = self.text, [f"line {i}" for i in range(400)]
        long, short = self.more(a, 120, 200, "x"), self.more(a, 60, 200, "y")

        def base(s, t):
            return {"s": text(["#s"] + s), "t": text(["#t"] + t)}

        # The change renames two files with the same content and adds a copy. The base branch adds
        # lines to both files. The new version has the lines of one of them in the copy, and the
        # renamed files as they were: the lines of the other one went.
        old = {"dir/s": text(a), "dir/t": text(a), "a": text(a)}
        head = {**old, "a": text(long), "s": "", "t": ""}
        listed = ([("s", "dir/s"), ("t", "dir/t")], [], [])
        for new_base in (base(long, short), base(short, long)):         # the same count for either file
            self.assertEqual(self.count((base(a, a), old, new_base, head), renames=listed), 60)
        # The base branch adds the same lines to both files. The copy can have them from either file,
        # so it has them from neither: each file is compared with itself.
        self.assertEqual(self.count((base(a, a), old, base(long, long), head), renames=listed), 360)
        rebased = {"dir/s": text(long), "dir/t": text(long), "a": text(a), "s": "", "t": ""}
        self.assertEqual(self.count((base(a, a), old, base(long, long), rebased), renames=listed), 0)

    def test_equal_copies_have_the_changes_of_the_base_branch_where_the_new_version_has_them(self):
        text, a = self.text, [f"line {i}" for i in range(400)]
        near, other = self.moved(a, 20, 170, 300), [f"unrelated {i}" for i in range(400)]
        # The change renames `t` to `b` and adds `c`, an equal copy. It also renames `s`, a file that
        # is almost the same, and edits it. GitHub lists `c` as the file of `t` and `b` as the file of
        # `s`. The base branch adds 120 lines to `t`, and a rebase gives them to `b`.
        trees = ({"s": text(a), "t": text(near)}, {"a": text(["# edit"] + a), "b": text(near), "c": text(near)},
                 {"s": text(a), "t": text(self.more(near))},
                 {"a": text(["# edit"] + a + ["one more"]), "b": text(self.more(near)), "c": text(near)})
        self.assertEqual(self.count(trees, renames=([("t", "c"), ("s", "b")], [("t", "b"), ("s", "c")], ())), 1)
        # Two equal files of the base and four equal files in the change. The base branch adds the
        # same lines to both. The new version has them in two files that the old list does not name,
        # and one of the listed files under a new name.
        onto = text(self.more(other))
        base = {"s": text(a), "t": text(other), "u": text(other)}
        new_base = {"s": text(self.more(a)), "t": onto, "u": onto}
        old = {"a": text(a), "c": text(other), "d": text(other), "e": text(other), "f": text(other)}
        head = {"a": new_base["s"], "c": onto, "d": text(other), "dir/f": text(other), "e": onto}
        listed = ([("u", "e"), ("s", "a"), ("t", "f")], [("u", "c"), ("t", "e"), ("s", "a")], ())
        self.assertEqual(self.count((base, old, new_base, head), renames=listed), 0)
        # Three equal files in the change. The new version has the lines of the base branch in a file
        # that the old list does not name, and a moved block in a listed file.
        block_moved = self.moved(self.more(other), 40, 190, 330)
        old = {"a": text(a), "b": text(other), "c": text(other), "d": text(other)}
        head = {"a": new_base["s"], "b": onto, "c": text(other), "d": text(block_moved)}
        listed = ([("u", "d"), ("t", "c"), ("s", "a")], [("u", "b"), ("s", "a"), ("t", "d")], ())
        self.assertEqual(self.count((base, old, new_base, head), renames=listed),
                         ppr.line_changes(self.more(other), block_moved))

    def test_the_lines_of_a_removed_file_in_a_new_file_are_added_lines(self):
        f = [f"l {i}" for i in range(100)]
        added = [f"new {i}" for i in range(30)]
        gone = ({"t": self.text(f), "s": "s\n"}, {"s": "s\n"}, {"t": self.text(f[:50] + added + f[50:]), "s": "s\n"})
        for kind in self.BASES:
            # The change removes a file, and the base branch adds 30 lines to it. The author keeps the
            # removal and puts those 30 lines in a new file: 30 lines go with the removed file, and the
            # new file has 30 lines that no version of the change had.
            self.assertEqual(self.count((*gone, {"s": "s\n", "u": self.text(added)}), kind), 60, kind)
            self.assertEqual(self.count((*gone, {"s": "s\n", "u": self.text(added[:29] + ["other"])}), kind), 60, kind)
            # The author keeps the file with only the lines of the base branch: the removed file is
            # back, and no line of it is new.
            self.assertEqual(self.count((*gone, {"s": "s\n", "t": self.text(added)}), kind), 0, kind)

    def test_a_file_with_the_name_none_is_not_the_file_of_a_missing_path(self):
        doc = self.text([f"row {i}" for i in range(300)])
        # The base branch took the file that the change adds, with one more line: a rebase alone.
        for name in ("None", "other"):
            trees = ({name: "one\n"}, {name: "two\n", "a": doc}, {name: "one\n", "a": doc + "extra\n"},
                     {name: "two\n", "a": doc + "extra\n"})
            self.assertEqual(self.count(trees), 0, name)

    def test_a_copy_of_a_file_that_the_base_branch_took_counts_with_no_file_versions(self):
        x = self.text([f"x {i}" for i in range(300)])
        mine = x.replace("x 7\n", "x 7, by the change\n")
        renames = ([("f", "n")], [("f", "c")], ())
        # The change moves f to n and edits it. The base branch takes that file at n and keeps f. The new
        # version moves f to c with the same edit: n and c are the same file twice.
        copy = ({"f": x}, {"n": mine}, {"f": x, "n": mine}, {"n": mine, "c": mine})
        self.assertEqual(self.count(copy, renames=renames), 300)
        # GitHub does not give the file versions. The lists do not say that the new base has a file at n,
        # and they are the same as for a file that only moved once more: no count.
        for kind in self.BASES:
            self.assertIsNone(self.count(copy, kind, renames=renames, lookup=False), kind)
        # The base branch did not change n: the file only moved once more.
        once = ({"f": x}, {"n": mine}, {"f": x, "up": "u\n"}, {"up": "u\n", "c": mine})
        self.assertEqual(self.count(once, renames=renames), 0)
        self.assertEqual(self.count(once, renames=renames, lookup=False), 0)

    def test_a_rebase_alone_of_many_files_counts_no_line_with_each_list_of_the_base(self):
        files = {f"f{i}.py": self.text([f"{i} line {j}" for j in range(40)]) for i in range(250)}
        edited = {path: text.replace(" line 7\n", " line 7, by the change\n") for path, text in files.items()}
        for base in self.BASES:
            github = []
            self.assertEqual(self.count((files, edited, {**files, "up": "u\n"}, {**edited, "up": "u\n"}), base,
                                        github=github), 0, base)
            self.assertLessEqual(len(self.object_queries(github[0])), 1 + 250 * 4 // ppr.OBJECTS_PER_QUERY)

    def test_files_that_exchanged_their_place_and_cannot_be_read_count_in_full(self):
        lib = self.text([f"lib {i}" for i in range(300)])
        # The change moves a file. The new version keeps the file and has the copy: 300 lines are back.
        trees = ({"lib.py": lib}, {"pkg/lib.py": lib}, {"lib.py": lib}, {"lib.py": lib, "pkg/lib.py": lib})
        moved = ([("lib.py", "pkg/lib.py")], (), ())
        self.assertEqual(self.count(trees, renames=moved), 300)
        for limit, value in (("FILE_SIZE_LIMIT", 50), ("CONTENT_FILE_LIMIT", 0)):
            with mock.patch.object(ppr, limit, value):
                self.assertEqual(self.count(trees, renames=moved), 300, limit)

    def test_unknown_base_renames_give_no_count_for_a_file_that_left_its_path(self):
        gh, many = self.gh, self.MANY
        count = lambda: ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)
        # The list of what the base branch changed is cut off. Each file of the change is in both versions.
        below = self.BELOW[:300] + ["base added"] + self.BELOW[300:]
        self.rebase(self.old[:302] + ["base added"] + self.old[302:], below)
        gh.compare[(BASE1, BASE2)] = many
        self.assertEqual(count(), 0)
        # The base branch renamed a file that the change edits: the two names cannot be paired.
        lib = [f"lib {i}" for i in range(300)]
        edited = self.text(lib[:5] + [f"new {i}" for i in range(250)] + lib[5:])
        gh.put(BASE1, {"old/lib.py": self.text(lib)})
        gh.put(SHA, {"old/lib.py": edited})
        gh.comparison(BASE1, SHA)
        self.rebase(self.old, base={"new/lib.py": self.text(lib)}, head={"new/lib.py": edited},
                    base_renames=[("old/lib.py", "new/lib.py")])
        self.assertEqual(count(), 0)
        gh.compare[(BASE1, BASE2)] = many
        self.assertIsNone(count())

    def test_a_file_that_is_back_is_not_lost_when_base_renames_are_unknown(self):
        gh = self.gh
        lib = self.text([f"lib {i}" for i in range(300)])
        count = lambda: ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)
        # The first version removes a file. The base branch renames it, and the second version keeps it.
        gh.put(BASE1, {"old/lib.py": lib})
        gh.put(SHA, {"old/lib.py": None})
        gh.comparison(BASE1, SHA)
        self.assertEqual(self.rebase(self.old, base={"new/lib.py": lib},
                                     base_renames=[("old/lib.py", "new/lib.py")]), 300)
        # The list of what the base branch changed is cut off: the file cannot be followed to the new base.
        gh.compare[(BASE1, BASE2)] = self.MANY
        self.assertIsNone(count())
        # A file that is still at its path in the new base is followed without that list. The first
        # version adds a line to src/same.py and the second one does not.
        gh.put(BASE1, {"old/lib.py": None})
        gh.put(SHA, {"old/lib.py": None})
        gh.comparison(BASE1, SHA)
        self.rebase(self.old, head={"src/same.py": "one\n"})
        gh.compare[(BASE1, BASE2)] = self.MANY
        self.assertEqual(count(), 1)

    def test_an_added_file_that_the_new_base_has_counts_only_what_differs(self):
        gh = self.gh
        first = [f"page {i}" for i in range(132)]
        final = first[:40] + ["page 40, changed"] + first[41:] + ["one more"]
        gh.put(SHA, {"web/page.html": self.text(final)})               # the change adds the file, in two commits
        gh.comparison(BASE1, SHA)
        # The base branch took the first commit, and the file is the same at both heads. Only the line
        # of the base that the second commit replaces counts.
        self.assertEqual(self.rebase(self.old, base={"web/page.html": self.text(first)},
                                     head={"web/page.html": self.text(final)}), 1)
        # The base branch took the whole file.
        self.assertEqual(self.rebase(self.old, base={"web/page.html": self.text(final)}), 0)
        # The base branch added another file at that path, and the new version dropped its lines.
        other = self.text([f"other {i}" for i in range(50)])
        self.assertEqual(self.rebase(self.old, base={"web/page.html": other},
                                     head={"web/page.html": self.text(final)}), 50)

    def test_a_base_rename_that_github_does_not_report_gives_no_count(self):
        gh = self.gh
        lib = self.text([f"lib {i}" for i in range(300)])
        gh.put(BASE1, {"old/lib.py": lib})
        gh.put(SHA, {"old/lib.py": None})                               # the first version removes the file
        gh.comparison(BASE1, SHA)
        # The base branch moved the file, and GitHub lists a removed file and an added file. The second
        # version keeps the added one: it can be the removed file under another name.
        self.assertIsNone(self.rebase(self.old, base={"new/lib.py": lib}))
        # The base branch removed the file and added no file with its content: the removal is in the base.
        self.assertEqual(self.rebase(self.old, base={"new/lib.py": None}), 0)

    def test_a_base_change_that_the_new_version_dropped_counts(self):
        # The new base added a line to the file. The new version has the file as it was before the rebase.
        below = self.BELOW[:300] + ["base added"] + self.BELOW[300:]
        self.assertEqual(self.rebase(self.old, below), 1)

    def test_lines_are_counted_as_git_counts_them(self):
        self.assertEqual([ppr.text_lines(t) for t in ("", "a\n", "a\nb", "a\n\nb\n")],
                         [[], ["a\n"], ["a\n", "b"], ["a\n", "\n", "b\n"]])
        # An amended commit adds a file of 200 lines, and takes the line end from the last line of another.
        self.assertEqual(self.rebase(self.old, head={"notes.md": "note\n" * 200}), 200)
        self.gh.put(SHA2, {"notes.md": None})
        self.assertEqual(self.rebase(self.old, head={"src/same.py": "one\ntwo"}), 2)

    def test_the_change_starts_at_the_merge_base(self):
        # The base that a round records is the tip of the base branch. The change can start below it.
        gh, start = self.gh, "9" * 40
        gh.put(start, {"src/app.py": self.text(self.BELOW + ["base added"]), "src/same.py": "one\n"})
        gh.put(BASE2, {"src/app.py": self.text(["tip only"] + self.BELOW + ["base added"]), "src/same.py": "one\n"})
        gh.put(SHA2, {"src/app.py": self.text(self.old + ["base added"]), "src/same.py": "one\ntwo\n"})
        gh.comparison(BASE2, SHA2, merge_base=start)
        gh.comparison(BASE1, start)
        self.assertEqual(ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2), 0)

    def test_a_file_that_cannot_be_compared_counts_both_diffs_in_full(self):
        below = self.BELOW[:300] + ["base added"] + self.BELOW[300:]
        rebased = self.old[:302] + ["base added"] + self.old[302:]
        self.assertEqual(self.rebase(rebased, below), 0)
        both = 2 * (3 + 1)                                              # each diff: 3 lines added, 1 removed
        for limit, value in (("FILE_SIZE_LIMIT", 50), ("LINE_PAIR_LIMIT", 10), ("CONTENT_FILE_LIMIT", 0)):
            with mock.patch.object(ppr, limit, value):
                self.assertEqual(self.rebase(rebased, below), both, limit)
        self.gh.refuse_objects = True                                   # GitHub does not give the file versions
        self.assertEqual(self.rebase(rebased, below), both)
        self.gh.refuse_objects = False
        # A binary file, and an entry that is not a file of the repository (a submodule).
        self.gh.put(SHA, {"logo.png": "\0one\n"})
        self.gh.comparison(BASE1, SHA)
        self.assertEqual(self.rebase(rebased, below, head={"logo.png": "\0two\n"}), 2)
        entry = next(f for f in self.gh.compare[(BASE2, SHA2)]["files"] if f["filename"] == "src/app.py")
        entry["sha"] = "f" * 40
        self.assertEqual(ppr.changed_lines(self.gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2), both + 2)

    def test_replay(self):
        base = list("abcdef")
        for old, onto, want in (("abXcdef", "abcdeYf", "abXcdeYf"),     # each changed another place
                                ("abXcdef", "abXcdef", "abXcdef"),      # both made the same change
                                ("abXcdef", "abYcdef", "abXYcdef"),     # the same place, differently: both
                                ("abcdef", "af", "af"),                 # only the base changed
                                ("af", "abcdef", "af"),                 # only the change did
                                ("aXf", "abYdef", "aXYf"),              # the base changed a line that the change removed
                                ("", "abcdefg", "g")):                  # the base added a line to what the change removed
            self.assertEqual("".join(ppr.replayed(base, list(old), list(onto))), want, (old, onto))
        self.assertEqual(ppr.replayed([], list("ab"), []), list("ab"))
        self.assertEqual(ppr.line_changes(list("abc"), list("cab")), 2)

    def test_without_a_known_base_everything_counts(self):
        self.gh.issue_comments.clear()
        for r in self.gh.reviews:                                       # a card from before the base marker
            r["body"] = re.sub(r"\n<!-- crossfire:base:[0-9a-f]+ -->", "", r["body"])
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed 3400 changed lines"):
            self.approve()

    def test_a_cut_off_file_list_gives_no_count(self):
        many = [{"filename": f"f{i}.py", "sha": f"s{i}", "additions": 1, "deletions": 0, "patch": "@@ -0,0 +1 @@\n+x"}
                for i in range(ppr.COMPARE_FILE_LIMIT)]
        self.gh.compare[(BASE2, SHA2)] = {"status": "ahead", "files": many}
        self.assertIsNone(ppr.changed_lines(self.gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2))
        self.gh.compare[(SHA2, SHA3)] = {"status": "ahead", "files": many}        # no rewritten history
        self.assertIsNone(ppr.changed_lines(self.gh, "/repos/o/r", SHA2, SHA3))
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed an unknown number of changed lines"):
            self.approve()

    def test_a_linear_history_counts_as_before(self):
        self.gh.compare[(SHA, SHA2)] = {"status": "ahead", "files": [
            {"filename": "src/app.py", "additions": 30, "deletions": 4}]}
        self.assertEqual(ppr.changed_lines(self.gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2), 34)


def renames_as_git_finds_them(old, new):
    """The renames between two trees (path to text), close to what Git reports: a removed file and an
    added file with the same content first, then the two that have most lines in common, if that is at
    least half of the lines of the larger one. Git measures what two files share in bytes; lines stand
    in for that here, so the lists of the random checks are like Git's and not always the same."""
    gone, came = [p for p in sorted(old) if p not in new], [p for p in sorted(new) if p not in old]
    close = []
    for s in gone:
        for d in came:
            a, b = ppr.text_lines(old[s]), ppr.text_lines(new[d])
            shared = sum((collections.Counter(a) & collections.Counter(b)).values())
            if 2 * shared >= max(len(a), len(b)):
                close.append((old[s] != new[d], -shared, s, d))
    out = []
    for _, _, s, d in sorted(close):
        if s in gone and d in came:
            out.append((s, d))
            gone.remove(s)
            came.remove(d)
    return out


def lines_apart(one, other):
    """The lines that a diff of two lists of lines removes and adds."""
    ops = difflib.SequenceMatcher(None, one, other, autojunk=False).get_opcodes()
    return sum((i2 - i1) + (j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")


def almost_the_same(one, other):
    """Two lists of lines have at least half of the lines of the shorter one in common."""
    shared = sum((collections.Counter(one) & collections.Counter(other)).values())
    return 2 * shared >= min(len(one), len(other))


class TestRewrittenHistoryAtRandom(unittest.TestCase):
    """Random changes on a base branch that moved. The change and the base branch edit, rename and remove
    files. The author then edits, renames, removes, copies and brings back files in the new version. The
    count is never below the number of lines by which the new version differs from the rebase alone."""

    STEPS = ["edit", "remove", "add", "copy", "bring back", "rename", "rename and edit", "rename an added file",
             "remove an added file", "copy becomes rename", "rename becomes removal", "rename becomes copy",
             "rename to another name", "rename undone", "other file at the old name"]
    RENAMES = {"rename", "rename an added file", "rename to another name", "rename undone"}

    def case(self, rng, steps, only=None):
        """One case: the trees (the old base, the old head, the new base, the rebase alone, the new
        head, each with the lines of its files), the renames that GitHub reports (by the old version,
        the new version and the base branch), the lines by which the new version differs from the
        rebase alone, the lines that the replay keeps from the base branch, and the steps of the
        author. `only`: the steps to choose from. The step "move any file" keeps no record of the
        renames: it is for lists that are made as Git makes them."""
        names = [f"f{i}.py" for i in range(6)]
        base = {n: [f"{n} line {j}" for j in range(30)] for n in names}
        # The change: what it does to each file of the base, and the files that it adds.
        fate = {n: rng.choice(["same", "same", "edit", "rename", "rename and edit", "remove"]) for n in names}
        added = {}
        for i in range(rng.randint(0, 2)):
            copy = list(base[rng.choice(names)])
            added[f"new{i}.py"] = copy if rng.random() < 0.5 else [f"new{i} line {j}" for j in range(25)]

        def change(tree, moved):
            """The change on a tree of the base branch. `moved`: where the base branch put a file."""
            out, renames = {p: list(c) for p, c in tree.items()}, []
            for n in names:
                p = moved.get(n, n)
                if p not in out:
                    continue
                if "edit" in fate[n]:
                    out[p][3] = "by the change"
                if "rename" in fate[n]:
                    out["r_" + n] = out.pop(p)
                    renames.append((p, "r_" + n))
                if fate[n] == "remove":
                    del out[p]
            out.update({p: list(c) for p, c in added.items()})
            return out, renames

        old_head, old_renames = change(base, {})
        # The base branch: it edits a file away from the change's line or renames it. It removes only a
        # file that the change left alone.
        new_base, base_renames = {p: list(c) for p, c in base.items()}, []
        for n in names:
            op = rng.choice(["same", "same", "edit", "rename", "remove"])
            if op == "edit":
                new_base[n].insert(20, "by the base")
            elif op == "rename":
                new_base["b_" + n] = new_base.pop(n)
                base_renames.append((n, "b_" + n))
            elif op == "remove" and fate[n] == "same":
                del new_base[n]
        if rng.random() < 0.3:
            new_base["upstream.py"] = ["up"] * 10
        # The base branch can take a file that the change adds: all of it, or an earlier version.
        took = {p: rng.choice(["no", "no", "all", "earlier"]) for p in added}
        for p, how in took.items():
            if how != "no":
                new_base[p] = list(added[p]) if how == "all" else ["an earlier line"] + added[p][1:]
        rebased, renames = change(new_base, dict(base_renames))
        head = {p: list(c) for p, c in rebased.items()}

        # The author's steps. `renames` is what GitHub reports as renamed between the new base and head.
        done = []
        for uid in range(1, steps + 1):
            step = rng.choice(only or self.STEPS)
            files, sources = sorted(head), {s for s, _ in renames}
            own = [p for p in sorted(added) if p in head and took[p] == "no"]
            as_base = [p for p in files if p not in sources and head[p] == new_base.get(p)]
            gone = [p for p in (dict(base_renames).get(n, n) for n in names if fate[n] == "remove")
                    if p in new_base and p not in head]
            if step == "edit" and files:
                head[rng.choice(files)].append(f"by the author {uid}")
            elif step == "remove" and files:
                p = rng.choice(files)
                del head[p]
                renames = [(s, d) for s, d in renames if d != p]
            elif step == "move any file" and files:
                # To a new name, or to a path that one of the trees has and that is free.
                p = rng.choice(files)
                free = sorted({n for tree in (base, old_head, new_base, rebased) for n in tree} - set(head))
                to = rng.choice(free) if free and rng.random() < 0.5 else f"moved{uid}_{p}"
                head[to] = head.pop(p)
            elif step == "add":
                head[f"author{uid}.py"] = [f"author {uid} line {j}" for j in range(12)]
            elif step == "copy" and files:
                head[f"copy{uid}.py"] = list(head[rng.choice(files)])
            elif step == "bring back" and gone:
                head[gone[0]] = list(new_base[gone[0]])
            elif step in ("rename", "rename and edit") and as_base:
                p = rng.choice(as_base)
                head[f"a{uid}_{p}"] = head.pop(p) + ([f"by the author {uid}"] if "edit" in step else [])
                renames.append((p, f"a{uid}_{p}"))
            elif step == "rename an added file" and own:
                p = rng.choice(own)
                # To a new name, or to a path of the old base that the base branch or the change freed.
                freed = [n for n in names if n not in head]
                to = rng.choice(freed) if freed and rng.random() < 0.5 else f"moved{uid}_{p}"
                head[to] = head.pop(p)
                renames = [(s, to if d == p else d) for s, d in renames if s != to]
            elif step == "remove an added file" and own:
                p = rng.choice(own)
                del head[p]
                renames = [(s, d) for s, d in renames if d != p]
            elif step == "copy becomes rename":
                # A file that the change adds has the content of a file of the base: that file goes.
                pair = next(((q, p) for p in own for q in as_base
                             if head[q] == head[p] and p not in {d for _, d in renames}), None)
                if pair is None:
                    continue
                del head[pair[0]]
                renames.append(pair)
            elif step.startswith(("rename ", "other file")) and renames:
                s, d = rng.choice(renames)
                renames.remove((s, d))
                if step == "rename becomes removal":
                    del head[d]
                elif step == "rename becomes copy":
                    head[s] = list(new_base[s])
                elif step == "rename to another name":
                    head[f"z{uid}_{s}"] = head.pop(d)
                    renames.append((s, f"z{uid}_{s}"))
                elif step == "rename undone":
                    head[s] = head.pop(d)
                else:                                                   # also a rename step with no file to act on
                    head[s] = [f"other {uid} line {j}" for j in range(20)]
                    step = "other file at the old name"
            else:
                continue
            done.append(step)

        # A rename moves no line, so the lines of all files together are compared.
        was, now = (collections.Counter(line for c in tree.values() for line in c) for tree in (rebased, head))
        differ = sum(((was - now) + (now - was)).values())
        # The replay keeps a line of the base branch that the change does not have: the new line in a
        # file that the change removes, and the line of an earlier version that the change replaced. A
        # rebase alone counts these lines. When the author brings such a file back, the line was there
        # already and does not count.
        kept = (sum(fate[n] == "remove" and new_base.get(n) not in (None, base[n]) for n in names)
                + sum(how == "earlier" for how in took.values()))
        return (base, old_head, new_base, rebased, head), (old_renames, renames, base_renames), differ, kept, done

    @staticmethod
    def counts(trees, renames=None):
        """The count for four trees (the old base, the old head, the new base, the new head) with a
        complete list of the base's changes, and with a list that is cut off. `renames`: by the old
        version, the new version and the base branch; None: as Git finds them."""
        base, old_head, new_base, head = ({p: "\n".join(c) + "\n" for p, c in tree.items()} for tree in trees)
        if renames is None:
            renames = [renames_as_git_finds_them(*pair) for pair in ((base, old_head), (new_base, head),
                                                                     (base, new_base))]
        gh = FakeGitHub()
        for commit, tree in ((BASE1, base), (SHA, old_head), (BASE2, new_base), (SHA2, head)):
            gh.put(commit, tree)
        gh.comparison(BASE1, SHA, renames=renames[0])
        gh.comparison(BASE2, SHA2, renames=renames[1])
        gh.comparison(BASE1, BASE2, renames=renames[2])
        gh.compare[(SHA, SHA2)] = {"status": "diverged", "files": []}
        count = ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)
        gh.compare[(BASE1, BASE2)]["files"] = [{"filename": f"other{i}.py", "status": "modified"}
                                               for i in range(ppr.COMPARE_FILE_LIMIT)]
        return count, ppr.changed_lines(gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2)

    def test_the_rename_helper_of_these_tests_counts_lines_as_the_command_does(self):
        # The line end of the last line is no line: two files with no line in common are no renamed file.
        self.assertEqual(renames_as_git_finds_them({"f": "one\n"}, {"g": "two\n"}), [])
        # Git gives these two as a renamed file (66% the same), and not the two files before them.
        self.assertEqual(renames_as_git_finds_them({"f": "one\ntwo\nsix\n"}, {"g": "one\ntwo\nten\n"}), [("f", "g")])
        self.assertEqual(renames_as_git_finds_them({"f": "one\n", "h": "x\n"}, {"g": "one\n", "h": "x\n"}), [("f", "g")])

    def test_the_count_is_never_below_what_the_author_changed(self):
        # The renames are as the steps made them, and then as Git finds them: a file that the change
        # copies and removes is then a renamed file.
        for seed, cases, as_git in ((20, 3000, False), (22, 2000, True)):
            rng = random.Random(seed)
            counted = 0
            for i in range(cases):
                trees, renames, differ, kept, done = self.case(rng, rng.randint(0, 3))
                count, cut_off = self.counts(trees[:3] + trees[4:], None if as_git else renames)
                about = f"case {i}: {done}, renames as Git finds them: {as_git}"
                self.assertIsNotNone(count, about)                      # a complete list always gives a count
                self.assertGreaterEqual(count + kept, differ, about)
                self.assertTrue(count or not differ, about)
                if not as_git and (not done or set(done) <= self.RENAMES):
                    self.assertLessEqual(count, kept, about)            # a rebase alone, and renames alone
                # A list that is cut off gives the same count, or no count.
                self.assertIn(cut_off, (count, None), about)
                counted += cut_off is not None
            self.assertGreater(counted, cases // 3)

    def test_files_that_only_move_count_no_line(self):
        rng, strict = random.Random(23), 0
        for i in range(1500):
            trees, _, _, _, done = self.case(rng, rng.randint(1, 3), only=["move any file"])
            alone, _ = self.counts(trees[:4])
            # One exception: two files of the new head are almost the same. By the files alone, one of
            # them at the path of the other one is the same as a change in that file. So the two can be
            # compared with each other: twice the lines by which they differ.
            texts = sorted({tuple(c) for c in trees[4].values()})
            near = sum(2 * lines_apart(one, other) for one, other in itertools.combinations(texts, 2)
                       if almost_the_same(one, other))
            strict += not near
            for n in self.counts(trees[:3] + trees[4:]):
                if n is not None:
                    self.assertLessEqual(n, alone + near, f"case {i}: {len(done)} moves")
        self.assertGreater(strict, 1000)

    def test_a_copy_next_to_a_renamed_file_counts_what_the_author_changed(self):
        # The change renames a file and adds a copy of it, and the base branch changes 120 of its 300
        # lines. GitHub lists one of the two as the renamed file.
        was = [f"x {i}" for i in range(300)]
        onto = was[:100] + [f"base {i}" for i in range(100, 220)] + was[220:]
        edited = onto[:5] + ["x 5, by the author"] + onto[6:]
        other = [f"y {i}" for i in range(50)]

        def text(tree):
            return {p: "\n".join(c) + "\n" for p, c in tree.items()}

        for copies in (0, 2):                                           # more copies that no version changes
            more = {f"copy{i}.py": was for i in range(copies)}
            trees = [{"f5.py": was, "f0.py": other}, {"f0.py": other, "r_f5.py": was, "new0.py": was, **more},
                     {"f5.py": onto, "f0.py": other}]
            heads = ({"f0.py": other, "r_f5.py": onto, "new0.py": was, **more},     # a rebase alone
                     {"f5.py": other, "r_f5.py": onto, "new0.py": was, **more},     # and the other file moves to the free path
                     {"f5.py": other, "r_f5.py": edited, "new0.py": was, **more})   # and the author changes one line

            def counts(listed):
                return [self.counts(trees + [head], [[("f5.py", listed)],
                                                     renames_as_git_finds_them(text(trees[2]), text(head)), []])
                        for head in heads]

            # It lists the file that the change renamed. The replay has the lines of the base branch there.
            self.assertEqual(counts("r_f5.py"), [(0, 0), (0, 0), (2, 2)], copies)
            # It lists the copy. The two have the same content in the old version, so the list could
            # name either of them, and a rebase can give the lines of the base branch to either of
            # them. The new head has them in the renamed file, as a rebase gives them, and the copy as
            # it was: the renamed file took them.
            self.assertEqual(counts("new0.py"), [(0, 0), (0, 0), (2, 2)], copies)

    NEAR_STEPS = ["none", "none", "exchange", "exchange", "exchange into dir", "block in one", "one line",
                  "rename one", "empty at old path", "exchange and one line"]

    def near_copies(self, rng, added):
        """One case with copies and files that are almost the same: the trees (the old base, the old
        head, the new base, the new head, each with the lines of its files), the renames close to what
        Git reports, the lines that the author changed by path, the step of the author, the two files
        that exchange their texts, the rebase alone, and the rebase alone if the base branch's lines
        went to the files that the old list names. `added`: the number of lines that the base branch
        adds to a file. The base has one to three files. The change keeps or renames each, and can add
        an equal copy or a file that is almost the same. A rebase gives the base branch's lines to the
        file that the change renamed, also when the list names a copy that is nearer to the base."""
        block = 150
        a = [f"line {i}" for i in range(400)]
        a1 = ["first line, other"] + a[1:]
        unrelated = [f"unrelated {i}" for i in range(400)]

        def moved(lines, start=20, to=300):
            return lines[:start] + lines[start + block:to] + lines[start:start + block] + lines[to:]

        def by_base(lines):
            return lines[:-50] + [f"base added {i}" for i in range(added)] + lines[-50:]

        def shared(one, other):
            return sum((collections.Counter(one) & collections.Counter(other)).values())

        def renames(old, new):
            gone, came = [p for p in old if p not in new], [p for p in new if p not in old]
            close = []
            for s in gone:
                for d in came:
                    if old[s] and new[d] and 2 * shared(old[s], new[d]) >= max(len(old[s]), len(new[d])):
                        close.append((old[s] != new[d], -shared(old[s], new[d]), rng.random(), s, d))
            out = []
            for *_, s, d in sorted(close):
                if s in gone and d in came:
                    out.append((s, d))
                    gone.remove(s)
                    came.remove(d)
            return out

        texts = {"A": a, "B": moved(a), "A1": a1, "B1": moved(a1), "U": unrelated}
        names = ["s", "t"][:rng.choice([1, 2, 2])]
        kinds = rng.choice([["A", "B"], ["A", "B1"], ["A", "A"], ["A", "U"], ["A1", "B"]])
        base = {n: list(texts[k]) for n, k in zip(names, kinds)}
        if rng.random() < 0.3:
            base["u"] = list(unrelated)
        old, origin, fresh = {}, {}, iter("abcdefgh")
        for s in list(base):
            act = rng.choice(["keep", "rename", "rename+copy", "keep+copy", "rename+near", "keep+near"])
            path = s if act.startswith("keep") else next(fresh)
            old[path], origin[path] = list(base[s]), s
            if act.endswith("+copy"):
                old[next(fresh)] = list(base[s])
            if act.endswith("+near"):
                old[next(fresh)] = moved(base[s], 30, 320) if rng.random() < 0.5 else ["# near"] + base[s]
        if rng.random() < 0.35:                                         # the change edits one line of a file
            p = rng.choice(sorted(old))
            old[p] = ["# edit"] + old[p]
        new_base = {p: (by_base(c) if rng.random() < 0.5 else list(c)) for p, c in base.items()}

        def rebased(origin):
            return {p: ppr.replayed(base[origin[p]], c, new_base[origin[p]])
                    if origin.get(p) and new_base[origin[p]] != base[origin[p]] else list(c) for p, c in old.items()}

        alone = rebased(origin)
        head, by_path, pair = {p: list(c) for p, c in alone.items()}, 0, None
        paths = sorted(old)
        near = [(p, q) for i, p in enumerate(paths) for q in paths[i + 1:]
                if alone[p] != alone[q] and 0 < 2 * shared(alone[p], alone[q]) >= min(len(alone[p]), len(alone[q]))]
        step = rng.choice(self.NEAR_STEPS)
        if step.startswith("exchange") and not near:
            step = "none"
        if step.startswith("exchange"):
            p, q = pair = rng.choice(near)
            head[p], head[q] = alone[q], alone[p]
            by_path = 2 * ppr.line_changes(alone[p], alone[q])
            if step == "exchange into dir":
                for x in (p, q):
                    head["dir/" + x] = head.pop(x)
            if step == "exchange and one line":
                head[p] = head[p] + ["one more"]
                by_path = ppr.line_changes(alone[p], head[p]) + ppr.line_changes(alone[q], head[q])
        elif step == "block in one":
            p = rng.choice(paths)
            head[p] = moved(alone[p], 40, 330)
            by_path = ppr.line_changes(alone[p], head[p])
        elif step == "one line":
            p = rng.choice(paths)
            head[p] = alone[p] + ["one more"]
            by_path = 1
        elif step == "rename one":
            p = rng.choice(paths)
            head["dir/" + p] = head.pop(p)
        elif step == "empty at old path":
            p = rng.choice(paths)
            head["dir/" + p] = head.pop(p)
            head[p] = []
        lists = (renames(base, old), renames(new_base, head), ())
        named = {new: was for was, new in lists[0]}
        as_listed = rebased({p: named.get(p, p if p in base else None) for p in old})
        return (base, old, new_base, head), lists, by_path, step, pair, alone, as_listed

    def test_copies_and_files_that_are_almost_the_same_count_what_the_author_changed(self):
        def text(lines):
            return "\n".join(lines) + "\n" if lines else ""

        for seed, cases, added in ((1, 700, 60), (2, 700, 120)):       # below and above half of the limit
            rng, alone_cases, exchanges = random.Random(seed), 0, 0
            for i in range(cases):
                trees, lists, by_path, step, pair, alone, as_listed = self.near_copies(rng, added)
                count = TestRewrittenHistory.count(tuple({p: text(c) for p, c in tree.items()} for tree in trees),
                                                   renames=lists)
                about = f"seed {seed}, case {i}: {step}, the lists {lists[:2]}"
                if not step.startswith("exchange"):
                    # A rebase alone counts no line, whichever file the lists name. A file that only
                    # gets a new name counts no line. One more line or a moved block counts as it is.
                    self.assertEqual(count, by_path, about)
                    alone_cases += step == "none"
                elif step != "exchange into dir" and trees[1][pair[0]] != trees[1][pair[1]] and alone == as_listed:
                    # Two files exchange their texts at their paths. No assertion: for two files that
                    # are equal in the old version, when the old list names another file than the one
                    # that has the base branch's lines, and for whole texts under new names. There the
                    # same trees come from a rebase alone or from renamed files.
                    self.assertIsNotNone(count, about)
                    self.assertGreaterEqual(count, by_path, about)
                    exchanges += 1
            self.assertGreater(min(alone_cases, exchanges), cases // 8)

    def test_two_files_that_are_almost_the_same_and_exchange_paths_count_by_path(self):
        # The same two trees come from 120 changed lines in each of the two files, each at its own path.
        # The data does not say which it was, and a count that is too low lets a reviewer miss a review.
        one = [f"x {i}" for i in range(300)]
        other = one[:100] + [f"base {i}" for i in range(100, 220)] + one[220:]
        kept = {"k": ["k"]}
        self.assertEqual(self.counts([kept, {**kept, "f": one, "n": other}, kept, {**kept, "f": other, "n": one}]),
                         (480, 480))

    def test_files_that_cannot_be_read_do_not_lower_the_count(self):
        for limit, value in (("FILE_SIZE_LIMIT", 50), ("LINE_PAIR_LIMIT", 10), ("CONTENT_FILE_LIMIT", 2)):
            for seed, cases, as_git in ((21, 1000, False), (24, 400, True)):
                rng = random.Random(seed)
                for i in range(cases):
                    trees, renames, differ, kept, done = self.case(rng, rng.randint(0, 3))
                    with mock.patch.object(ppr, limit, value):
                        for n in self.counts(trees[:3] + trees[4:], None if as_git else renames):
                            if n is not None:
                                self.assertGreaterEqual(n + kept, differ, f"{limit}, case {i}: {done}, {as_git}")


class TestLocalLoop(Base):
    """Local mode has no PR cards: the review record carries the same loop rules."""

    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        self.records = Path(self.tmp.name) / "records"
        (self.user / "config.json").write_text(json.dumps(
            {"record_dir": str(self.records),
             "strategists": [{"name": "Model S", "effort": "xhigh", "native": {"model": "s"}},
                             {"name": "Model T", "effort": "xhigh", "command": ["t", "-"]}]}), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    def record(self, k, findings, **kw):
        inp = self.write(f"in{k}.json", {"findings": findings})
        return ppr.cmd_record(argparse.Namespace(**{
            "repo": "o/r", "pr": None, "branch": "feat/x", "head": SHA, "round": k, "reviewers": "Model A",
            "input": inp, "run": [], "repo_dir": ".", "confirmers": "", "coverage": "", **kw}))

    def test_record_refuses_the_round_after_a_due_rethink(self):
        for k in (1, 2, 3):
            res = self.record(k, [F(f"S{k}")])
        self.assertEqual(res["loop"]["rethink"]["after_round"], 3)
        with self.assertRaisesRegex(ppr.CliError, "a rethink is due after round 3"):
            self.record(4, [F("S4")])
        inp = self.write("rethink.json", {"verdict": "continue", "diagnosis": "Three real bugs.", "plan": "Go on.",
                                          "stop_rule": "Stop after one more round.", "agreement": "agreed"})
        res = ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=None, branch="feat/x", after_round=3, head=SHA,
                                                 by="Model S (xhigh), Model T (xhigh)", input=inp, repo_dir="."))
        self.assertEqual((res["status"], res["loop"]["rethink"]["due"]), ("recorded", False))
        rec = json.loads((self.records / "r-feat-x.json").read_text(encoding="utf-8"))
        self.assertEqual([(r["after_round"], r["verdict"], r["by"], r["agreement"]) for r in rec["rethinks"]],
                         [(3, "continue", "Model S (xhigh), Model T (xhigh)", "agreed")])
        self.assertNotIn("stop_rule", rec["rethinks"][0])               # no rule for the end of the review is kept
        again = ppr.cmd_rethink(argparse.Namespace(
            repo="o/r", pr=None, branch="feat/x", after_round=3, head=SHA, by="Model S (xhigh)", repo_dir=".",
            input=self.write("other.json", {"verdict": "stop", "diagnosis": "No.", "plan": "Stop."})))
        self.assertEqual((again["status"], again["verdict"]), ("exists", "continue"))    # the first verdict stays
        self.assertTrue(any("already recorded with the verdict continue" in w for w in again["warnings"]))
        same = ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=None, branch="feat/x", after_round=3, head=SHA,
                                                  by="Model S (xhigh), Model T (xhigh)", input=inp, repo_dir="."))
        self.assertEqual((same["status"], same["warnings"]), ("exists", []))             # the same input again
        # A verdict that ends the review is recorded only as the user's decision. With no strategist,
        # the input has no agreement and no positions.
        ends = self.write("ends.json", {"verdict": "merge-with-follow-ups", "diagnosis": "No strategist could run.",
                                        "plan": "Merge; one issue for each open finding."})
        with self.assertRaisesRegex(ppr.CliError, "not recorded: only the user ends a review below 5/5"):
            ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=None, branch="feat/x", after_round=2, head=SHA,
                                               by="Model S (xhigh)", input=ends, repo_dir="."))
        res = ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=None, branch="feat/x", after_round=2, head=SHA,
                                                 by="the user", input=ends, repo_dir="."))
        self.assertEqual((res["status"], res["verdict"]), ("recorded", "merge-with-follow-ups"))
        rec = json.loads((self.records / "r-feat-x.json").read_text(encoding="utf-8"))
        kept = next(r for r in rec["rethinks"] if r["after_round"] == 2)
        self.assertEqual((kept["by"], "agreement" in kept, "positions" in kept), ("the user", False, False))
        with self.assertRaisesRegex(ppr.CliError, "round 9 is not in the review record of this branch"):
            ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=None, branch="feat/x", after_round=9, head=SHA,
                                               by="Model S (xhigh)", input=inp, repo_dir="."))
        self.assertEqual(self.record(4, [F("S4")])["status"], "recorded")
        with self.assertRaisesRegex(ppr.CliError, "round 4 left a P0/P1 open, so round 5 is a fix round"):
            self.record(5, [F("S9", "P2")], reviewers="", confirmers="Model A")
        self.record(5, [F("S4", "P2")])
        res = self.record(6, [F("S4", "P2"), F("S9", "P2")], reviewers="", confirmers="Model A")
        self.assertEqual((res["status"], res["loop"]["rethink"]["due"]), ("recorded", False))
        res = self.record(7, [F("S9", "P2")], reviewers="", confirmers="Model A")
        self.assertEqual(res["loop"]["rethink"]["reasons"],
                         ["P2 loop: rounds 6, 7 were due to confirm fixes, and each left a finding open"])

    def test_each_round_keeps_the_severities_it_had(self):
        self.record(1, [F("S1", "P1")])
        res = self.record(2, [F("S1", "P2")])                             # the fix left a smaller problem
        self.assertEqual(res["loop"]["trend"], "P0/P1 per round: r1 1, r2 0")
        path = self.records / "r-feat-x.json"
        rec = json.loads(path.read_text(encoding="utf-8"))
        for r in rec["rounds"]:                                           # a record from before severities were kept
            del r["severities"]
        self.assertEqual([ppr.blocking(c) for c in ppr.record_cards(rec)[0]], [1, 0])

    def test_a_rethink_that_starts_the_record_gives_it_its_identity(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(line=99)]})
        path = self.records / "r-pr1.json"
        path.unlink()                                                     # as if record_dir was set after round 1
        inp = self.write("rethink.json", {"verdict": "continue", "diagnosis": "A real bug.", "plan": "Go on."})
        ppr.cmd_rethink(argparse.Namespace(repo="o/r", pr=1, branch=None, after_round=1, head=SHA, by="Model S",
                                           input=inp, repo_dir="."), ppr.Auth(gh, "app", "bot[bot]"))
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((rec["repo"], rec["pr"], len(rec["rethinks"])), ("o/r", 1, 1))
        self.assertEqual(ppr.record_file(str(self.records), "o", "r", 1, None), path)

    def test_only_the_input_of_the_card_fills_a_record_without_the_rethink(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F(line=99)]})
        path = self.records / "r-pr1.json"
        run = lambda name, plan: ppr.cmd_rethink(argparse.Namespace(
            repo="o/r", pr=1, branch=None, after_round=1, head=SHA, by="Model S", repo_dir=".",
            input=self.write(name, {"verdict": "continue", "diagnosis": "A real bug.", "plan": plan})),
            ppr.Auth(gh, "app", "bot[bot]"))
        self.assertEqual(run("first.json", "Go on.")["status"], "posted")
        path.unlink()                                                     # as if the record write had failed
        other = run("other.json", "Rewrite the matcher.")                 # the same verdict, another plan
        self.assertEqual((other["status"], other["verdict"]), ("exists", "continue"))
        self.assertTrue(any("differs from that card" in w for w in other["warnings"]))
        self.assertFalse(path.exists())
        self.assertEqual(run("first.json", "Go on.")["status"], "exists")
        self.assertEqual([r["plan"] for r in json.loads(path.read_text(encoding="utf-8"))["rethinks"]], ["Go on."])

    def test_strategist_config(self):
        cfg = ppr.cmd_config(argparse.Namespace(repo_dir="."))["config"]
        self.assertEqual(([s["name"] for s in cfg["strategists"]], cfg["limits"]["debate_rounds"]),
                         (["Model S", "Model T"], 3))
        self.assertNotIn("rethinks", cfg["limits"])
        ok = {"name": "S", "native": {}}
        for bad, msg in (([{"name": "S"}], "strategists.0. needs at least one runner"),
                         ([{"t3": {}}], "strategists.0. needs a \"name\""),
                         ([ok, {"name": "T", "command": "claude -p"}], "strategists.1.: \"command\" must be a list"),
                         ([ok, ok], "strategists.1.: duplicate name 'S'"), (ok, "must be a list")):
            (self.user / "config.json").write_text(json.dumps({"strategists": bad}), encoding="utf-8")
            with self.assertRaisesRegex(ppr.CliError, msg):
                ppr.cmd_config(argparse.Namespace(repo_dir="."))
        (self.user / "config.json").write_text(json.dumps({"strategists": None}), encoding="utf-8")
        self.assertIsNone(ppr.cmd_config(argparse.Namespace(repo_dir="."))["config"]["strategists"])


class TestMain(Base):
    def test_failure_exit_code_and_message(self):
        with mock.patch("sys.stderr") as err:
            code = ppr.main(["status", "--repo", "bad", "--pr", "1"])
        self.assertEqual(code, 1)
        self.assertIn("--repo must be OWNER/REPO", "".join(c.args[0] for c in err.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
