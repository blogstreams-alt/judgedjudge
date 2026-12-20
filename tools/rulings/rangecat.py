"""Stream a URL to stdout using HTTP Range requests, resuming at the exact byte
where a dropped connection stopped, so a long download never corrupts the stream."""
import hashlib, os, sys, time, urllib.request
url = sys.argv[1]
req = urllib.request.Request(url, method="HEAD")
total = int(urllib.request.urlopen(req, timeout=60).headers["Content-Length"])
pos, CH, out, fails = 0, 256 * 1024 * 1024, sys.stdout.buffer, 0
h = hashlib.sha256()
shafile = os.environ.get("RANGECAT_SHA")
while pos < total:
    end = min(pos + CH, total) - 1
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={pos}-{end}"}), timeout=120)
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            out.write(b); h.update(b); pos += len(b)
        if pos <= end:
            raise IOError("short read")
        fails = 0
    except Exception as e:
        fails += 1
        print(f"rangecat retry at {pos}: {e}", file=sys.stderr, flush=True)
        if fails > 20:
            sys.exit(1)
        time.sleep(min(60, 2 * fails))
out.flush()
print(f"rangecat done {pos} of {total} sha256 {h.hexdigest()}", file=sys.stderr)
if shafile:
    with open(shafile, "w") as f:
        f.write(f"{h.hexdigest()} {total} {url}\n")
