"""Stream a URL to stdout using HTTP Range requests, resuming at the exact byte
where a dropped connection stopped, so a long download never corrupts the stream."""
import sys, time, urllib.request
url = sys.argv[1]
req = urllib.request.Request(url, method="HEAD")
total = int(urllib.request.urlopen(req, timeout=60).headers["Content-Length"])
pos, CH, out, fails = 0, 256 * 1024 * 1024, sys.stdout.buffer, 0
while pos < total:
    end = min(pos + CH, total) - 1
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={pos}-{end}"}), timeout=120)
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            out.write(b); pos += len(b)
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
print(f"rangecat done {pos} of {total}", file=sys.stderr)
