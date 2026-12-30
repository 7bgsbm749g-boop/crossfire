"""Unit tests for bin/crossfire. All network and subprocess calls are mocked."""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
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

    def _graphql(self, q, v):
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
        for sevs, events in ((["P2"], ["COMMENT"]), ([], ["APPROVE"]), (["P1"], ["COMMENT"]),
                             (["P1", "P1"], ["COMMENT"]), (["P0"], ["COMMENT"]), (["P2", "P1"], ["COMMENT"])):
            gh = FakeGitHub()
            res = self.run_round(gh, {"findings": [F(f"S{i}", s) for i, s in enumerate(sevs)]})
            posted = [c[2]["event"] for c in gh.posts("/pulls/1/reviews") + gh.posts("/events") if "event" in c[2]]
            self.assertEqual(sorted(posted), events, sevs)
            self.assertEqual(res["event"], "APPROVE" if "APPROVE" in events else "COMMENT", sevs)

    def test_a_p2_only_round_is_not_approved_until_tracked_or_resolved(self):
        gh = FakeGitHub()
        res = self.run_round(gh, {"findings": [F("S1", "P2"), F("S2", "P2", line=50)], "note": "Unhandled P2s."})
        self.assertEqual((res["score"], res["event"]), (4, "COMMENT"))
        self.assertEqual([r["state"] for r in gh.reviews], ["COMMENTED"])
        self.assertTrue(gh.reviews[0]["body"].startswith("### Confidence Score: 4/5"))
        self.assertNotIn("approval_url", res)
        # Disposing of the P2s (tracking them in a follow-up issue) reaches 5/5 Approved.
        res2 = self.run_round(gh, {
            "findings": [],
            "resolved": [{"id": "S1", "outcome": "tracked", "issue": "#42"},
                         {"id": "S2", "outcome": "tracked", "issue": "https://github.com/o/r/issues/42"}],
            "tracked": [{"id": "S3", "severity": "P2", "file": "src/app.py", "line": 10,
                         "title": "Minor stale hint", "issue": "#42", "found_by": ["Gemini Neon"]}],
            "notes": [{"file": "src/app.py", "line": 4, "title": "Unsettled doubt about edge case", "kind": "doubt"}],
            "note": "All P2s tracked in #42.",
        }, k=2, head=SHA)
        self.assertEqual((res2["score"], res2["event"], res2["tracked"]), (5, "APPROVE", ["S3"]))
        approval = gh.reviews[-1]
        self.assertEqual(approval["state"], "APPROVED")
        self.assertTrue(approval["body"].startswith("### Confidence Score: 5/5"))
        self.assertIn("No open findings.", approval["body"])
        self.assertIn("- 📌 [S1 · Null deref]", approval["body"])
        self.assertIn("**tracked:** #42", approval["body"])
        self.assertIn("**tracked:** https://github.com/o/r/issues/42", approval["body"])
        self.assertIn("#### Tracked for follow-up (P2)", approval["body"])
        self.assertIn("- 📌 **Minor stale hint** — `src/app.py:10` · S3 · found by Gemini Neon — **tracked:** #42",
                      approval["body"])
        self.assertEqual(ppr.parse_open(approval["body"]), {})
        # A later round with a P1 open dismisses the approval (and also legacy 4/5 approval markers).
        gh.reviews.append({"id": 999, "state": "APPROVED", "body": "Old 4/5\n" + ppr.approval_marker(1, SHA),
                           "user": {"login": "bot[bot]"}})
        res3 = self.run_round(gh, {"findings": [F("S4", "P1")]}, k=3, head=SHA2)
        self.assertEqual(res3["event"], "COMMENT")
        self.assertEqual(set(res3["dismissed_reviews"]), {approval["id"], 999})

    def test_a_p2_only_round_with_no_new_thread_posts_plain_comment(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F("S1", "P1"), F("S2", "P2")]})
        res = self.run_round(gh, {"findings": [F("S2", "P2")], "resolved": ["S1"]}, k=2, head=SHA2)
        self.assertEqual((res["score"], res["event"]), (4, "NONE"))
        self.assertEqual(len(gh.issue_comments), 1)
        self.assertEqual([r["state"] for r in gh.reviews], ["COMMENTED"])

    def test_tracked_rules_block_p0_p1_and_require_real_issue_in_pr_mode(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F("S1", "P1"), F("S2", "P2")]})
        # Cannot track a P0 or P1 via resolved outcome.
        with self.assertRaisesRegex(ppr.CliError, "only P2 findings can be resolved as tracked; S1 is P1"):
            self.run_round(gh, {"findings": [], "resolved": [{"id": "S1", "outcome": "tracked", "issue": "#42"}]},
                           k=2, head=SHA2)
        # Cannot track a P0 or P1 via top-level tracked.
        with self.assertRaisesRegex(ppr.CliError, "severity must be P2"):
            self.run_round(gh, {"findings": [], "tracked": [{"id": "S9", "severity": "P1", "title": "Bug", "issue": "#42"}]},
                           k=2, head=SHA2)
        # PR mode requires an issue ref (#N or URL), not a vague string.
        with self.assertRaisesRegex(ppr.CliError, "needs a GitHub issue link or #N"):
            self.run_round(gh, {"findings": [], "resolved": [{"id": "S2", "outcome": "tracked", "issue": "later"}]},
                           k=2, head=SHA2)
        with self.assertRaisesRegex(ppr.CliError, "needs a GitHub issue link or #N"):
            self.run_round(gh, {"findings": [], "tracked": [{"id": "S9", "title": "Small", "issue": "todo"}]},
                           k=2, head=SHA2)
        # If S1 is downgraded to P2 in round 2, round 3 can track it cleanly.
        self.run_round(gh, {"findings": [F("S1", "P2"), F("S2", "P2")]}, k=2, head=SHA2)
        res = self.run_round(gh, {"findings": [], "resolved": [
            {"id": "S1", "outcome": "tracked", "issue": "#42"},
            {"id": "S2", "outcome": "tracked", "issue": "#42"}]}, k=3, head=SHA2)
        self.assertEqual((res["score"], res["event"]), (5, "APPROVE"))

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
                                                      "CODEX_THREAD_ID": "", "CODEX_SESSION_ID": "",
                                                      "ANTIGRAVITY_CONVERSATION_ID": "",
                                                      "ANTIGRAVITY_APP_DATA_DIR": ""}))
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

    def test_antigravity_implementing_model(self):
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = self.sid
        os.environ["ANTIGRAVITY_APP_DATA_DIR"] = self.tmp.name
        path = Path(self.tmp.name) / "brain" / self.sid / ".system_generated" / "logs" / "transcript.jsonl"
        path.parent.mkdir(parents=True)
        events = [{"type": "USER_INPUT", "content": "hi"},
                  {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high"},
                  {"type": "USER_INPUT", "content": "next"}]
        for event, expected in zip(events, [None, "Gemini Neon", None]):
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event) + "\n")
            self.assertEqual(ppr.implementing_model(), expected)
        # Ambiguous when combined with Claude session id.
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-xhigh"}) + "\n")
        self.assertEqual(ppr.implementing_model(), "Gemini Neon")
        os.environ["CLAUDE_CODE_SESSION_ID"] = self.sid
        self.assertIsNone(ppr.implementing_model())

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
        self.t3 = Path(self.tmp.name) / "t3"
        env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.codex), "CLAUDE_CONFIG_DIR": str(self.claude),
                                           "T3CODE_HOME": str(self.t3), "GEMINI_HOME": "",
                                           "ANTIGRAVITY_APP_DATA_DIR": ""})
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
        # Antigravity session: compact transcript truncates the run marker, full transcript keeps it.
        ag_logs = self.t3 / "userdata/providers/antigravity/abc/antigravity-acp/brain/conv1/.system_generated/logs"
        brief = f"<t3_code_instructions>...</t3_code_instructions>\n{ppr.run_marker('myapp-pr52-r2-7f3a')}\nReview only."
        self.jl(ag_logs / "transcript.jsonl", [
            {"type": "USER_INPUT", "content": "<t3_code_instructions>...", "truncated_fields": ["content"]},
            {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high",
             "input_tokens": 999_999, "cache_read_tokens": 0, "output_tokens": 999_999},
        ])
        self.jl(ag_logs / "transcript_full.jsonl", [
            {"type": "USER_INPUT", "content": brief},
            {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high",
             "input_tokens": 1_000, "cache_read_tokens": 20_000, "output_tokens": 300},
            {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-high",
             "input_tokens": 500, "cache_read_tokens": 30_000, "output_tokens": 200},
        ])
        sessions = ppr.find_run_sessions(["myapp-pr52-r2-7f3a"])
        self.assertEqual(sorted(s["model"] for s in sessions),
                         ["claude-fable-5-2", "gemini-4-neon-high", "gpt-6.2-astra"])
        self.assertEqual(ppr.sum_usage(sessions), {"input": 51_515, "cache_read": 3_300_000,
                                                   "cache_write": 40_005, "output": 31_300})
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
                               reviewers="GPT-6.2 Sol (high), Claude Fable 5.2 (max), Gemini Neon (high)", inp=inp,
                               sessions=[{"model": "gpt-6.2-sol", "input": 5, "output": 1},
                                         {"model": "claude-fable-5-2", "input": 2, "cache_read": 9},
                                         {"model": "gemini-4-neon-high", "input": 7, "cache_read": 11, "output": 3},
                                         {"model": "other-model", "input": 1}],
                               runs=["x-r1-abcd"], when="t")
        tokens = {r["model"]: r.get("tokens") for r in rec["reviews"]}
        self.assertEqual(tokens["GPT-6.2 Sol"]["input"], 5)
        self.assertEqual(tokens["Claude Fable 5.2"]["cache_read"], 9)
        self.assertEqual(tokens["Gemini Neon"], {"input": 7, "cache_read": 11, "cache_write": 0, "output": 3})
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

    def test_same_base_model_plain_and_with_method_in_one_round(self):
        inp = ppr.load_round_input({"findings": []})
        rec = ppr.merge_record(
            {}, repo="o/r", pr=1, branch=None, k=1, sha=SHA, score=5,
            reviewers="GPT-6.3 Astra (high), Gemini Neon (high), Claude Opus 5.6 (high), Claude Opus 5.6 + opus-review (high)",
            inp=inp,
            sessions=[{"model": "claude-opus-5-6", "method": None, "input": 100, "output": 10},
                      {"model": "claude-opus-5-6", "method": "opus-review", "input": 250, "output": 40},
                      {"model": "gemini-4-neon-high", "method": None, "input": 80, "output": 20}],
            runs=["x-r1-abcd"], when="t",
            methods={"gpt63astra": None, "geminineon": None,
                     "claudeopus56": None, "claudeopus56opusreview": "opus-review"})
        by_rev = {r["model"]: (r.get("method"), "method_sha" in r, r.get("tokens")) for r in rec["reviews"]}
        self.assertEqual(by_rev["Claude Opus 5.6"],
                         (None, False, {"input": 100, "cache_read": 0, "cache_write": 0, "output": 10}))
        self.assertEqual(by_rev["Claude Opus 5.6 + opus-review"],
                         ("opus-review", True, {"input": 250, "cache_read": 0, "cache_write": 0, "output": 40}))
        self.assertEqual(by_rev["Gemini Neon"],
                         (None, False, {"input": 80, "cache_read": 0, "cache_write": 0, "output": 20}))
        self.assertNotIn("unmatched_sessions", rec["rounds"][0])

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

    def test_tracked_and_notes_are_stored_in_the_record(self):
        inp = self.write("in1.json", {"findings": [F("S1", "P1"), F("S2", "P2")]})
        ns = lambda k, path, **kw: argparse.Namespace(**{
            "repo": "o/my.repo", "pr": None, "branch": "feat/t", "head": SHA if k == 1 else SHA2,
            "round": k, "reviewers": "Gemini Neon (high)", "input": path, "run": [], "repo_dir": ".",
            "confirmers": "", "coverage": "", **kw})
        ppr.cmd_record(ns(1, inp))
        # Local mode rejects resolving a P1 as tracked.
        bad = self.write("bad.json", {"findings": [], "resolved": [{"id": "S1", "outcome": "tracked", "issue": "local"}]})
        with self.assertRaisesRegex(ppr.CliError, "only P2 findings can be resolved as tracked; S1 is P1"):
            ppr.cmd_record(ns(2, bad))
        # Tracking P2s with local note + non-scoring notes lands cleanly at 5/5.
        ok = self.write("in2.json", {
            "findings": [],
            "resolved": [{"id": "S1", "outcome": "fixed"},
                         {"id": "S2", "outcome": "tracked", "issue": "tracked in report"}],
            "tracked": [{"id": "S3", "severity": "P2", "file": "src/x.py", "line": 7,
                         "title": "Minor fallback delay", "issue": "tracked in report",
                         "found_by": [{"model": "Gemini Neon", "severity": "P2"}]}],
            "notes": ["Check retry metric later",
                      {"file": "README.md", "line": 12, "title": "Summary phrasing caveat", "kind": "prose",
                       "found_by": ["Claude Opus 5.6"]}],
        })
        res = ppr.cmd_record(ns(2, ok))
        self.assertEqual(res["score"], 5)
        rec = self.load("my.repo-feat-t.json")
        self.assertEqual(rec["final_score"], 5)
        self.assertEqual(rec["rounds"][1]["tracked"], ["S3"])
        self.assertEqual(len(rec["rounds"][1]["notes"]), 2)
        by = {f["id"]: f for f in rec["findings"]}
        self.assertEqual((by["S2"]["outcome"], by["S2"]["issue"]), ("tracked", "tracked in report"))
        self.assertEqual((by["S3"]["outcome"], by["S3"]["final"], by["S3"]["issue"]), ("tracked", "P2", "tracked in report"))

    def test_bad_record_input(self):
        for bad in ({"resolved": [{"id": "S1", "outcome": "maybe"}]},
                    {"resolved": [{"id": "S1", "outcome": "tracked"}]},
                    {"tracked": [{"id": "S9", "severity": "P0", "title": "Crash", "issue": "#1"}]},
                    {"tracked": [{"id": "S9", "title": "No issue"}]},
                    {"notes": [""]}, {"notes": [{}]},
                    {"kind": "other"},
                    {"declined": [{"title": "no id"}]}, {"reviews": [{"effort": "high"}]},
                    {"findings": [dict(F(), found_by=[{"model": "A", "severity": "P5"}])]}):
            with self.assertRaises(ppr.CliError):
                ppr.load_round_input(bad)


SHA3 = "c" * 40


class TestCoverage(Base):
    """An approval (5/5) needs every round 1 reviewer to have reviewed the final code."""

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

    def test_a_4_of_5_round_posts_with_gaps_and_coverage_round_closes_at_5(self):
        self.gh.compare[(SHA, SHA2)] = 250
        res = self.run_round(self.gh, {"findings": [F("S2", "P2")], "resolved": ["S1"]}, k=2, head=SHA2,
                             reviewers="Model A")
        self.assertEqual((res["status"], res["score"], res["event"]), ("posted", 4, "COMMENT"))
        self.assertEqual([g["reviewer"] for g in res["coverage_gaps"]], ["Model B"])
        self.assertNotIn("APPROVED", [r["state"] for r in self.gh.reviews])
        # The coverage review on the same head closes at 5/5 once the P2 is tracked.
        res = self.run_round(self.gh, {"findings": [],
                                       "resolved": [{"id": "S2", "outcome": "tracked", "issue": "#42"}]},
                             k=3, head=SHA2, reviewers="", coverage="Model B")
        self.assertEqual((res["score"], res["event"], res["coverage_gaps"]), (5, "APPROVE", []))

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

        patcher = mock.patch.object(ppr.urllib.request.OpenerDirector, "open", side_effect=urlopen)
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


class TestWebhook(Base):
    def test_malformed_reply_returns_a_redacted_delivery_error(self):
        with mock.patch.object(ppr.urllib.request.OpenerDirector, "open",
                               side_effect=ppr.http.client.BadStatusLine("private")):
            self.assertEqual(ppr.post_event("https://example.invalid/private", {}),
                             "network error (BadStatusLine)")

    def test_redirect_cannot_turn_a_post_into_a_successful_get(self):
        response = mock.Mock(code=302, msg="Moved")
        response.info.return_value = {"location": "http://example.invalid/next"}
        with mock.patch.object(ppr.urllib.request.HTTPHandler, "http_open", return_value=response) as send:
            self.assertEqual(ppr.post_event("http://example.invalid/private", {}), "HTTP 302")
            send.assert_called_once()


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

    def test_p2_only_rounds_need_no_rethink(self):
        # A round with only P2s open ends the review, however many rounds before it left P2s open.
        for cards in (trail((1, 2, 11, 13), (2, 1, 5, 6), (3, 0, 4, 4), (4, 0, 3, 3), (5, 0, 1, 1), (6, 0, 1, 1)),
                      trail((1, 1, 3, 4), (2, 0, 2, 0), (3, 0, 1, 0), (4, 0, 1, 0)),
                      trail((1, 4, 12, 16), (2, 0, 8, 7), (4, 0, 4, 4), (5, 0, 2, 1))):
            for n in range(1, len(cards) + 1):
                self.assertFalse(self.due(cards[:n])["due"], n)
        # A P1 found after P2-only rounds counts again.
        fixes = trail((1, 0, 2, 2), (2, 0, 1, 1), (3, 1, 0, 1), (4, 1, 0, 1), (5, 1, 0, 1))
        self.assertIn("not converging", self.due(fixes)["reasons"][0])

    def test_reviews_after_approval_do_not_confirm_previous_fixes(self):
        cards = trail((1, 2, 3, 5), (2, 0, 3, 3), (3, 0, 0, 0),
                      (4, 0, 2, 2), (5, 0, 0, 0), (6, 0, 1, 1))
        state = ppr.loop_state(cards, [], self.LIMITS)
        self.assertFalse(state["rethink"]["due"], state["rethink"])
        self.assertEqual(len(state["rounds"]), 6)
        ppr.check_round(cards, [], self.LIMITS, k=7, confirm_only=True)
        cards.extend([card(7, p2=1), card(8, p2=1)])
        self.assertFalse(self.due(cards)["due"])

    def test_approval_resets_confirmation_and_fix_counts(self):
        noisy = trail((1, 0, 1, 1), (2, 0, 1, 1), (3, 0, 0, 0),
                      (4, 0, 1, 1), (5, 0, 1, 1))
        self.assertFalse(self.due(noisy)["due"])
        fixes = trail((1, 2, 0, 2), (2, 1, 0, 0), (3, 0, 0, 0),
                      (4, 5, 0, 5), (5, 4, 0, 0), (6, 3, 0, 0), (7, 2, 0, 0))
        self.assertFalse(self.due(fixes[:6])["due"])
        self.assertIn("long loop: 4 rounds", self.due(fixes)["reasons"][0])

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

    def test_a_new_p2_in_a_confirmation_round_is_posted_without_rethink(self):
        gh = FakeGitHub()
        gh.compare[(SHA, SHA2)] = 5
        self.run_round(gh, {"findings": [F("S1", "P2", line=99)]})
        res = self.confirm(gh, {"findings": [F("S1", "P2", line=99), F("N1", "P2", line=99)]})
        self.assertEqual((res["status"], res["score"], res["event"], res["loop"]["rethink"]["due"]),
                         ("posted", 4, "NONE", False))
        res = self.confirm(gh, {"findings": [F("N1", "P2", line=99)], "resolved": ["S1"]}, k=3)
        self.assertEqual((res["score"], res["event"], res["loop"]["rethink"]["due"]), (4, "NONE", False))
        done = self.confirm(gh, {"findings": [], "resolved": [{"id": "N1", "outcome": "tracked", "issue": "#42"}]}, k=4)
        self.assertEqual((done["score"], done["event"]), (5, "APPROVE"))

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

    def files(self, *lines, sha="blob1", other="blobX"):
        patch = "@@ -1,2 +1,9 @@\n ctx\n" + "\n".join(lines)
        return {"status": "ahead", "files": [
            {"filename": "src/app.py", "sha": sha, "additions": 5, "deletions": 1, "patch": patch},
            {"filename": "src/same.py", "sha": other, "additions": 400, "deletions": 0, "patch": "@@ -1 +1 @@\n+x"},
            {"filename": "yarn.lock", "sha": sha + "l", "additions": 9000, "deletions": 0}]}

    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub()
        self.gh.base_sha = BASE1
        self.run_round(self.gh, {"findings": [F()]}, reviewers="Model A (high), Model B (high)")
        self.gh.base_sha = BASE2                                        # the branch below moved: a rebase
        # The commits differ by the whole change and by what the new base brought in.
        self.gh.compare[(SHA, SHA2)] = {"status": "diverged", "files": [
            {"filename": "src/app.py", "additions": 3000, "deletions": 400}]}
        self.gh.compare[(BASE1, SHA)] = self.files("+one", "+two", "-old", "+same", "+same")

    def approve(self, **kw):
        return self.run_round(self.gh, {"findings": [], "resolved": ["S1"]}, k=2, head=SHA2, reviewers="Model A",
                              **kw)

    def test_a_pure_rebase_changes_nothing(self):
        self.gh.compare[(BASE2, SHA2)] = self.files("+one", "+two", "-old", "+same", "+same", sha="blob2")
        res = self.approve()
        self.assertEqual((res["event"], res["coverage_gaps"]), ("APPROVE", []))

    def test_only_the_changes_own_lines_count(self):
        # Model B missed round 2: one line dropped, one of two equal lines dropped, 250 lines added.
        self.gh.compare[(BASE2, SHA2)] = self.files("+one", "-old", "+same", *(f"+n{i}" for i in range(250)),
                                                    sha="blob2")
        self.assertEqual(ppr.changed_lines(self.gh, "/repos/o/r", SHA, SHA2, BASE1, BASE2), 252)
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed 252 changed lines"):
            self.approve()

    def test_without_a_known_base_everything_counts(self):
        self.gh.issue_comments.clear()
        for r in self.gh.reviews:                                       # a card from before the base marker
            r["body"] = re.sub(r"\n<!-- crossfire:base:[0-9a-f]+ -->", "", r["body"])
        with self.assertRaisesRegex(ppr.CliError, "Model B has not reviewed 3400 changed lines"):
            self.approve()

    def test_a_file_without_a_patch_counts_in_full(self):
        old = self.gh.compare[(BASE1, SHA)]["files"]
        new = self.files("+one", "+two", "-old", "+same", "+same", sha="blob2")
        new["files"].append({"filename": "big.txt", "sha": "b9", "additions": 70, "deletions": 1})
        self.assertEqual(ppr.rewritten_lines(old, new["files"]), 71)
        # The file was cut from 5,000 lines to 10: the lines that went away count too.
        big = [{"filename": "big.txt", "sha": "b1", "additions": 5000, "deletions": 0}]
        small = [{"filename": "big.txt", "sha": "b2", "additions": 10, "deletions": 0, "patch": "@@ -0,0 +1 @@\n+x"}]
        self.assertEqual(ppr.rewritten_lines(big, small), 5010)

    def test_lines_that_moved_count(self):
        one = lambda *lines: [{"filename": "a.py", "sha": "".join(lines), "additions": len(lines), "deletions": 0,
                               "patch": "@@ -1 +1,9 @@\n ctx\n" + "\n".join(lines)}]
        self.assertEqual(ppr.rewritten_lines(one("+a", "+b", "+c"), one("+c", "+a", "+b")), 2)
        # Equal text in two hunks does not cancel a line that changed sides of it.
        self.assertEqual(ppr.rewritten_lines(one("+x", "+}", "+y", "+}"), one("+y", "+}", "+x", "+}")), 4)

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

    @mock.patch.dict(os.environ, {"CROSSFIRE_SKIP_RETHINK_WATCH": "0"})
    @mock.patch.object(ppr, "post_event", return_value=None)
    def test_rethink_alerts(self, post):
        hook = self.user / "rethink-webhook-url"
        url = "https://example.invalid/private"
        data = self.write("plan.json", {"verdict": "continue", "diagnosis": "Independent bugs.", "plan": "Fix."})

        def rethink(branch, k, gh=None, repo="o/r"):
            args = argparse.Namespace(repo=repo, pr=1 if gh else None, branch=branch, after_round=k,
                                      head=SHA, by="Model S", input=data, repo_dir=".")
            return ppr.cmd_rethink(args, ppr.Auth(gh, "app", "bot[bot]") if gh else None)

        self.record(1, [F()], branch="off")
        rethink("off", 1)
        self.assertFalse((self.user / "rethink-watch.sqlite3").exists())
        hook.write_text(url, encoding="utf-8")
        with mock.patch.dict(os.environ, {"CROSSFIRE_SKIP_RETHINK_WATCH": "1"}):
            self.record(1, [F()], branch="maintenance")
            rethink("maintenance", 1)
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F()]})
        rethink(None, 1, gh)
        self.assertEqual(rethink(None, 1, gh)["status"], "exists")
        post.assert_not_called()
        self.run_round(gh, {"findings": [F()]}, k=2)
        post.return_value = "HTTP 503"
        failed = rethink(None, 2, gh, repo=" o/r ")
        self.assertEqual(failed["status"], "posted")
        self.assertTrue(failed["warnings"])
        self.assertNotIn(url, json.dumps(failed))
        alert = post.call_args.args[1]
        self.assertEqual((alert["kind"], alert["reason"], alert["after_round"]), ("crossfire.rethink", "repeat", 2))
        self.assertEqual(alert["reviews"], [{"repo": "o/r", "pr": 1, "branch": None}])
        post.return_value = None
        self.write("plan.json", {"verdict": "continue", "diagnosis": "Already posted.", "plan": "Another plan."})
        retry = rethink(None, 2, gh)
        self.assertTrue(any("differs from that card" in w for w in retry["warnings"]))
        self.assertEqual(retry["rethink_events"], [{"event_id": alert["event_id"], "sent": True}])
        self.assertEqual(post.call_args.args, (url, alert))
        self.run_round(gh, {"findings": [F()]}, k=3)
        rethink(None, 3, gh)
        self.assertEqual(post.call_count, 2)
        for group in ("abc", "def"):
            post.reset_mock()
            for branch in group:
                self.record(1, [F()], branch=branch)
                rethink(branch, 1)
                rethink(branch, 1)
            post.assert_called_once()
            batch = post.call_args.args[1]
            self.assertEqual(batch["reason"], "batch")
            self.assertEqual({r["branch"] for r in batch["reviews"]}, set(group))
        # A completed batch does not suppress repeats. A rejected alert must
        # leave room for another review's alert on the next call.
        post.reset_mock()
        post.side_effect = ["HTTP 413", "HTTP 413", None]
        for branch in "ab":
            self.record(2, [F()], branch=branch)
            result = rethink(branch, 2)
        self.assertEqual([e["sent"] for e in result["rethink_events"]], [False, True])
        self.assertEqual([c.args[1]["reason"] for c in post.call_args_list], ["repeat"] * 3)
        self.assertEqual([c.args[1]["reviews"][0]["branch"] for c in post.call_args_list], ["a", "a", "b"])
        post.side_effect = None
        rethink("a", 2)
        post.reset_mock()
        for branch in "ghi":
            self.record(1, [F()], branch=branch)
            rethink(branch, 1)
        post.assert_called_once()
        self.assertEqual({r["branch"] for r in post.call_args.args[1]["reviews"]}, set("ghi"))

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
        self.assertEqual(res["loop"]["rethink"]["due"], False)          # a P2-only round ends the review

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
        # The published reason can predate the current counting rules.
        why = "P2 loop: rounds 4, 6 were due to confirm fixes, and each left a finding open"
        comment = gh.issue_comments[-1]
        comment["body"] = comment["body"].replace("**Diagnosis:**", f"**Why it ran:** {why}\n\n**Diagnosis:**")
        path.unlink()                                                     # as if the record write had failed
        other = run("other.json", "Rewrite the matcher.")                 # the same verdict, another plan
        self.assertEqual((other["status"], other["verdict"]), ("exists", "continue"))
        self.assertTrue(any("differs from that card" in w for w in other["warnings"]))
        self.assertFalse(path.exists())
        retry = run("first.json", "Go on.")
        self.assertEqual((retry["status"], retry["warnings"]), ("exists", []))
        saved = json.loads(path.read_text(encoding="utf-8"))["rethinks"]
        self.assertEqual([(r["plan"], r["reasons"]) for r in saved], [("Go on.", [why])])

    def test_probe_says_which_models_answer(self):
        def model(name, code, **kw):
            return {"name": name, "command": [sys.executable, "-c", code], **kw}
        limit = "import sys; print('Reply with only the word: ready'); sys.exit('ERROR: usage limit')"
        # The child keeps the output open: the probe must still end.
        hang = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']);"
                "print('starting', flush=True); time.sleep(30)")
        (self.user / "config.json").write_text(json.dumps({
            "reviewers": [model("A", "import sys; assert 'ready' in sys.stdin.read(); print('note'); print('Ready.')")],
            "strategists": [model("S", limit), model("T", hang), model("U", "print('not ready')"),
                            {"name": "V", "command": ["no-such-model-cli"]}, {"name": "W", "t3": {}}]}), encoding="utf-8")
        start = time.monotonic()
        models = ppr.cmd_probe(argparse.Namespace(repo_dir=".", only=None, timeout=5))["models"]
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual([(m["name"], m["role"], m["status"]) for m in models],
                         [("A", "reviewer", "ready"), ("S", "strategist", "failed"), ("T", "strategist", "failed"),
                          ("U", "strategist", "failed"), ("V", "strategist", "failed"), ("W", "strategist", "unknown")])
        why = {m["name"]: m.get("reason") for m in models}
        self.assertIsNone(why["A"])
        self.assertIn("ERROR: usage limit", why["S"])
        self.assertEqual(why["T"], "no reply in 5 s: starting")
        self.assertIn("not installed", why["V"])
        only = ppr.cmd_probe(argparse.Namespace(repo_dir=".", only="reviewers", timeout=5))["models"]
        self.assertEqual([m["name"] for m in only], ["A"])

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


class TestGrowth(Base):
    """After a rethink, or after a P0/P1 in an earlier fix, a fix simplifies code: the tool measures how much
    the code grew from one reviewed head to the next, and records where each finding came from."""

    def setUp(self):
        super().setUp()
        self.user = Path(self.tmp.name) / "user"
        self.user.mkdir()
        self.records = Path(self.tmp.name) / "records"
        (self.user / "config.json").write_text(json.dumps({"record_dir": str(self.records)}), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"CROSSFIRE_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def files(code_added, code_removed=0):
        return {"status": "ahead", "files": [
            {"filename": "src/app.py", "additions": code_added, "deletions": code_removed},
            {"filename": "tests/test_app.py", "additions": 200, "deletions": 0},
            {"filename": "web/package-lock.json", "additions": 900, "deletions": 0}]}

    def test_input_takes_origin_of_and_input_source(self):
        inp = ppr.load_round_input({"findings": [dict(F(), origin="fix", of="S0", input_source="observed"),
                                                 dict(F("S2"), origin="new", of=["S0"])]})
        a, b = inp.findings
        self.assertEqual((a.origin, a.of, a.input_source), ("fix", ["S0"], "observed"))
        self.assertEqual((b.origin, b.of), ("new", []))
        for bad in ({"origin": "old"}, {"origin": "fix", "of": ["bad id"]}, {"input_source": "guess"}):
            with self.assertRaises(ppr.CliError):
                ppr.load_round_input({"findings": [dict(F(), **bad)]})

    def test_card_rows_carry_the_origin(self):
        fs = [ppr.Finding("S5", "P1", "src/a.py", 2, "Lost write", "", ["Model A"], origin="fix", of=["S1", "S2"]),
              ppr.Finding("S6", "P2", "src/a.py", 3, "Other path", "", origin="variant"),
              ppr.Finding("S7", "P1", "src/b.py", 4, "New bug · in the fix of S9", "", origin="new")]
        body = ppr.render_round_comment(k=2, sha=SHA, score=2, note="", reviewers="A", findings=fs, links={},
                                        inline=set(), resolved=[], resolved_info={})
        self.assertIn("· S5 · in the fix of S1, S2 · found by Model A", body)
        self.assertEqual(ppr.parse_open(body), {"S5": "P1", "S7": "P1", "S6": "P2"})
        self.assertEqual(ppr.parse_origins(body), {"S5": {"origin": "fix", "of": ["S1", "S2"]},
                                                   "S6": {"origin": "variant", "of": []}})

    def test_tests_and_lockfiles_are_not_code_growth(self):
        for p in ("tests/test_x.py", "src/__tests__/a.ts", "pkg/a_test.go", "web/a.test.ts", "a.spec.js",
                  "src/FooTest.java", "conftest.py", "test/fixtures/x.json", "src\\tests\\x.py"):
            self.assertTrue(ppr.is_test_path(p), p)
        for p in ("src/app.py", "bin/crossfire", "src/latest.py", "docs/testing.md", "src/contest.py", "Latest.java"):
            self.assertFalse(ppr.is_test_path(p), p)
        self.assertEqual(ppr.code_growth(self.files(50, 10)["files"]), {"added": 50, "removed": 10, "net": 40})
        # A bound written in the docs is not code growth.
        docs = [{"filename": "docs/bounds.md", "additions": 12, "deletions": 0},
                {"filename": "src/a.py", "additions": 0, "deletions": 5}]
        self.assertEqual(ppr.code_growth(docs), {"added": 0, "removed": 5, "net": -5})

    def test_a_p1_in_a_fix_asks_to_simplify_and_growth_after_it_warns(self):
        gh = FakeGitHub()
        self.run_round(gh, {"findings": [F("S1")]})
        gh.head = SHA2
        gh.compare[(SHA, SHA2)] = self.files(20)
        r2 = self.run_round(gh, {"findings": [dict(F("S2"), origin="fix", of="S1")], "resolved": ["S1"]},
                            k=2, head=SHA2)
        # Round 1's P1 was a new bug: its fix may add code.
        self.assertEqual(r2["loop"]["growth"], {"from_round": 1, "to_round": 2, "added": 20, "removed": 0, "net": 20})
        self.assertIn("S2 (in the fix of S1)", r2["loop"]["next_fix"])
        self.assertIn(r2["loop"]["next_fix"], r2["warnings"])
        self.assertFalse(any("grew the code" in w for w in r2["warnings"]))
        card = gh.reviews[-1]["body"] if "S2" in gh.reviews[-1]["body"] else gh.issue_comments[-1]["body"]
        self.assertIn("· S2 · in the fix of S1", card)
        gh.head = SHA3
        gh.compare[(SHA2, SHA3)] = self.files(50, 10)
        r3 = self.run_round(gh, {"findings": [F("S3")], "resolved": ["S2"]}, k=3, head=SHA3)
        growth = r3["loop"]["growth"]
        self.assertEqual((growth["net"], growth["after"]),
                         (40, ["P0/P1 findings in an earlier fix or variants in round 2 (S2)"]))
        grew = [w for w in r3["warnings"] if "grew the code by 40 lines (50 added, 10 removed" in w]
        self.assertEqual(len(grew), 1, r3["warnings"])
        self.assertNotIn("next_fix", r3["loop"])
        rec = json.loads((self.records / "r-pr1.json").read_text(encoding="utf-8"))
        self.assertEqual([r.get("growth", {}).get("net") for r in rec["rounds"]], [None, 20, 40])
        by = {f["id"]: f for f in rec["findings"]}
        self.assertEqual((by["S2"]["origin"], by["S2"]["of"]), ("fix", ["S1"]))
        self.assertNotIn("origin", by["S1"])
        status = ppr.cmd_status(argparse.Namespace(repo="o/r", pr=1), gh)
        self.assertEqual(status["loop"]["growth"]["net"], 40)

    def test_open_p2s_are_named_only_while_a_p0_p1_is_open(self):
        res = self.run_round(FakeGitHub(), {"findings": [F("S1"), F("S2", "P2"), F("S3", "P2")]})
        self.assertIn("Leave these P2s open in the next fix round: S2, S3.", res["loop"]["next_fix"])
        self.assertIn(res["loop"]["next_fix"], res["warnings"])
        self.assertNotIn("earlier fix", res["loop"]["next_fix"])
        res = self.run_round(FakeGitHub(), {"findings": [F("S2", "P2")]})
        self.assertNotIn("next_fix", res["loop"])

    def test_no_warning_when_the_fix_shrinks_the_code_or_ends_the_p0_p1(self):
        for added, removed, findings in ((5, 30, [F("S3")]), (50, 0, [F("S3", "P2")])):
            gh = FakeGitHub()
            self.run_round(gh, {"findings": [dict(F("S2"), origin="variant", of="S1")]})
            gh.head = SHA2
            gh.compare[(SHA, SHA2)] = self.files(added, removed)
            res = self.run_round(gh, {"findings": findings, "resolved": ["S2"]}, k=2, head=SHA2)
            self.assertEqual(res["loop"]["growth"]["net"], added - removed)
            self.assertFalse(any("grew the code" in w for w in res["warnings"]), res["warnings"])

    def test_growth_after_a_rethink_warns(self):
        prev = {"round": 3, "sha": SHA, "open": {"S1": "P1"}}
        current = {"round": 4, "sha": SHA2, "open": {"S4": "P1"}}
        grow = lambda a, b: {"added": 30, "removed": 5, "net": 25}
        growth, warnings = ppr.fix_growth([prev], current, [{"after_round": 3}], grow)
        self.assertEqual(growth["after"], ["the rethink after round 3"])
        self.assertIn("grew the code by 25 lines", warnings[0])
        self.assertEqual(ppr.fix_growth([prev], current, [{"after_round": 2}], grow)[1], [])
        unknown, warnings = ppr.fix_growth([prev], current, [{"after_round": 3}], lambda a, b: None)
        self.assertEqual((unknown["net"], warnings), (None, []))
        # Another base between the rounds: the lines are not the fixes' own, so nothing is measured.
        rebased, warnings = ppr.fix_growth([{**prev, "base": BASE1}], {**current, "base": "e" * 40},
                                           [{"after_round": 3}], grow)
        self.assertEqual((rebased["net"], warnings), (None, []))

    def test_a_merge_of_the_base_branch_is_not_fix_growth(self):
        gh = FakeGitHub()
        merged = {**self.files(500, 1), "commits": [{"sha": SHA2, "parents": [{"sha": SHA}, {"sha": BASE1}]}]}
        gh.compare[(SHA, SHA2)] = merged
        self.assertIsNone(ppr.compare_growth(gh, gh.base, SHA, SHA2))
        gh.compare[(SHA, SHA2)] = {**self.files(5), "commits": [{"sha": SHA2, "parents": [{"sha": SHA}]}]}
        self.assertEqual(ppr.compare_growth(gh, gh.base, SHA, SHA2)["net"], 5)
        gh.compare[(SHA, SHA2)] = {**self.files(5), "total_commits": 300, "commits": []}
        self.assertIsNone(ppr.compare_growth(gh, gh.base, SHA, SHA2))

    def test_local_mode_measures_growth_with_git(self):
        repo = Path(self.tmp.name) / "repo"
        (repo / "src").mkdir(parents=True)
        (repo / "tests").mkdir()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        (repo / "src" / "app.py").write_text("a\nb\nc\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "one")
        first = git("rev-parse", "HEAD")
        (repo / "src" / "app.py").write_text("a\nb2\nc\nd\ne\n", encoding="utf-8")
        (repo / "tests" / "test_app.py").write_text("x\n" * 50, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "two")
        second = git("rev-parse", "HEAD")
        self.assertEqual(ppr.git_growth(str(repo), first, second), {"added": 3, "removed": 1, "net": 2})
        self.assertIsNone(ppr.git_growth(str(repo), second, first))
        # A merge of other work between two rounds: its lines are not the fixes' own.
        git("checkout", "-qb", "upstream", first)
        (repo / "src" / "lib.py").write_text("u\n" * 500, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "upstream")
        git("checkout", "-q", "-")
        git("merge", "-q", "--no-edit", "upstream")
        self.assertIsNone(ppr.git_growth(str(repo), second, git("rev-parse", "HEAD")))
        record = lambda k, head, findings: ppr.cmd_record(argparse.Namespace(
            repo="o/r", pr=None, branch="feat/x", head=head, round=k, reviewers="Model A",
            input=self.write(f"in{k}.json", {"findings": findings}), run=[], repo_dir=str(repo),
            confirmers="", coverage=""))
        record(1, first, [dict(F("S1"), origin="fix", of="S0")])
        res = record(2, second, [F("S2")])
        self.assertEqual(res["loop"]["growth"]["net"], 2)
        self.assertTrue(any("grew the code by 2 lines" in w for w in res["warnings"]), res["warnings"])


class TestMain(Base):
    def test_failure_exit_code_and_message(self):
        with mock.patch("sys.stderr") as err:
            code = ppr.main(["status", "--repo", "bad", "--pr", "1"])
        self.assertEqual(code, 1)
        self.assertIn("--repo must be OWNER/REPO", "".join(c.args[0] for c in err.write.call_args_list))


class TestSkillFiles(unittest.TestCase):
    def test_relative_links_in_the_skills_resolve(self):
        # A skill loads its reference files by these links: a broken one hides the rules in that file.
        broken, checked = [], 0
        for doc in sorted((ROOT / "skills").rglob("*.md")):
            for link in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf-8")):
                path = link.split("#")[0]
                if not path or "://" in link:
                    continue
                checked += 1
                if not (doc.parent / path).is_file():
                    broken.append(f"{doc.relative_to(ROOT).as_posix()}: {link}")
        self.assertEqual(broken, [])
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
