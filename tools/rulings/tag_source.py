"""Stream one CourtListener bulk CSV (decompressed, on stdin) and write one fact per cell the
tag scheme needs, for the rows that concern sitting judges. Values are the exact cells, and each
fact points at its row (1 = first data row, CourtListener's dialect) and column.
  tag_source.py MODE SETS_DIR > facts.jsonl
MODE: clusters, dockets, opinions, panel, joined, positions, people,
      retire-positions, retire-people (the retirer; need active_positions / active_people)"""
import csv, json, sys
csv.field_size_limit(2**31 - 1)
mode, S = sys.argv[1], sys.argv[2]
ids = lambda n: {int(x) for x in open(f"{S}/{n}.txt") if x.strip()}
r = csv.reader(sys.stdin, escapechar="\\", doublequote=False)
head = next(r); ix = {k: i for i, k in enumerate(head)}
out = sys.stdout
n = kept = 0

def emit(subject, col, row, zkey, field=None):
    v = row[ix[col]].strip()
    if v == "":
        return
    out.write(json.dumps({"subject": subject, "field": field or "cl." + col, "value": v,
                          "at": {"kind": "csv", "row": n, "column": col}, "z": zkey}, ensure_ascii=False) + "\n")

def num(row, col):
    try:
        return int(row[ix[col]])
    except ValueError:
        return None

if mode == "clusters":
    want = ids("clusters")
    def handle(row):
        cid = num(row, "id")
        if cid not in want: return False
        z = ["docket", num(row, "docket_id")]
        s = f"cl-ruling:{cid}"
        for c in ("date_filed", "docket_id", "slug", "precedential_status", "citation_count", "disposition",
                  "scdb_votes_majority", "scdb_votes_minority"):
            emit(s, c, row, z)
        emit(s, "case_name" if row[ix["case_name"]].strip() else "case_name_short", row, z)
        return True
elif mode == "dockets":
    want = ids("dockets")
    def handle(row):
        did = num(row, "id")
        if did not in want: return False
        z = ["court", row[ix["court_id"]]]
        for c in ("court_id", "docket_number"):
            emit(f"cl-docket:{did}", c, row, z)
        return True
elif mode == "opinions":
    want = ids("opinions")
    def handle(row):
        oid = num(row, "id")
        if oid not in want: return False
        z = ["cluster", num(row, "cluster_id")]
        for c in ("cluster_id", "author_id", "type", "per_curiam"):
            emit(f"cl-opinion:{oid}", c, row, z)
        return True
elif mode == "panel":
    sit, cl = ids("sitting_people"), ids("clusters")
    def handle(row):
        cid, pid = num(row, "opinioncluster_id"), num(row, "person_id")
        if pid not in sit or cid not in cl: return False
        emit(f"cl-ruling:{cid}", "person_id", row, ["cluster", cid], field="cl.panel_person_id")
        return True
elif mode == "joined":
    sit, op = ids("sitting_people"), ids("opinions")
    def handle(row):
        oid, pid = num(row, "opinion_id"), num(row, "person_id")
        if pid not in sit or oid not in op: return False
        emit(f"cl-opinion:{oid}", "person_id", row, ["opinion", oid], field="cl.joined_by_person_id")
        return True
elif mode == "positions":
    sit = ids("sitting_people")
    def handle(row):
        pid = num(row, "person_id")
        if pid not in sit or not row[ix["court_id"]] or row[ix["date_termination"]]: return False
        z = ["court", row[ix["court_id"]]]
        for c in ("person_id", "court_id", "position_type", "job_title", "date_start", "date_retirement", "how_selected"):
            emit(f"cl-position:{num(row, 'id')}", c, row, z)
        return True
elif mode == "people":
    sit = ids("sitting_people")
    def handle(row):
        pid = num(row, "id")
        if pid not in sit: return False
        for c in ("name_first", "name_middle", "name_last", "name_suffix", "date_dod"):
            emit(f"cl-person:{pid}", c, row, ["person", pid])
        return True
elif mode == "retire-positions":  # the retirer: positions on the chain that have since ended
    act = ids("active_positions")
    def handle(row):
        if num(row, "id") not in act or not row[ix["date_termination"]]: return False
        z = ["court", row[ix["court_id"]]]
        for c in ("date_termination", "termination_reason"):
            emit(f"cl-position:{num(row, 'id')}", c, row, z)
        return True
elif mode == "retire-people":  # the retirer: active judges who have died
    act = ids("active_people")
    def handle(row):
        pid = num(row, "id")
        if pid not in act or not row[ix["date_dod"]]: return False
        emit(f"cl-person:{pid}", "date_dod", row, ["person", pid])
        return True
else:
    sys.exit("unknown mode")

for row in r:
    n += 1
    if len(row) != len(head):
        print("bad row", n, file=sys.stderr); continue
    if handle(row): kept += 1
    if n % 5_000_000 == 0: print(mode, "rows", n, "kept", kept, file=sys.stderr, flush=True)
print(f"done {mode} rows {n} kept {kept}", file=sys.stderr)
