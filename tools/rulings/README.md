# Rulings loader

**Rulings now go on the chain by zone: see [CHAIN-ZONES.md](CHAIN-ZONES.md).** The steps below
built the first, untagged load (`rulings/v1/`), which is superseded by `rulings/v2/`, replayed from the chain.

Zone chain steps, once per CourtListener release:

1. `python3 tools/rulings/sitting_sets.py data sets` (needs positions.csv, people_full.csv, courts_full.csv,
   courthouses.csv and the panel/joined/opinions/clusters TSVs in `data/`)
2. `tools/rulings/run_tag.sh sets facts small`, then `... facts opinion-clusters clusters`,
   `... facts dockets dockets`, `... facts opinions opinions` (one streamed, fingerprinted pass each)
3. `python3 tools/rulings/assemble.py facts sets zones [--root chainroot]`
4. `python3 tools/rulings/chain_zones.py seal ...` per zone, then `verify`
5. `python3 tools/rulings/replay.py chainroot replayed`, then upload with `ingest-worker.js`

Builds one gzipped JSON file per judge from CourtListener's public bulk data and loads
them into the `judgedjudge-data` R2 bucket, with a one-row-per-judge lookup table
(`judge_ruling_files`) in the `judgedjudge-search` D1 database.

No tags are applied yet. Each ruling keeps only structural fields:

| field | from |
|---|---|
| `cluster_id` | CourtListener opinion cluster id |
| `date_filed` | cluster `date_filed` |
| `case_name` | cluster `case_name`, or `case_name_short` |
| `court_id` | docket `court_id` (CourtListener court id) |
| `docket_number` | docket `docket_number` |
| `roles` | how the judge is linked: `panel` (sat on it), `author` (wrote an opinion), `joined` (joined one) |
| `courtlistener_url` | the ruling's CourtListener page |
| `source_download_url` | the court's own download link, where CourtListener has one |

No opinion text and no addresses are stored.

## Steps

1. `tools/rulings/fetch_all.sh data` streams the bulk files (about 63 GB, needs `lbzip2`)
   and writes small TSV files to `data/`.
2. `python3 tools/rulings/pack_rulings.py data out` writes the per-judge files, a
   `rulings/v1/index.json`, upload bundles, SQL pieces and `manifest.json`.
3. Load: push `out/bundles`, `out/sql` and `out/manifest.json` under `ingest/` on a
   temporary branch, then deploy `ingest-worker.js` as a separate Worker with bindings
   `DATA` (R2 `judgedjudge-data`), `DB` (D1 `judgedjudge-search`) and `SRC_BASE` (the
   raw GitHub URL of that branch's commit, ending in `/`), with the five cron triggers
   listed at the top of the file. Each cron loads one bundle a minute; progress is in
   `rulings/_ingest/lane-<n>.json`. When every lane says `done`, delete the Worker, its
   cron triggers and the temporary branch.
   Cron triggers need the account's workers.dev subdomain to exist (it does now);
   workers.dev access stays off for both Workers.

Last load: 2026-12-20, CourtListener 2026-09-30 release: 1,444,616 rulings, 6,974 judges,
2,044,247 judge links, 82 MB in R2, 6,974 rows in `judge_ruling_files`.

## Output in R2

- `rulings/v1/judges/<person_id>.json.gz`: `{person_id, name, source, fields, rulings: [[...], ...]}`,
  newest first. `person_id` is CourtListener's, so it joins to the `judges` table in D1.
- `rulings/v1/index.json`: every judge with a file, with counts and dates.

The live Worker serves only `chain/` from the data bucket, so these files are not on
the site yet.
