// Temporary Worker that loads packed rulings into R2 (DATA) and D1 (DB).
// It runs only on cron triggers and has no public route. It reads the bundles and SQL
// pieces built by pack_rulings.py from SRC_BASE, a commit-pinned raw GitHub URL, so the
// files it reads cannot change. Progress is kept in R2 at rulings/_ingest/lane-<n>.json.
// Each cron expression is one lane; lane n loads bundles whose index % LANES == n.
// Lane 0 runs the SQL pieces after its bundles. Delete the Worker when every lane is done.
const CRONS = ["* * * * *", "*/1 * * * *", "0-59 * * * *", "0-59/1 * * * *", "*/1 0-23 * * *"];
const LANES = CRONS.length;
const PER_RUN = 1;

async function getJSON(env, key, dflt) {
  const o = await env.DATA.get(key);
  return o ? await o.json() : dflt;
}

async function loadBundle(env, url, expectBytes) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`fetch ${res.status} ${url}`);
  const ab = await res.arrayBuffer();
  if (ab.byteLength !== expectBytes) throw new Error(`size ${ab.byteLength} != ${expectBytes} ${url}`);
  const buf = new Uint8Array(ab), dv = new DataView(ab), dec = new TextDecoder();
  let off = 0;
  const puts = [];
  while (off < buf.length) {
    const kl = dv.getUint32(off); off += 4;
    const k = dec.decode(buf.subarray(off, off + kl)); off += kl;
    const dl = dv.getUint32(off); off += 4;
    const data = buf.subarray(off, off + dl); off += dl;
    if (!k.startsWith("rulings/") || k.includes("..")) throw new Error("bad key " + k);
    const ct = k.endsWith(".gz") ? "application/gzip" : "application/json";
    puts.push(env.DATA.put(k, data, { httpMetadata: { contentType: ct } }));
  }
  await Promise.all(puts);
  return puts.length;
}

export default {
  async scheduled(event, env, ctx) {
    const lane = CRONS.indexOf(event.cron);
    if (lane < 0) return;
    const stateKey = `rulings/_ingest/lane-${lane}.json`;
    const st = await getJSON(env, stateKey, { pos: 0, sql: 0, objects: 0, done: false, errors: [] });
    if (st.done) return;
    try {
      const man = await (await fetch(env.SRC_BASE + "ingest/manifest.json")).json();
      const mine = man.bundles.filter((_, i) => i % LANES === lane);
      let ran = 0;
      while (st.pos < mine.length && ran < PER_RUN) {
        const [name, bytes] = mine[st.pos];
        st.objects += await loadBundle(env, env.SRC_BASE + "ingest/bundles/" + name, bytes);
        st.pos++; ran++;
      }
      if (st.pos >= mine.length && lane === 0) {
        while (st.sql < man.sql.length && ran < PER_RUN + 2) {
          const sql = await (await fetch(env.SRC_BASE + "ingest/sql/" + man.sql[st.sql])).text();
          await env.DB.exec(sql);
          st.sql++; ran++;
        }
      }
      if (st.pos >= mine.length && (lane !== 0 || st.sql >= man.sql.length)) st.done = true;
    } catch (e) {
      st.errors = [...(st.errors || []).slice(-4), `${new Date().toISOString()} ${e.message}`];
    }
    st.updated = new Date().toISOString();
    await env.DATA.put(stateKey, JSON.stringify(st), { httpMetadata: { contentType: "application/json" } });
  },
};
