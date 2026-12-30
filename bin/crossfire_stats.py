#!/usr/bin/env python3
"""Private finding index and aggregate dashboard export. Standard library only."""

from __future__ import annotations

import ast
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
MODELS = ("GPT-6.3 Astra", "GPT-6.2 Astra", "GPT-6.2 Sol", "Claude Fable 5.2", "Claude Opus 5.6",
          "Claude Opus 5.5", "Gemini Neon")


def model_key(name):
    return re.sub("[^a-z0-9]", "", name.lower())


PUBLIC = {model_key(name): name for name in MODELS}
PUBLIC["claudeopus56implementer"] = "Claude Opus 5.6"
PUBLIC["claudeopus55implementer"] = "Claude Opus 5.5"
for _alias in ("gemini4neon", "gemini4neonlow", "gemini4neonmedium", "gemini4neonhigh",
               "gemini4neonxhigh", "geminineonimplementer"):
    PUBLIC[_alias] = "Gemini Neon"
# Review methods are skill folder names in the public Crossfire repository.
METHOD = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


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
            subprocess.run(git + ["-c", "core.quotePath=true", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                                  "--src-prefix=a/", "--dst-prefix=b/", "--inter-hunk-context=0", "--unified=0",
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
        if not raw.startswith((b"diff --git ", b'+++ ', b"@@ ")):
            continue
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("diff --git "):
            file = None
        elif file is None and line.startswith("+++ "):
            path = line[4:].rstrip("\t")
            if path.startswith('"'):
                # Git C-quotes control characters and octal UTF-8 bytes.
                path = ast.literal_eval("b" + path).decode("utf-8", "replace")
            if not path.startswith("b/"):
                continue
            file = path[2:]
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
        diff = subprocess.run(["git", "-C", str(folder), "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                               "--numstat", f"{base}...{head}", "--"], check=True,
                              capture_output=True, timeout=12).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return sum(int(a) + int(d) for a, d in re.findall(rb"^(\d+)\t(\d+)\t", diff, re.M))


def record_batch(record, folder, current, public_title=None, base=None, publication=None):
    """Send structured counts and public labels, never review bodies or code."""
    repo = record["repo"].lower()
    ref = f"pr:{record['pr']}" if record.get("pr") else "branch:" + record["branch"]
    rounds = {r["round"]: r for r in sorted(record["rounds"], key=lambda r: r["recorded_at"])}
    stamp = record["updated_at"]
    previous = rounds.get(current - 1)
    delta = changes(folder, previous["head"], rounds[current]["head"]) if previous else None
    ranges = delta[0] if delta and previous["open"] else None
    published = {}
    if public_title and publication:
        for item in publication["findings"]:
            url = item.get("url") or publication.get("comment_url") or ""
            published[item["id"]] = url.partition("#")[2] or None
        for tid in publication.get("tracked") or []:
            url = publication.get("comment_url") or ""
            published[tid] = url.partition("#")[2] or None
    reviews = []
    for n, r in rounds.items():
        models = [v["model"] for v in record["reviews"] if v["round"] == n]
        # A review without a "method" key predates method tracking: leave it unknown.
        methods = {v["model"]: v["method"] or "" for v in record["reviews"] if v["round"] == n and "method" in v}
        size = pr_size(folder, r.get("base") or base, r["head"]) if n == current else None
        reviews.append([repo, ref, n, r["recorded_at"][:10], r["score"], models, r["recorded_at"],
                        delta[1] if delta and n == current else None, size, r["head"],
                        rounds.get(n - 1, {}).get("head"), methods])
    findings = []
    for f in record["findings"]:
        n = f.get("first_round")
        models = [x["model"] for x in f.get("finders", []) if x.get("model")]
        day = rounds[n]["recorded_at"][:10] if n in rounds else None
        hit = in_fix(ranges, f.get("file"), f.get("line")) if n == current else None
        title = None
        if f["id"] in published:
            if publication["status"] == "exists":
                title = publication["titles"].get(f["id"])
            elif f.get("last_round") == current:
                title = f.get("claim")
        findings.append([repo, ref, f["id"], day, f.get("final"), f["outcome"], models, stamp,
                         n, hit, title, published.get(f["id"]), f.get("file"),
                         f.get("resolved_round") or f.get("last_round") or n])
    return {"prs": [[repo, ref, public_title, stamp if publication else ""]], "rounds": reviews, "findings": findings}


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
    db.execute("""CREATE TABLE IF NOT EXISTS review_starts (
        repo TEXT, ref TEXT, started TEXT, PRIMARY KEY(repo,ref))""")
    # Upgrade indexes created before commit identities were recorded.
    for table, columns in (("rounds", {"head": "TEXT", "prior": "TEXT", "methods": "TEXT"}),
                           ("findings", {"outcome_round": "INTEGER"})):
        existing = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    for batch in batches:
        db.executemany("""INSERT INTO prs VALUES(?,?,?,?) ON CONFLICT(repo,ref) DO UPDATE SET
                public_title=excluded.public_title, updated_at=excluded.updated_at
                WHERE excluded.updated_at >= updated_at AND excluded.updated_at <> ''""", batch["prs"])
        mismatched = set()
        for repo, ref, n, day, score, models, stamp, delta, size, *identity in batch["rounds"]:
            # Retain the original position when a round is retried or arrives late.
            db.execute("""INSERT INTO review_starts VALUES(?,?,?) ON CONFLICT(repo,ref)
                          DO UPDATE SET started=min(started,excluded.started)""", (repo, ref, stamp))
            head, prior, methods = (*identity, None, None, None)[:3]
            key = (repo, ref, n)
            old = db.execute("SELECT updated_at,head,prior,growth,size,day,methods FROM rounds "
                             "WHERE repo=? AND ref=? AND number=?", key).fetchone()
            # Older clients send no methods, and a resent round can lack some: keep what is known.
            known = {**json.loads(old[6] or "{}"), **(methods or {})} if old else (methods or {})
            if old and known != json.loads(old[6] or "{}"):
                db.execute("UPDATE rounds SET methods=? WHERE repo=? AND ref=? AND number=?",
                           (json.dumps(known), *key))
            if old and old[0] > stamp:
                if old[1:3] != (head, prior):
                    mismatched.add(key)
                elif day < old[5]:
                    db.execute("UPDATE rounds SET day=? WHERE repo=? AND ref=? AND number=?", (day, *key))
                continue
            growth = json.dumps(delta) if delta else None
            if old:
                day = min(day, old[5])
            if old and old[1] == head:
                if size is None:
                    size = old[4]
                if old[2] == prior and growth is None:
                    growth = old[3]
            if old and old[1:3] != (head, prior):
                db.execute("UPDATE findings SET in_fix=NULL WHERE repo=? AND ref=? AND first_round=?", key)
            db.execute("""INSERT OR REPLACE INTO rounds VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (*key, day, score, json.dumps(models), stamp, growth, size, head, prior,
                        json.dumps(known) if known else None))
        for repo, ref, fid, day, severity, outcome, models, stamp, n, hit, title, anchor, file, *version in batch["findings"]:
            if day:
                dt.date.fromisoformat(day)
            names = list({model_key(name): name for name in models if name}.values())
            key = (repo, ref, fid)
            outcome_round = version[0] if version else n
            old = db.execute("SELECT updated_at,outcome_round,outcome,severity,models,file,in_fix,first_round FROM findings "
                             "WHERE repo=? AND ref=? AND id=?", key).fetchone()
            if old and (old[1] or 0, old[0]) > (outcome_round or 0, stamp):
                stamp, outcome_round, outcome = old[:3]
                severity = old[3] or severity
                if old[4] != "[]":
                    names = json.loads(old[4])
                file = old[5] or file
                if old[7] == n and old[6] is not None:
                    hit = old[6]
            if (repo, ref, n) in mismatched:
                hit = None
            db.execute("""INSERT INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(repo,ref,id) DO UPDATE SET
                  day=coalesce(min(day,excluded.day),day,excluded.day),
                  severity=coalesce(excluded.severity,severity),
                  models=CASE WHEN excluded.models='[]' THEN models ELSE excluded.models END,
                  first_round=coalesce(min(first_round,excluded.first_round),first_round,excluded.first_round),
                  in_fix=coalesce(excluded.in_fix,in_fix),title=coalesce(title,excluded.title),
                  anchor=coalesce(anchor,excluded.anchor),file=coalesce(excluded.file,file),
                  outcome=excluded.outcome, updated_at=excluded.updated_at, outcome_round=excluded.outcome_round""",
                       (*key, day, severity, outcome, json.dumps(names), stamp,
                        n, hit, title, anchor, file, outcome_round))


def public_name(raw_name):
    k = model_key(raw_name)
    if k in PUBLIC:
        return PUBLIC[k]
    if " + " in raw_name:
        base, _, method = raw_name.partition(" + ")
        base_k = model_key(base)
        method = method.strip()
        if base_k in PUBLIC and METHOD.match(method):
            return f"{PUBLIC[base_k]} + {method}"
    return None


def display_names(raw):
    known = set()
    unknown = set()
    for m in json.loads(raw):
        pub = public_name(m)
        if pub:
            known.add(pub)
        else:
            unknown.add(model_key(m))
    return sorted(known) + ["Other"] * len(unknown)


def snapshot(db):
    """Private reviews have only a numeric index, scores, dates and model labels."""
    prs, findings, keys = [], [], {}
    # Keep the existing anonymous indexes stable. Only expose relative order,
    # never the precise time of a private review.
    for repo, ref, title, position in db.execute("""
            SELECT p.repo,p.ref,p.public_title,
                   row_number() OVER (ORDER BY coalesce(s.started,r.first_seen),p.rowid)
            FROM prs p LEFT JOIN review_starts s USING(repo,ref)
            LEFT JOIN (SELECT repo,ref,min(updated_at) AS first_seen FROM rounds GROUP BY repo,ref) r USING(repo,ref)
            ORDER BY p.rowid"""):
        keys[repo, ref] = len(prs)
        public = title and ref.startswith("pr:")
        prs.append({"repo": repo if public else None, "number": int(ref[3:]) if public else None,
                    "title": title if public else None, "order": position, "rounds": []})
    incomparable = set()
    for repo, ref, n, day, score, raw, growth, size, prior, previous, methods in db.execute(
            """SELECT r.repo,r.ref,r.number,r.day,r.score,r.models,r.growth,r.size,r.prior,p.head,r.methods
               FROM rounds r LEFT JOIN rounds p ON p.repo=r.repo AND p.ref=r.ref AND p.number=r.number-1
               ORDER BY r.number"""):
        if prior != previous:
            growth = None
            incomparable.add((repo, ref, n))
        models = sorted(set(display_names(raw)))
        # Model -> review method ("" for none). Models already named "Model + method" carry
        # their own method suffix so plain and method variants can coexist in the same round.
        used = {}
        for m, v in json.loads(methods or "{}").items():
            pub = public_name(m)
            if pub and " + " not in pub and isinstance(v, str) and (v == "" or METHOD.match(v)):
                used[pub] = v
        prs[keys[repo, ref]]["rounds"].append([n, day, score, models, json.loads(growth) if growth else None, size, used])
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
        if outcome not in ("declined", "disagree", "fixed", "narrowed", "open", "resolved", "tracked"):
            continue
        labels = display_names(raw)
        # A finding with no recorded finder cannot be credited to any model.
        if not labels:
            continue
        if (repo, ref, n) in incomparable:
            hit = None
        rounds = file_rounds.get((repo, ref, file), [])
        repeated = bool(n and len(rounds) >= 3 and n >= rounds[2])
        findings.append([day, severity if severity in LEVELS else None, outcome, labels,
                         key, n, hit, title if public else None, anchor if public else None, repeated])
    return {"prs": prs, "findings": findings}


def atomic_json(path, value, public=False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755 if public else 0o700)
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
    if any(pending.glob("*.json")):
        raise RuntimeError("more reviews are queued; run --refresh again")


if __name__ == "__main__":
    directory = Path(os.getenv("CROSSFIRE_CONFIG") or "~/.config/crossfire").expanduser()
    if sys.argv[1:] == ["--receive"]:
        sync(directory, json.load(sys.stdin), receive=True)
    elif sys.argv[1:] == ["--refresh"]:
        sync(directory, [])
    else:
        raise SystemExit("Use --refresh to publish the index or retry pending transfers.")
