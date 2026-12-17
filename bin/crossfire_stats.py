#!/usr/bin/env python3
"""Private finding index and aggregate dashboard export. Standard library only."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing

LEVELS = ("P0", "P1", "P2")
# Only these public display names may appear in the export. Unknown labels
# can contain arbitrary text from review records, including private names.
MODELS = ("GPT-6.3 Astra", "GPT-6.2 Astra", "GPT-6.2 Sol", "Claude Fable 5.2", "Claude Opus 5.5")


def model_key(name):
    return re.sub("[^a-z0-9]", "", name.lower())


PUBLIC = {model_key(name): name for name in MODELS}
PUBLIC["claudeopus55implementer"] = "Claude Opus 5.5"


def changes(folder, before, after):
    """Added line ranges on the right side of a direct, comparable fix diff."""
    if not all(re.fullmatch(r"[a-fA-F0-9]{7,40}", s) for s in (before, after)):
        return None
    try:
        git = ["git", "-C", str(folder)]
        if subprocess.run(git + ["merge-base", "--is-ancestor", before, after],
                          capture_output=True, timeout=5).returncode:
            return None  # Don't treat rebased unrelated work as fixes.
        # Stream patches so a large change cannot fill memory.
        with tempfile.TemporaryFile() as patch:
            subprocess.run(git + ["diff", "--no-ext-diff", "--no-textconv", "--unified=0",
                                  before, after, "--"], stdout=patch, stderr=subprocess.DEVNULL,
                           timeout=12, check=True)
            patch.seek(0)
            return read_patch(patch)
    except (OSError, subprocess.SubprocessError):
        return None


def read_patch(patch):
    ranges = {}
    added = deleted = 0
    file = None
    for raw in patch:
        if not raw.startswith((b"diff --git ", b"+++ b/", b"@@ ")):
            continue
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("diff --git "):
            file = None
        elif file is None and line.startswith("+++ b/"):
            file = line[6:].rstrip("\t")
            ranges[file] = []
        elif (m := re.match(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)):
            deleted += int(m[1] or 1)
            added += int(m[3] or 1)
            if file:
                ranges[file].append((int(m[2]), int(m[3] or 1)))
    return ranges, [added, deleted]


def in_fix(ranges, file, line):
    if ranges is None or not file or not line:
        return None
    return any(start <= line < start + length for start, length in ranges.get(file, []))


def pr_size(folder, base, head):
    if not all(re.fullmatch(r"[a-fA-F0-9]{7,40}", s or "") for s in (base, head)):
        return None
    try:
        diff = subprocess.run(["git", "-C", str(folder), "diff", "--no-ext-diff", "--no-textconv",
                               "--numstat", f"{base}...{head}", "--"], check=True,
                              capture_output=True, timeout=12).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return sum(int(a) + int(d) for a, d in re.findall(rb"^(\d+)\t(\d+)\t", diff, re.M))


def record_batch(record, folder, current, public_title=None, base=None):
    """Send structured counts and public labels, never review bodies or code."""
    repo = record["repo"].lower()
    ref = f"pr:{record['pr']}" if record.get("pr") else "branch:" + record["branch"]
    rounds = {r["round"]: r for r in sorted(record["rounds"], key=lambda r: r["recorded_at"])}
    stamp = record["updated_at"]
    previous = rounds.get(current - 1)
    delta = changes(folder, previous["head"], rounds[current]["head"]) if previous else None
    ranges = delta[0] if delta and previous["open"] else None
    reviews = []
    for n, r in rounds.items():
        models = [v["model"] for v in record["reviews"] if v["round"] == n]
        size = pr_size(folder, r.get("base") or base, r["head"]) if n == current else None
        reviews.append([repo, ref, n, r["recorded_at"][:10], r["score"], models, r["recorded_at"],
                        delta[1] if delta and n == current else None, size])
    findings = []
    for f in record["findings"]:
        n = f.get("first_round")
        models = [x["model"] for x in f.get("finders", []) if x.get("model")]
        day = rounds[n]["recorded_at"][:10] if n in rounds else None
        hit = in_fix(ranges, f.get("file"), f.get("line")) if n == current else None
        title = f.get("claim") if public_title and f["id"] in rounds[current]["open"] else None
        findings.append([repo, ref, f["id"], day, f.get("final"), f["outcome"], models, stamp,
                         n, hit, title, None, f.get("file")])
    return {"prs": [[repo, ref, public_title, stamp]], "rounds": reviews, "findings": findings}


def index(db, batches):
    db.execute("""CREATE TABLE IF NOT EXISTS findings (
        repo TEXT, ref TEXT, id TEXT, day TEXT, severity TEXT, outcome TEXT,
        models TEXT, updated_at TEXT, first_round INTEGER, in_fix INTEGER, title TEXT, anchor TEXT, file TEXT,
        PRIMARY KEY(repo, ref, id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS prs (
        repo TEXT, ref TEXT, public_title TEXT, updated_at TEXT, PRIMARY KEY(repo,ref))""")
    db.execute("""CREATE TABLE IF NOT EXISTS rounds (
        repo TEXT, ref TEXT, number INTEGER, day TEXT, score INTEGER, models TEXT, updated_at TEXT, growth TEXT, size INTEGER,
        PRIMARY KEY(repo,ref,number))""")
    for batch in batches:
        db.executemany("""INSERT INTO prs VALUES(?,?,?,?) ON CONFLICT(repo,ref) DO UPDATE SET
                public_title=excluded.public_title, updated_at=excluded.updated_at
                WHERE excluded.updated_at >= updated_at""", batch["prs"])
        db.executemany("""INSERT INTO rounds VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(repo,ref,number) DO UPDATE SET
                score=excluded.score,models=excluded.models,updated_at=excluded.updated_at,
                growth=coalesce(excluded.growth,growth), size=coalesce(excluded.size,size)
                WHERE excluded.updated_at >= updated_at""",
                       [(repo, ref, n, day, score, json.dumps(models), stamp, json.dumps(delta) if delta else None, size)
                        for repo, ref, n, day, score, models, stamp, delta, size in batch["rounds"]])
        for repo, ref, fid, day, severity, outcome, models, stamp, n, hit, title, anchor, file in batch["findings"]:
            if day:
                dt.date.fromisoformat(day)
            names = {model_key(name): name for name in models if name}
            db.execute("""INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(repo,ref,id) DO UPDATE SET
                  day=coalesce(min(day,excluded.day),day,excluded.day),
                  severity=coalesce(excluded.severity,severity),
                  models=CASE WHEN excluded.models='[]' THEN models ELSE excluded.models END,
                  first_round=coalesce(first_round,excluded.first_round),
                  in_fix=coalesce(excluded.in_fix,in_fix),title=coalesce(excluded.title,title),
                  anchor=coalesce(excluded.anchor,anchor),file=coalesce(excluded.file,file),
                  outcome=excluded.outcome, updated_at=excluded.updated_at
                WHERE excluded.updated_at >= updated_at""",
                       (repo, ref, fid, day, severity, outcome, json.dumps(list(names.values())), stamp,
                        n, hit, title, anchor, file))


def snapshot(db):
    """Private reviews have only a numeric index, scores, dates and model labels."""
    prs, findings, keys = [], [], {}
    for repo, ref, title in db.execute("SELECT repo,ref,public_title FROM prs ORDER BY rowid"):
        keys[repo, ref] = len(prs)
        public = title and ref.startswith("pr:")
        prs.append({"repo": repo if public else None, "number": int(ref[3:]) if public else None,
                    "title": title if public else None, "rounds": []})
    for repo, ref, n, day, score, raw, growth, size in db.execute(
            "SELECT repo,ref,number,day,score,models,growth,size FROM rounds ORDER BY number"):
        models = sorted({PUBLIC[model_key(m)] for m in json.loads(raw) if model_key(m) in PUBLIC})
        prs[keys[repo, ref]]["rounds"].append([n, day, score, models, json.loads(growth) if growth else None, size])
    file_rounds = {}
    for repo, ref, file, n in db.execute("""SELECT DISTINCT repo,ref,file,first_round FROM findings
            WHERE file IS NOT NULL AND first_round IS NOT NULL AND severity IN ('P0','P1','P2')
            AND outcome NOT IN ('declined','disagree') ORDER BY first_round"""):
        file_rounds.setdefault((repo, ref, file), []).append(n)
    for repo, ref, day, severity, outcome, raw, n, hit, title, anchor, file in db.execute(
            """SELECT repo,ref,day,severity,outcome,models,first_round,in_fix,title,anchor,file
               FROM findings WHERE day IS NOT NULL ORDER BY day,first_round"""):
        key = keys[repo, ref]
        public = prs[key]["repo"] is not None
        if severity not in LEVELS and outcome not in ("declined", "disagree"):
            continue
        if outcome not in ("declined", "disagree", "fixed", "narrowed", "open", "resolved"):
            continue
        labels = sorted(PUBLIC.get(model_key(m), "Other") for m in json.loads(raw))
        rounds = file_rounds.get((repo, ref, file), [])
        repeated = bool(n and len(rounds) >= 3 and n >= rounds[2])
        findings.append([day, severity if severity in LEVELS else None, outcome, labels or ["Unknown"],
                         key, n, hit, title if public else None, anchor if public else None, repeated])
    return {"prs": prs, "findings": findings}


def atomic_json(path, value, public=False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(json.dumps(value, separators=(",", ":")).encode())
            tmp.close()
            if public:
                name.chmod(0o644)
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def publish(config, rows):
    path = Path(config["database"]).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        with db:
            index(db, rows)
        # Serialize exports with writers. If publication fails, the committed
        # rows are still available when the next invocation rebuilds the file.
        if config.get("export"):
            with db:
                db.execute("BEGIN IMMEDIATE")
                atomic_json(Path(config["export"]).expanduser(), snapshot(db), public=True)


def sync(directory, rows, receive=False):
    config = json.loads((directory / "dashboard.json").read_text(encoding="utf-8"))
    host = config.get("ssh_host")
    if not host:
        publish(config, rows)
        return
    if receive or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", host):
        raise ValueError("invalid dashboard destination")
    # Keep undelivered batches across offline reviews. Concurrent sends are
    # safe because the server upserts by finding and ignores stale updates.
    pending = directory / "dashboard-queue"
    if rows:
        atomic_json(pending / f"{dt.datetime.now().timestamp()}-{os.getpid()}.json", rows)
    batch = sorted(pending.glob("*.json"))[:32]
    if not batch:
        return
    data = []
    for path in batch:
        try:
            data.extend(json.loads(path.read_bytes()))
        except FileNotFoundError:
            continue
    subprocess.run([config.get("ssh_executable", "ssh"), "-T", "-oBatchMode=yes", "-oConnectTimeout=5", host,
                    ".local/bin/crossfire-stats", "--receive"],
                   input=json.dumps(data).encode(), timeout=15, check=True, capture_output=True)
    for path in batch:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    directory = Path(os.getenv("CROSSFIRE_CONFIG") or "~/.config/crossfire").expanduser()
    if sys.argv[1:] == ["--receive"]:
        sync(directory, json.load(sys.stdin), receive=True)
    elif sys.argv[1:] == ["--refresh"]:
        sync(directory, [])
    else:
        raise SystemExit("Use --refresh to publish the index or retry pending transfers.")
