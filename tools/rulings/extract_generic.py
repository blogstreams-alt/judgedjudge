"""Read a CourtListener CSV (decompressed) from stdin; write chosen columns as TSV.
Usage: extract_generic.py col1,col2,...  [--only-ids FILE --id-col COL]"""
import csv, sys
csv.field_size_limit(2**31 - 1)
cols = sys.argv[1].split(",")
only = None; idcol = None
if "--only-ids" in sys.argv:
    only = set(int(x) for x in open(sys.argv[sys.argv.index("--only-ids") + 1]) if x.strip())
    idcol = sys.argv[sys.argv.index("--id-col") + 1]
r = csv.reader(sys.stdin, escapechar="\\", doublequote=False)
head = next(r); ix = {k: i for i, k in enumerate(head)}
sel = [ix[c] for c in cols]
ii = ix[idcol] if idcol else None
clean = lambda s: s.replace("\t", " ").replace("\n", " ").replace("\r", " ")
rownum = "--rownum" in sys.argv
sys.stdout.write("\t".join((["row"] if rownum else []) + cols) + "\n")
n = bad = kept = 0
for row in r:
    n += 1
    if len(row) != len(head):
        bad += 1; continue
    if only is not None:
        try:
            if int(row[ii]) not in only: continue
        except ValueError:
            continue
    sys.stdout.write("\t".join(([str(n)] if rownum else []) + [clean(row[i]) for i in sel]) + "\n"); kept += 1
    if n % 2000000 == 0: print("rows", n, "kept", kept, "bad", bad, file=sys.stderr, flush=True)
print("done rows", n, "kept", kept, "bad", bad, file=sys.stderr)
