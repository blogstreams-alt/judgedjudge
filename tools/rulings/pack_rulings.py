"""Pack CourtListener rulings into one gzipped JSON file per judge, plus a small
lookup table for the search database (D1).

Inputs (TSV files written by fetch_all.sh and the opinions extract, in DATADIR):
  panel.tsv     opinioncluster_id, person_id          judges who sat on a ruling
  opinions.tsv  id, cluster_id, author_id, type, ...  opinions and who wrote them
  joined.tsv    opinion_id, person_id                 judges who joined an opinion
  clusters.tsv  id, date_filed, case_name, case_name_short, docket_id, slug, precedential_status
  dockets.tsv   id, court_id, docket_number
  people.tsv    id, name_first, name_middle, name_last, name_suffix, slug

Output in OUTDIR:
  files/rulings/v1/judges/<person_id>.json.gz   one per judge
  files/rulings/v1/index.json                   every judge with a file, with counts
  bundles/bundle_NNNN.bin                       the files above, packed for upload
  sql/sql_NNNN.sql                              the lookup table, in pieces under 90 KB
  hashes.json                                   SHA-256 of every bundle and SQL piece
  manifest.json                                 bundle names and sizes, SQL piece names, for ingest-worker.js

Only structural fields are kept: ruling id, date filed, case name, court, docket
number, how the judge is linked (sat on the panel, wrote an opinion, joined one),
and links to the source. No opinion text, no addresses, no tags.
"""
import csv, gzip, hashlib, json, os, struct, sys
from collections import defaultdict

csv.field_size_limit(2**31 - 1)
REL = os.environ.get("REL", "2026-09-30")
PREFIX = "rulings/v1/"
FIELDS = ["cluster_id", "date_filed", "case_name", "court_id", "docket_number", "roles", "courtlistener_url", "source_download_url"]
ROLE = {"p": "panel", "a": "author", "j": "joined"}


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        r = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        head = next(r)
        ix = {k: i for i, k in enumerate(head)}
        for row in r:
            if len(row) == len(head):
                yield ix, row


def toint(s):
    try:
        return int(s)
    except ValueError:
        return None


def main(datadir, outdir):
    links = defaultdict(set)  # (cluster_id, person_id) -> roles
    for ix, r in rows(os.path.join(datadir, "panel.tsv")):
        c, p = toint(r[0]), toint(r[1])
        if c and p:
            links[(c, p)].add("p")
    print("panel links", len(links), file=sys.stderr)

    op_cluster = {}
    joined = defaultdict(list)
    for ix, r in rows(os.path.join(datadir, "joined.tsv")):
        o, p = toint(r[0]), toint(r[1])
        if o and p:
            joined[o].append(p)
    download = {}
    n_auth = 0
    for ix, r in rows(os.path.join(datadir, "opinions.tsv")):
        oid, cid, aid = toint(r[ix["id"]]), toint(r[ix["cluster_id"]]), toint(r[ix["author_id"]])
        if not cid:
            continue
        url = r[ix["download_url"]].strip()
        if url.startswith(("http://", "https://")) and cid not in download:
            download[cid] = url
        if aid:
            links[(cid, aid)].add("a"); n_auth += 1
        if oid in joined:
            for p in joined[oid]:
                links[(cid, p)].add("j")
    print("authored opinions", n_auth, "links now", len(links), file=sys.stderr)

    want = {c for c, _ in links}
    clusters = {}
    for ix, r in rows(os.path.join(datadir, "clusters.tsv")):
        cid = toint(r[ix["id"]])
        if cid in want:
            name = r[ix["case_name"]] or r[ix["case_name_short"]]
            clusters[cid] = (r[ix["date_filed"]], name, toint(r[ix["docket_id"]]), r[ix["slug"]])
    print("rulings found", len(clusters), "of", len(want), file=sys.stderr)

    dockets = {}
    for ix, r in rows(os.path.join(datadir, "dockets.tsv")):
        dockets[toint(r[0])] = (r[1], r[2])

    people = {}
    for ix, r in rows(os.path.join(datadir, "people.tsv")):
        parts = [r[ix["name_first"]], r[ix["name_middle"]], r[ix["name_last"]]]
        name = " ".join(x for x in parts if x)
        if r[ix["name_suffix"]]:
            name += ", " + r[ix["name_suffix"]]
        people[toint(r[ix["id"]])] = name

    by_judge = defaultdict(list)
    for (c, p), roles in links.items():
        if c in clusters:
            by_judge[p].append((c, "".join(sorted(roles))))
    print("judges with rulings", len(by_judge), file=sys.stderr)

    fdir = os.path.join(outdir, "files", PREFIX, "judges")
    os.makedirs(fdir, exist_ok=True)
    index, sql_rows, files = [], [], []
    for p in sorted(by_judge):
        out = []
        courts = defaultdict(int)
        for c, roles in by_judge[p]:
            date, name, did, slug = clusters[c]
            court, dn = dockets.get(did, ("", ""))
            if court:
                courts[court] += 1
            out.append([c, date, name, court, dn,
                        ",".join(ROLE[x] for x in roles),
                        f"https://www.courtlistener.com/opinion/{c}/{slug or 'x'}/",
                        download.get(c, "")])
        out.sort(key=lambda x: (x[1], x[0]), reverse=True)
        doc = {"person_id": p, "name": people.get(p, ""),
               "source": f"CourtListener bulk data, {REL} release",
               "fields": FIELDS, "rulings": out}
        raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
        gz = gzip.compress(raw, 9, mtime=0)
        key = f"{PREFIX}judges/{p}.json.gz"
        with open(os.path.join(fdir, f"{p}.json.gz"), "wb") as f:
            f.write(gz)
        files.append((key, gz))
        dates = [x[1] for x in out if x[1]]
        top = ",".join(k for k, _ in sorted(courts.items(), key=lambda kv: -kv[1])[:5])
        nroles = defaultdict(int)
        for x in out:
            for role in x[5].split(","):
                nroles[role] += 1
        rec = {"person_id": p, "name": people.get(p, ""), "rulings": len(out),
               "panel": nroles["panel"], "author": nroles["author"], "joined": nroles["joined"],
               "first_date": min(dates) if dates else "", "last_date": max(dates) if dates else "",
               "courts": top, "file": key, "bytes": len(gz)}
        index.append(rec)
        sql_rows.append(rec)

    idx = json.dumps({"source": f"CourtListener bulk data, {REL} release", "judges": index},
                     ensure_ascii=False, separators=(",", ":")).encode()
    with open(os.path.join(outdir, "files", PREFIX, "index.json"), "wb") as f:
        f.write(idx)
    files.append((PREFIX + "index.json", idx))

    hashes = {"bundles": [], "sql": []}
    bdir = os.path.join(outdir, "bundles"); os.makedirs(bdir, exist_ok=True)
    cur, size, nb = [], 0, 0

    def flush():
        nonlocal cur, size, nb
        if not cur:
            return
        blob = b"".join(cur)
        path = os.path.join(bdir, f"bundle_{nb:04d}.bin")
        with open(path, "wb") as f:
            f.write(blob)
        hashes["bundles"].append([os.path.basename(path), len(blob), hashlib.sha256(blob).hexdigest(), len(cur)])
        nb += 1; cur, size = [], 0

    for key, data in files:
        k = key.encode()
        entry = struct.pack(">I", len(k)) + k + struct.pack(">I", len(data)) + data
        if cur and (size + len(entry) > 2_000_000 or len(cur) >= 300):
            flush()
        cur.append(entry); size += len(entry)
    flush()

    sdir = os.path.join(outdir, "sql"); os.makedirs(sdir, exist_ok=True)
    cols = ["person_id", "name", "rulings", "panel", "author", "joined", "first_date", "last_date", "courts", "file", "bytes"]
    schema = ("DROP TABLE IF EXISTS judge_ruling_files;\n"
              "CREATE TABLE judge_ruling_files (person_id INTEGER PRIMARY KEY, name TEXT, rulings INTEGER, panel INTEGER, "
              "author INTEGER, joined INTEGER, first_date TEXT, last_date TEXT, courts TEXT, file TEXT, bytes INTEGER);\n")

    def q(v):
        if isinstance(v, int):
            return str(v)
        return "'" + str(v).replace("'", "''") + "'" if v != "" else "NULL"

    pieces, stmt = [schema], []
    head = f"INSERT INTO judge_ruling_files ({','.join(cols)}) VALUES "
    cur_len = len(head)
    for rec in sql_rows:
        v = "(" + ",".join(q(rec[c]) for c in cols) + ")"
        if stmt and cur_len + len(v) > 85_000:
            pieces.append(head + ",".join(stmt) + ";\n"); stmt, cur_len = [], len(head)
        stmt.append(v); cur_len += len(v) + 1
    if stmt:
        pieces.append(head + ",".join(stmt) + ";\n")
    pieces.append("CREATE INDEX IF NOT EXISTS jrf_name ON judge_ruling_files(name);\n")
    for i, s in enumerate(pieces):
        b = s.encode()
        path = os.path.join(sdir, f"sql_{i:04d}.sql")
        with open(path, "wb") as f:
            f.write(b)
        hashes["sql"].append([os.path.basename(path), hashlib.sha256(b).hexdigest()])
    with open(os.path.join(outdir, "hashes.json"), "w") as f:
        json.dump(hashes, f, indent=1)
    man = {"release": REL, "bundles": [[b[0], b[1]] for b in hashes["bundles"]], "sql": [x[0] for x in hashes["sql"]]}
    with open(os.path.join(outdir, "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
    total_links = sum(len(v) for v in by_judge.values())
    print(json.dumps({"rulings": len(clusters), "judges": len(by_judge), "links": total_links,
                      "files_bytes": sum(len(d) for _, d in files), "bundles": nb,
                      "sql_pieces": len(pieces)}), file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
