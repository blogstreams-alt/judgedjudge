// Temporary Worker that loads zone-chain files and the data replayed from them into R2 (DATA),
// and rebuilds the D1 lookup table (DB). It runs only on cron triggers and has no public route.
// It reads bundles, SQL pieces and manifest.json from SRC_BASE, a commit-pinned raw GitHub URL,
// so the files it reads cannot change. Progress is kept in R2 at work/ingest/lane-<n>.json.
//
// Each cron expression is one lane; lane n loads bundles whose index % LANES == n.
// Keys must start with "chain/zones/" or "rulings/". A file under chain/ is never overwritten:
// if it exists with the same size it counts as already loaded (a retried run), otherwise the
// lane stops with an error. Each zone's head.json is written last, by lane 0, once every lane
// is done, and only if the zone's current head is still the one the new versions were built on
// ("expect" in the manifest); otherwise someone else sealed first and nothing is moved.
// Then lane 0 runs the SQL pieces. Delete the Worker when lane 0 says done.
const CRONS = ["* * * * *", "*/1 * * * *", "0-59 * * * *", "0-59/1 * * * *", "*/1 0-23 * * *"];
const LANES = CRONS.length;
const PREFIXES = ["chain/zones/", "rulings/"];

async function getJSON(env, key, dflt) {
  const o = await env.DATA.get(key);
  return o ? await o.json() : dflt;
}

async function loadBundle(env, url, expectBytes) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`fetch ${res.status} ${url}`);
  const ab = await res.arrayBuffer();
  if (ab.byteLength !== expectBytes) throw new Error(`size ${ab.byteLength} != ${expectBytes}`);
  const buf = new Uint8Array(ab), dv = new DataView(ab), dec = new TextDecoder();
  let off = 0, n = 0;
  while (off < buf.length) {
    const kl = dv.getUint32(off); off += 4;
    const k = dec.decode(buf.subarray(off, off + kl)); off += kl;
    const dl = dv.getUint32(off); off += 4;
    const data = buf.subarray(off, off + dl); off += dl;
    if (!PREFIXES.some((p) => k.startsWith(p)) || k.includes("..") || k.endsWith("/head.json")) throw new Error("bad key " + k);
    if (k.startsWith("chain/")) {
      const have = await env.DATA.head(k);
      if (have) {
        if (have.size === dl) { n++; continue; }
        throw new Error("refusing to overwrite " + k);
      }
    }
    const ct = k.endsWith(".gz") ? "application/gzip" : "application/json";
    await env.DATA.put(k, data, { httpMetadata: { contentType: ct } });
    n++;
  }
  return n;
}

export default {
  async scheduled(event, env, ctx) {
    const lane = CRONS.indexOf(event.cron);
    if (lane < 0) return;
    const stateKey = `work/ingest/lane-${lane}.json`;
    const st = await getJSON(env, stateKey, { pos: 0, heads: false, sql: 0, objects: 0, done: false, errors: [] });
    if (st.done) return;
    try {
      const man = await (await fetch(env.SRC_BASE + "ingest/manifest.json")).json();
      const mine = man.bundles.filter((_, i) => i % LANES === lane);
      if (st.pos < mine.length) {
        const [name, bytes] = mine[st.pos];
        st.objects += await loadBundle(env, env.SRC_BASE + "ingest/bundles/" + name, bytes);
        st.pos++;
      } else if (lane !== 0) {
        st.done = true;
      } else if (!st.heads) {
        for (let l = 1; l < LANES; l++) {
          const o = await getJSON(env, `work/ingest/lane-${l}.json`, null);
          if (!o || !o.done) throw new Error(`waiting for lane ${l}`);
        }
        const blocked = [];
        for (const h of man.heads) {
          const cur = await getJSON(env, h.key, null);
          if ((cur ? cur.hash : null) !== h.expect) blocked.push(h.key);
        }
        if (blocked.length) throw new Error("heads moved, nothing switched: " + blocked.join(" "));
        for (const h of man.heads) {
          await env.DATA.put(h.key, JSON.stringify(h.body, null, 1) + "\n", { httpMetadata: { contentType: "application/json" } });
        }
        st.heads = true;
      } else if (st.sql < man.sql.length) {
        for (let i = 0; i < 3 && st.sql < man.sql.length; i++) {
          const sql = await (await fetch(env.SRC_BASE + "ingest/sql/" + man.sql[st.sql])).text();
          await env.DB.exec(sql);
          st.sql++;
        }
      } else {
        st.done = true;
      }
    } catch (e) {
      st.errors = [...(st.errors || []).slice(-4), `${new Date().toISOString()} ${e.message}`];
    }
    st.updated = new Date().toISOString();
    await env.DATA.put(stateKey, JSON.stringify(st), { httpMetadata: { contentType: "application/json" } });
  },
};
