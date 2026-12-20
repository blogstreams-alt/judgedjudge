"""Replay the zone chains into the site's data, which is only ever a cache of the chain.
  replay.py CHAINROOT OUTDIR
Writes, under OUTDIR/files/:
  rulings/v2/judges/<person_id>.json.gz   each sitting judge's rulings, built from the chain
  rulings/v2/active.json                  the active set: sitting judges, their positions and zones
  rulings/v2/index.json                   one entry per active judge, with counts
and OUTDIR/sql/*.sql for the D1 table judge_ruling_files (rebuilt from the chain).
Also writes OUTDIR/sets/active_positions.txt and active_people.txt for the retirer."""
import gzip, json, os, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chain_zones as cz
from pathlib import Path

root, out = sys.argv[1], Path(sys.argv[2])
zroot = Path(root) / "chain" / "zones"
attrs = defaultdict(dict)          # subject -> field -> value (single-valued fields)
panel = defaultdict(set)           # ruling -> person ids
joined = defaultdict(set)          # opinion -> person ids
zone_of = {}
for zd in sorted(p for p in zroot.iterdir() if p.is_dir()):
    for f in cz.Zone(root, zd.name).state().values():
        s, fld, v = f["subject"], f["field"], f["value"]
        if fld == "cl.panel_person_id":
            panel[s].add(v)
        elif fld == "cl.joined_by_person_id":
            joined[s].add(v)
        else:
            attrs[s][fld] = v
        zone_of.setdefault(s, zd.name)

# active set: a position with a court and no termination, held by a person with no date of death
active_pos = defaultdict(list)
for s, a in attrs.items():
    if s.startswith("cl-position:") and a.get("cl.court_id") and "cl.date_termination" not in a:
        pid = a.get("cl.person_id")
        if pid and "cl.date_dod" not in attrs.get(f"cl-person:{pid}", {}):
            active_pos[pid].append({"position": s.split(":")[1], "court_id": a["cl.court_id"], "zone": zone_of[s],
                                    "job_title": a.get("cl.job_title", ""), "started": a.get("cl.date_start", ""),
                                    "senior_since": a.get("cl.date_retirement", "")})

roles = defaultdict(lambda: defaultdict(set))  # person -> ruling -> roles
for r, ps in panel.items():
    for p in ps:
        roles[p][r].add("panel")
types = defaultdict(dict)
for s, a in attrs.items():
    if s.startswith("cl-opinion:") and a.get("cl.cluster_id"):
        r = "cl-ruling:" + a["cl.cluster_id"]
        if a.get("cl.author_id"):
            roles[a["cl.author_id"]][r].add("author")
            types[a["cl.author_id"]][r] = (a.get("cl.type", ""), a.get("cl.per_curiam", ""))
        for p in joined.get(s, ()):
            roles[p][r].add("joined")

FIELDS = ["cluster_id", "date_filed", "case_name", "court_id", "docket_number", "status", "cited_by", "outcome",
          "supreme_court_votes", "roles", "opinion_type", "per_curiam", "source_link"]
jdir = out / "files" / "rulings" / "v2" / "judges"
jdir.mkdir(parents=True, exist_ok=True)
index = []
for pid in sorted(active_pos, key=int):
    pa = attrs.get(f"cl-person:{pid}", {})
    name = " ".join(x for x in (pa.get("cl.name_first"), pa.get("cl.name_middle"), pa.get("cl.name_last")) if x)
    if pa.get("cl.name_suffix"):
        name += ", " + pa["cl.name_suffix"]
    rows = []
    for r, rs in roles.get(pid, {}).items():
        a = attrs.get(r, {})
        d = attrs.get("cl-docket:" + a.get("cl.docket_id", ""), {})
        votes = f"{a['cl.scdb_votes_majority']}-{a.get('cl.scdb_votes_minority', '')}" if a.get("cl.scdb_votes_majority") else ""
        t, pc = types[pid].get(r, ("", ""))
        cid = r.split(":")[1]
        rows.append([int(cid), a.get("cl.date_filed", ""), a.get("cl.case_name") or a.get("cl.case_name_short", ""),
                     d.get("cl.court_id", ""), d.get("cl.docket_number", ""), a.get("cl.precedential_status", ""),
                     int(a["cl.citation_count"]) if a.get("cl.citation_count", "").isdigit() else None,
                     a.get("cl.disposition", ""), votes, ",".join(sorted(rs)), t, pc,
                     f"https://www.courtlistener.com/opinion/{cid}/{a.get('cl.slug') or 'x'}/"])
    rows.sort(key=lambda x: (x[1], x[0]), reverse=True)
    doc = {"person_id": int(pid), "name": name, "positions": active_pos[pid], "source": "replay of chain/zones",
           "fields": FIELDS, "rulings": rows}
    gz = gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0)
    (jdir / f"{pid}.json.gz").write_bytes(gz)
    dates = [x[1] for x in rows if x[1]]
    nr = defaultdict(int)
    for x in rows:
        for k in x[9].split(","):
            if k: nr[k] += 1
    index.append({"person_id": int(pid), "name": name, "rulings": len(rows), "panel": nr["panel"], "author": nr["author"],
                  "joined": nr["joined"], "first_date": min(dates) if dates else "", "last_date": max(dates) if dates else "",
                  "courts": ",".join(sorted({p["court_id"] for p in active_pos[pid]})),
                  "zones": ",".join(sorted({p["zone"] for p in active_pos[pid]})),
                  "file": f"rulings/v2/judges/{pid}.json.gz", "bytes": len(gz)})
v2 = out / "files" / "rulings" / "v2"
(v2 / "index.json").write_text(json.dumps({"source": "replay of chain/zones", "judges": index}, ensure_ascii=False, separators=(",", ":")))
(v2 / "active.json").write_text(json.dumps({pid: active_pos[pid] for pid in sorted(active_pos, key=int)}, separators=(",", ":")))
sets = out / "sets"; sets.mkdir(parents=True, exist_ok=True)
(sets / "active_positions.txt").write_text("".join(p["position"] + "\n" for v in active_pos.values() for p in v))
(sets / "active_people.txt").write_text("".join(p + "\n" for p in active_pos))
# D1 lookup table, rebuilt from the replay
cols = ["person_id", "name", "rulings", "panel", "author", "joined", "first_date", "last_date", "courts", "zones", "file", "bytes"]
q = lambda v: str(v) if isinstance(v, int) else ("NULL" if v == "" else "'" + str(v).replace("'", "''") + "'")
pieces = ["DROP TABLE IF EXISTS judge_ruling_files;\nCREATE TABLE judge_ruling_files (person_id INTEGER PRIMARY KEY, name TEXT, rulings INTEGER, "
          "panel INTEGER, author INTEGER, joined INTEGER, first_date TEXT, last_date TEXT, courts TEXT, zones TEXT, file TEXT, bytes INTEGER);\n"]
head, cur, size = f"INSERT INTO judge_ruling_files ({','.join(cols)}) VALUES ", [], 0
for rec in index:
    v = "(" + ",".join(q(rec[c]) for c in cols) + ")"
    if cur and size + len(v) > 85000:
        pieces.append(head + ",".join(cur) + ";\n"); cur, size = [], 0
    cur.append(v); size += len(v) + 1
if cur:
    pieces.append(head + ",".join(cur) + ";\n")
pieces.append("CREATE INDEX IF NOT EXISTS jrf_name ON judge_ruling_files(name);\n")
(out / "sql").mkdir(parents=True, exist_ok=True)
for i, p in enumerate(pieces):
    (out / "sql" / f"sql_{i:04d}.sql").write_text(p)
print(json.dumps({"active_judges": len(active_pos), "with_rulings": sum(1 for r in index if r["rulings"]),
                  "rulings_links": sum(r["rulings"] for r in index)}))
