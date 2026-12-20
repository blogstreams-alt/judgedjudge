#!/usr/bin/env python3
"""judgedjudge.com zone chains: the rulings part of the chain, one chain per zone.

Zones: "federal" (every federal court, military courts included), one zone per state or
territory (two-letter code, from the court's courthouse state), and "tribal",
"international" or "other" for the few courts that are none of those. A zone is sealed,
replayed and verified on its own, so adding to one never needs another in memory, and no
zone has a size limit.

Layout (mirrors the R2 keys in the judgedjudge-data bucket):
  chain/zones/<zone>/head.json                 the only file that ever changes
  chain/zones/<zone>/versions/000001.json      one per addition, linked by hash
  chain/zones/<zone>/facts/000001.jsonl.gz     the facts that version added

Same rules as the main chain (chain/README.md, chain/tools/chain.py):
  - append only: nothing is edited or deleted; a correction is a new fact with
    "replaces" and "reason"; a withdrawal is field "retracted" with "replaces";
  - every fact is one statement about one subject from one spot in one public source,
    and passes the same gate (no addresses, no contact details, no home-folder paths);
  - a version carries the hash of the version before it.
Differences, so a zone can grow without limit:
  - fact ids are a tally, "<zone>:<n>" with n in base 36 (1, 2, ... z, 10, ...),
    instead of a 24-digit hash; each version records the first and last n it used;
  - sources can be cited by reference: the exact public file's URL, size and sha256,
    with "by_reference": true and no archive copy (CourtListener's bulk files are 63 GB);
  - sealing reads only that zone's earlier facts, one file at a time.
The first version of a zone records the main chain's head ("anchor") at that moment.

Commands:
  seal    --root DIR --zone Z --facts FILE --sources FILE --label L --agent A [--anchor FILE]
  verify  --root DIR [--zone Z] [--source-dir DIR]   (with --source-dir, also checks every
          pointer against the decompressed source CSVs found there, streaming each once)
  state   --root DIR --zone Z --out FILE             current facts after replacements
"""
import argparse, csv, datetime as dt, gzip, hashlib, io, json, re, sys
from pathlib import Path
from urllib.parse import urlparse

CHAIN_NAME = "judgedjudge.com"

# ---- gate: identical rules to chain/tools/chain.py ----
FORBIDDEN_KEYS = re.compile(r"address|home|residence|street|zip|postal", re.I)
HOME_PATH_RE = re.compile(r"(?:(?<![A-Za-z])[A-Za-z]:[\\/]+(?:Users|Documents and Settings)|(?<![\w.%~/-])/(?:Users|home))[\\/]+[^\\/\s\"'`]+"
                          r"|C--Users-[A-Za-z0-9_.-]+", re.I)
STREET_RE = re.compile(r"\b\d{1,5}\s+(?:[NSEW]\.?\s+)?[A-Z][a-z]+\s+(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Lane|Ln|Dr|Drive)\b")
PUBLIC_SUFFIXES = (".gov", ".us")
PUBLIC_HOSTS = {"www.courtlistener.com": ("",), "courtlistener.com": ("",), "storage.courtlistener.com": ("",),
                "com-courtlistener-storage.s3.amazonaws.com": ("",),
                "com-courtlistener-storage.s3.us-west-2.amazonaws.com": ("/bulk-data/",)}
FIELDS = {"name", "given_name", "family_name", "middle_name", "suffix", "role", "court", "seat", "appointed_by",
          "service_ended", "ended_reason", "link", "cited_source", "other_identifier", "ruling", "recusal",
          "reversal", "retracted"}
B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def b36(n):
    s = ""
    while True:
        n, r = divmod(n, 36)
        s = B36[r] + s
        if n == 0:
            return s


def unb36(s):
    return int(s, 36)


def content_key(f):
    core = {k: f[k] for k in ("subject", "field", "value", "source", "at")}
    for k in ("replaces", "reason"):
        if k in f:
            core[k] = f[k]
    return hashlib.sha256(canon(core).encode()).digest()[:16]


def gate(f):
    bad = []
    if f["field"] not in FIELDS and not f["field"].startswith(("id.", "fjc.", "cl.")):
        bad.append(f"unknown field {f['field']!r}")
    if FORBIDDEN_KEYS.search(f["field"]):
        bad.append(f"forbidden field {f['field']!r}")

    def walk(v, where):
        if isinstance(v, dict):
            for k, x in v.items():
                if FORBIDDEN_KEYS.search(k):
                    bad.append(f"forbidden key {k!r} in {where}")
                walk(x, where)
        elif isinstance(v, list):
            for x in v:
                walk(x, where)
        elif isinstance(v, str):
            for rx, what in ((STREET_RE, "street address"), (HOME_PATH_RE, "home-folder path")):
                if rx.search(v):
                    bad.append(f"{what} in {where}")
    walk(f["value"], "value")
    walk(f.get("at", {}).get("quote", ""), "quote")
    return bad


def publisher_ok(url):
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("https", "http"):
        return False
    if host.endswith(PUBLIC_SUFFIXES):
        return True
    p = PUBLIC_HOSTS.get(host)
    return bool(p) and any(u.path.startswith(x) for x in p)


ZONE_RE = re.compile(r"^(federal|tribal|international|other|[a-z]{2})$")


class Zone:
    def __init__(self, root, zone):
        if not ZONE_RE.match(zone):
            raise SystemExit(f"bad zone name {zone!r}")
        self.root, self.zone = Path(root), zone
        self.d = self.root / "chain" / "zones" / zone

    def head(self):
        p = self.d / "head.json"
        return json.loads(p.read_text()) if p.exists() else None

    def versions(self):
        for p in sorted((self.d / "versions").glob("*.json")):
            yield json.loads(p.read_text())

    def facts_of(self, v):
        b = (self.root / v["facts"]["key"]).read_bytes()
        if sha256(b) != v["facts"]["sha256"]:
            raise SystemExit(f"{self.zone} version {v['version']}: facts file does not match its hash")
        for line in gzip.decompress(b).decode().splitlines():
            if line:
                yield json.loads(line)

    def state(self):
        cur = {}
        for v in self.versions():
            for f in self.facts_of(v):
                if "replaces" in f:
                    cur.pop(f["replaces"], None)
                if f["field"] != "retracted":
                    cur[f["id"]] = f
        return cur


def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def seal(a):
    z = Zone(a.root, a.zone)
    head = z.head()
    n = head["version"] + 1 if head else 1
    sources = json.loads(Path(a.sources).read_text())
    problems = []
    for s in sources:
        if not publisher_ok(s.get("url", "")):
            problems.append(f"source {s.get('id')}: {s.get('url')!r} is not on the public-publisher list")
        if not re.fullmatch(r"[0-9a-f]{64}", s.get("sha256", "")):
            problems.append(f"source {s.get('id')}: needs the sha256 of the exact public file")
    src_ids = {s["id"] for s in sources}
    # what this zone already holds: content keys and the replay state, one facts file at a time
    known, last_tally, cur = set(), 0, {}
    for v in z.versions():
        if v.get("tally"):
            last_tally = max(last_tally, v["tally"][1])
        for f in z.facts_of(v):
            known.add(content_key(f))
            if "replaces" in f:
                cur.pop(f["replaces"], None)
            if f["field"] != "retracted":
                cur[f["id"]] = f
    out, excluded, seen = [], [], set()
    with open(a.facts, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            f = json.loads(line)
            f = {k: f[k] for k in ("subject", "field", "value", "source", "at", "replaces", "reason") if k in f}
            if f.get("source") not in src_ids:
                problems.append(f"facts line {i}: source {f.get('source')!r} is not listed")
                continue
            if "replaces" in f and (f["replaces"] not in cur or not f.get("reason")):
                problems.append(f"facts line {i}: replaces must name a current fact of this zone and give a reason")
                continue
            g = gate(f)
            if g:
                excluded.append({"subject": f["subject"], "field": f["field"], "at": f["at"], "reason": sorted(set(g))})
                continue
            k = content_key(f)
            if k in known or k in seen:
                continue
            seen.add(k)
            out.append(f)
    if problems:
        raise SystemExit("REFUSED, nothing sealed:\n  " + "\n  ".join(problems[:60]))
    first = last_tally + 1
    for j, f in enumerate(out):
        f["id"] = f"{a.zone}:{b36(first + j)}"
    body = "".join(canon(f) + "\n" for f in out).encode()
    gz = gzip.compress(body, 9, mtime=0)
    fkey = f"chain/zones/{a.zone}/facts/{n:06d}.jsonl.gz"
    (z.d / "facts").mkdir(parents=True, exist_ok=True)
    (z.root / fkey).write_bytes(gz)
    cited = sorted({f["source"] for f in out})
    block = {"chain": CHAIN_NAME, "zone": a.zone, "version": n, "label": a.label, "sealed_at": a.sealed_at or now_utc(),
             "agent": a.agent, "prev": head["hash"] if head else None,
             "sources": [s for s in sources if s["id"] in cited],
             "facts": {"key": fkey, "sha256": sha256(gz), "count": len(out),
                       "replacements": sum(1 for f in out if "replaces" in f)},
             "tally": [first, first + len(out) - 1] if out else None,
             "pointers_checked": a.pointers_checked, "notes": a.notes or ""}
    if not head and a.anchor:
        block["anchor"] = json.loads(Path(a.anchor).read_text())
    if excluded:
        block["excluded_by_gate"] = excluded
    block["hash"] = sha256(canon(block).encode())
    (z.d / "versions").mkdir(parents=True, exist_ok=True)
    (z.d / "versions" / f"{n:06d}.json").write_text(json.dumps(block, indent=1, ensure_ascii=False) + "\n")
    (z.d / "head.json").write_text(json.dumps({"chain": CHAIN_NAME, "zone": a.zone, "version": n, "hash": block["hash"],
                                               "key": f"chain/zones/{a.zone}/versions/{n:06d}.json"}, indent=1) + "\n")
    print(json.dumps({"zone": a.zone, "version": n, "facts": len(out), "excluded": len(excluded), "hash": block["hash"][:16]}))


def check_pointers(facts_by_source, sources, source_dir):
    """Stream each decompressed source CSV once and check every fact that points into it."""
    errs = 0
    for sid, facts in facts_by_source.items():
        s = sources[sid]
        p = Path(source_dir) / Path(urlparse(s["url"]).path).name.removesuffix(".bz2")
        if not p.exists():
            print(f"  skipped {len(facts)} pointers into {p.name} (not in --source-dir)")
            continue
        want = {}
        for f in facts:
            want.setdefault(f["at"]["row"], []).append(f)
        d = s.get("dialect", {})
        csv.field_size_limit(2**31 - 1)
        with open(p, encoding="utf-8", newline="") as fh:
            r = csv.reader(fh, escapechar=d.get("escapechar"), doublequote=d.get("doublequote", True))
            ix = {k: i for i, k in enumerate(next(r))}
            for n, row in enumerate(r, 1):
                for f in want.pop(n, ()):
                    if row[ix[f["at"]["column"]]].strip() != f["value"]:
                        errs += 1
                        print(f"  pointer mismatch {f['id']} row {n} {f['at']['column']}")
                if not want:
                    break
        errs += sum(len(v) for v in want.values())
    return errs


def verify(a):
    root = Path(a.root)
    zones = [a.zone] if a.zone else sorted(p.name for p in (root / "chain" / "zones").iterdir() if p.is_dir())
    total = bad = 0
    for zn in zones:
        z = Zone(root, zn)
        prev, tally, by_src, srcs = None, 0, {}, {}
        for v in z.versions():
            body = {k: x for k, x in v.items() if k != "hash"}
            if sha256(canon(body).encode()) != v["hash"]:
                raise SystemExit(f"{zn} version {v['version']}: hash mismatch")
            if v["prev"] != prev:
                raise SystemExit(f"{zn} version {v['version']}: prev does not match")
            for s in v["sources"]:
                srcs[s["id"]] = s
            count = 0
            for f in z.facts_of(v):
                count += 1
                tally += 1
                if f["id"] != f"{zn}:{b36(tally)}":
                    raise SystemExit(f"{zn} version {v['version']}: fact {f['id']} breaks the tally (expected {zn}:{b36(tally)})")
                if gate(f):
                    raise SystemExit(f"{zn}: fact {f['id']} fails the gate")
                if a.source_dir:
                    by_src.setdefault(f["source"], []).append(f)
            if count != v["facts"]["count"]:
                raise SystemExit(f"{zn} version {v['version']}: fact count mismatch")
            prev = v["hash"]
            total += count
        h = z.head()
        if h and h["hash"] != prev:
            raise SystemExit(f"{zn}: head.json does not point at the last version")
        if a.source_dir:
            bad += check_pointers(by_src, srcs, a.source_dir)
        print(f"zone {zn} ok: {h['version'] if h else 0} versions, {tally} facts")
    print(f"zones ok: {len(zones)} zones, {total} facts" + (f", {bad} pointer errors" if a.source_dir else ""))
    if bad:
        raise SystemExit(1)


def state_cmd(a):
    cur = Zone(a.root, a.zone).state()
    with open(a.out, "w") as fh:
        for f in cur.values():
            fh.write(canon(f) + "\n")
    print(len(cur), "current facts")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seal")
    for x in ("--root", "--zone", "--facts", "--sources", "--label", "--agent"):
        s.add_argument(x, required=True)
    s.add_argument("--anchor")
    s.add_argument("--notes")
    s.add_argument("--sealed-at")
    s.add_argument("--pointers-checked", default="no")
    v = sub.add_parser("verify")
    v.add_argument("--root", required=True)
    v.add_argument("--zone")
    v.add_argument("--source-dir")
    st = sub.add_parser("state")
    st.add_argument("--root", required=True)
    st.add_argument("--zone", required=True)
    st.add_argument("--out", required=True)
    a = ap.parse_args()
    {"seal": seal, "verify": verify, "state": state_cmd}[a.cmd](a)


if __name__ == "__main__":
    main()
