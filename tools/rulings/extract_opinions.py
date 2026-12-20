"""Read the CourtListener opinions CSV from stdin (already decompressed) and
write a small TSV with only the fields needed: opinion id, cluster id, author id,
type, per_curiam, author_str, joined_by_str, download_url. No opinion text is kept."""
import csv, sys
csv.field_size_limit(2**31 - 1)
r = csv.reader(sys.stdin, escapechar="\\", doublequote=False)
head = next(r); ix = {k: i for i, k in enumerate(head)}
cols = ["id", "cluster_id", "author_id", "type", "per_curiam", "author_str", "joined_by_str", "download_url"]
sel = [ix[c] for c in cols]
out = sys.stdout
out.write("\t".join(cols) + "\n")
n = bad = 0
clean = lambda s: s.replace("\t", " ").replace("\n", " ").replace("\r", " ")
for row in r:
    if len(row) != len(head):
        bad += 1; continue
    out.write("\t".join(clean(row[i]) for i in sel) + "\n")
    n += 1
    if n % 500000 == 0:
        print("opinions", n, "bad", bad, file=sys.stderr, flush=True)
print("done opinions", n, "bad", bad, file=sys.stderr)
