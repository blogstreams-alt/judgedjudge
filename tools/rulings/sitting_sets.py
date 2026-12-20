"""Work out which judges are sitting and which rows the tagger needs.
Sitting: a position with a court and no date_termination, for a person with no date_dod.
Writes id lists to OUT: sitting_people, clusters, dockets, opinions, plus zones.json (court -> zone)."""
import csv, json, os, sys
from collections import defaultdict
csv.field_size_limit(2**31 - 1)
D, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
rd = lambda p: csv.DictReader(open(p, encoding="utf-8", newline=""), escapechar="\\", doublequote=False)
def tsv(p):
    with open(p, encoding="utf-8", newline="") as f:
        r = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE); h = next(r)
        for row in r:
            if len(row) == len(h): yield dict(zip(h, row))

dead = {r["id"] for r in rd(f"{D}/people_full.csv") if r["date_dod"]}
sitting = set()
for r in rd(f"{D}/positions.csv"):
    if r["court_id"] and r["person_id"] and not r["date_termination"] and r["person_id"] not in dead:
        sitting.add(int(r["person_id"]))
clusters, opinions = set(), set()
for r in tsv(f"{D}/panel.tsv"):
    if int(r["person_id"]) in sitting: clusters.add(int(r["opinioncluster_id"]))
joined = defaultdict(list)
for r in tsv(f"{D}/joined.tsv"):
    if int(r["person_id"]) in sitting: joined[int(r["opinion_id"])].append(int(r["person_id"]))
for r in tsv(f"{D}/opinions.tsv"):
    a = r["author_id"]; oid = int(r["id"])
    if (a and int(a) in sitting) or oid in joined:
        opinions.add(oid)
        if r["cluster_id"]: clusters.add(int(r["cluster_id"]))
dockets = set()
for r in tsv(f"{D}/clusters.tsv"):
    if int(r["id"]) in clusters and r["docket_id"]: dockets.add(int(r["docket_id"]))
# court -> zone: federal courts are one zone, each state is its own zone
FED = {"F", "FD", "FB", "FS", "FBP", "MA"}
state_of = defaultdict(set)
for r in rd(f"{D}/courthouses.csv"):
    if r["state"]: state_of[r["court_id"]].add(r["state"].lower())
zones = {}
for c in rd(f"{D}/courts_full.csv"):
    j = c["jurisdiction"]
    st = sorted(state_of.get(c["id"], ()))
    if j in FED: z = "federal"
    elif j.startswith("T"): z = "tribal"
    elif j == "I": z = "international"
    elif len(st) == 1: z = st[0]
    elif j == "C": z = "federal"
    else: z = "other"
    zones[c["id"]] = z
for name, s in (("sitting_people", sitting), ("clusters", clusters), ("dockets", dockets), ("opinions", opinions)):
    open(f"{OUT}/{name}.txt", "w").write("\n".join(map(str, sorted(s))) + "\n")
json.dump(zones, open(f"{OUT}/zones.json", "w"), indent=0, sort_keys=True)
from collections import Counter
print(json.dumps({"sitting": len(sitting), "clusters": len(clusters), "dockets": len(dockets), "opinions": len(opinions),
                  "zones": Counter(zones.values()).most_common(8)}))
