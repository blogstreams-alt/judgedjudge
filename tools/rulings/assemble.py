"""Turn the tag passes' facts into one facts file per zone, ready for chain_zones.py seal.
  assemble.py FACTSDIR SETSDIR OUTDIR [--release 2026-09-30] [--only-people 3200,1213] [--root CHAINROOT]
With --root, facts whose subject and field already hold the same value in that zone's current
state are dropped, and a changed value becomes a replacement of the current fact (the adder).
Writes OUTDIR/<zone>.facts.jsonl and OUTDIR/sources.json."""
import argparse, json, os, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chain_zones as cz

FILES = {  # bulk file name -> title
    "opinion-clusters": "CourtListener bulk data: opinion clusters (one row per ruling)",
    "dockets": "CourtListener bulk data: dockets",
    "opinions": "CourtListener bulk data: opinions (one row per opinion in a ruling)",
    "search_opinioncluster_panel": "CourtListener bulk data: judges on each ruling's panel",
    "search_opinion_joined_by": "CourtListener bulk data: judges who joined each opinion",
    "people-db-positions": "CourtListener bulk data: judges' positions",
    "people-db-people": "CourtListener bulk data: people (judges)",
}

ap = argparse.ArgumentParser()
ap.add_argument("factsdir"); ap.add_argument("setsdir"); ap.add_argument("outdir")
ap.add_argument("--release", default="2026-09-30")
ap.add_argument("--only-people")
ap.add_argument("--root")
a = ap.parse_args()
os.makedirs(a.outdir, exist_ok=True)
zones = json.load(open(f"{a.setsdir}/zones.json"))

sources = {}
for name, title in FILES.items():
    sha, size, url = open(f"{a.factsdir}/{name}.sha").read().split()
    sources[name] = {"id": "s:" + sha[:16], "sha256": sha, "bytes": int(size), "kind": "csv", "compression": "bz2",
                     "dialect": {"escapechar": "\\", "doublequote": False}, "by_reference": True, "archive_key": None,
                     "url": url, "publisher": "CourtListener (Free Law Project)", "release": a.release, "title": title}

def load(name):
    with open(f"{a.factsdir}/{name}.facts.jsonl", encoding="utf-8") as fh:
        for line in fh:
            f = json.loads(line); f["source"] = sources[name]["id"]; yield f

facts = {n: list(load(n)) for n in FILES}
val = lambda name, field: {f["subject"]: f["value"] for f in facts[name] if f["field"] == field}
docket_court = val("dockets", "cl.court_id")
cluster_docket = val("opinion-clusters", "cl.docket_id")
opinion_cluster = val("opinions", "cl.cluster_id")
pos_person = val("people-db-positions", "cl.person_id")
pos_court = val("people-db-positions", "cl.court_id")
person_zones = defaultdict(set)
for s, p in pos_person.items():
    person_zones[p].add(zones.get(pos_court.get(s, ""), "other"))

def zone_of(z):
    kind, key = z
    if kind == "court":
        return {zones.get(key, "other")}
    if kind == "docket":
        return {zones.get(docket_court.get(f"cl-docket:{key}", ""), "other")}
    if kind == "cluster":
        return zone_of(["docket", cluster_docket.get(f"cl-ruling:{key}")])
    if kind == "opinion":
        return zone_of(["cluster", opinion_cluster.get(f"cl-opinion:{key}")])
    if kind == "person":
        return person_zones.get(str(key), {"other"})
    raise ValueError(kind)

keep = None
if a.only_people:  # a sample: only these judges and the rows about them
    ppl = set(a.only_people.split(","))
    cl, op = set(), set()
    for f in facts["search_opinioncluster_panel"]:
        if f["value"] in ppl: cl.add(f["subject"])
    for f in facts["search_opinion_joined_by"]:
        if f["value"] in ppl: op.add(f["subject"])
    for f in facts["opinions"]:
        if f["field"] == "cl.author_id" and f["value"] in ppl: op.add(f["subject"])
    cl |= {"cl-ruling:" + opinion_cluster[o] for o in op if o in opinion_cluster}
    dk = {"cl-docket:" + cluster_docket[c] for c in cl if c in cluster_docket}
    ps = {s for s, p in pos_person.items() if p in ppl}
    def keep(f, name):
        s = f["subject"]
        if name == "search_opinioncluster_panel": return f["value"] in ppl
        if name == "search_opinion_joined_by": return f["value"] in ppl
        return s in cl or s in op or s in dk or s in ps or s in {"cl-person:" + p for p in ppl}

out = defaultdict(list)
for name, fs in facts.items():
    for f in fs:
        if keep and not keep(f, name):
            continue
        z = f.pop("z")
        for zn in zone_of(z):
            out[zn].append(f)

stats = {}
for zn, fs in sorted(out.items()):
    if a.root:  # adder: skip what the zone already says, replace what changed
        cur = cz.Zone(a.root, zn).state() if (cz.Zone(a.root, zn).d / "head.json").exists() else {}
        by_sf = {(f["subject"], f["field"]): f for f in cur.values() if not f["field"].endswith("_person_id")}
        have = {(f["subject"], f["field"], f["value"]) for f in cur.values()}
        new = []
        for f in fs:
            if (f["subject"], f["field"], f["value"]) in have:
                continue
            old = by_sf.get((f["subject"], f["field"]))
            if old is not None:
                f["replaces"], f["reason"] = old["id"], f"CourtListener's {a.release} release changed this cell"
            new.append(f)
        fs = new
    with open(f"{a.outdir}/{zn}.facts.jsonl", "w", encoding="utf-8") as fh:
        for f in fs:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")
    stats[zn] = len(fs)
json.dump(list(sources.values()), open(f"{a.outdir}/sources.json", "w"), indent=1)
print(json.dumps({"zones": len(stats), "facts": sum(stats.values()), "top": sorted(stats.items(), key=lambda x: -x[1])[:6]}))
