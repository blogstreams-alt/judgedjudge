# Zone chains: rulings on the judgedjudge.com chain

The rulings part of the chain is split into zones. **Federal** is one zone (every federal
court, military courts included), and **each state or territory** is its own zone, named by
its two-letter code. A few courts that are none of those go in `tribal`, `international` or
`other`. Each zone is sealed, replayed and verified on its own, so adding to one never needs
another, and no zone has a size limit.

Everything the site shows about rulings is built by replaying the chain. The per-judge files
in R2 (`rulings/v2/`) and the D1 table `judge_ruling_files` are caches: rebuild them with
`replay.py`, never edit them by hand.

## Layout (R2 bucket `judgedjudge-data`)

```
chain/zones/<zone>/head.json                 the only file that ever changes
chain/zones/<zone>/versions/000001.json      one per addition, linked by hash
chain/zones/<zone>/facts/000001.jsonl.gz     the facts that version added
```

## A version

```json
{"chain": "judgedjudge.com", "zone": "pa", "version": 2, "label": "...", "sealed_at": "2026-12-20T19:00:00Z",
 "agent": "rulings-tagger", "prev": "<hash of version 1>",
 "sources": [{"id": "s:<first 16 of sha256>", "sha256": "<full sha256>", "bytes": 2467613433,
              "kind": "csv", "compression": "bz2", "dialect": {"escapechar": "\\", "doublequote": false},
              "by_reference": true, "archive_key": null, "url": "<CourtListener bulk file>",
              "publisher": "CourtListener (Free Law Project)", "release": "2026-09-30", "title": "..."}],
 "facts": {"key": "chain/zones/pa/facts/000002.jsonl.gz", "sha256": "...", "count": 1234, "replacements": 0},
 "tally": [5001, 6234], "pointers_checked": "...", "notes": "", "anchor": {"...": "main chain head, first version only"},
 "hash": "<sha256 of this block without hash>"}
```

## A fact

```json
{"id": "pa:3f9", "subject": "cl-ruling:1888697", "field": "cl.precedential_status", "value": "Published",
 "source": "s:4435fd23841d4272", "at": {"kind": "csv", "row": 25, "column": "precedential_status"}}
```

- `id` is a tally: the zone and a base-36 count (`1` … `z`, `10` …), one higher than the
  last fact sealed in that zone. Each version records the first and last count it used.
- `at.row` is the data row in the source CSV (1 = first row after the header), read with the
  source's `dialect`; `at.column` is the header. The value is that cell, exactly.
- Corrections: a new fact with `replaces` (a current fact id in the same zone) and `reason`.
  A withdrawal is field `retracted` with `replaces`. Nothing is ever edited or deleted.
- Every fact passes the same gate as the main chain (`chain/tools/chain.py`): no addresses,
  no contact details, no home-folder paths. Facts that fail are left off and listed in the
  version's `excluded_by_gate`.

## Subjects and fields (the approved tag scheme)

Every value is copied from one CourtListener cell.

| subject | fields | from |
|---|---|---|
| `cl-ruling:<cluster id>` | `cl.date_filed`, `cl.case_name` (or `cl.case_name_short`), `cl.docket_id`, `cl.slug`, `cl.precedential_status` (status), `cl.citation_count` (cited_by), `cl.disposition` (outcome), `cl.scdb_votes_majority`, `cl.scdb_votes_minority` | opinion-clusters |
| `cl-ruling:<cluster id>` | `cl.panel_person_id` (one per judge on the panel) | search_opinioncluster_panel |
| `cl-docket:<docket id>` | `cl.court_id`, `cl.docket_number` | dockets |
| `cl-opinion:<opinion id>` | `cl.cluster_id`, `cl.author_id`, `cl.type` (opinion_type), `cl.per_curiam` | opinions |
| `cl-opinion:<opinion id>` | `cl.joined_by_person_id` | search_opinion_joined_by |
| `cl-position:<position id>` | `cl.person_id`, `cl.court_id`, `cl.position_type`, `cl.job_title`, `cl.date_start`, `cl.date_retirement`, `cl.how_selected`; retirer: `cl.date_termination`, `cl.termination_reason` | people-db-positions |
| `cl-person:<person id>` | `cl.name_first`, `cl.name_middle`, `cl.name_last`, `cl.name_suffix`; retirer: `cl.date_dod` | people-db-people |

The source link is built from the ruling id and `cl.slug`:
`https://www.courtlistener.com/opinion/<cluster id>/<slug>/`.
Roles come from the facts: panel (`cl.panel_person_id`), author (`cl.author_id`), joined
(`cl.joined_by_person_id`). Caseload counts (scheme part 3) are not on the chain yet.

## Which zone a fact goes in

A ruling, its docket and its opinions go in the zone of the docket's court. A position goes in
the zone of its court. A person's name facts go in every zone where they hold an open position.
The court-to-zone map comes from CourtListener's courts file (jurisdiction) and courthouses
file (state only; no address is read into the chain).

## Active set

A judge is sitting when the chain holds a position for them with a `cl.court_id` and no
`cl.date_termination`, and no `cl.date_dod` for the person. Scope for now: sitting judges and
their full ruling history.

## Jobs (once per CourtListener quarterly release)

1. **Retirer** (`run_tag.sh ... retire-positions`, `retire-people`): for every active position
   and judge in the replay, append `cl.date_termination` / `cl.termination_reason` or
   `cl.date_dod` when the new release has them. They drop out of the active set on replay;
   their facts stay readable.
2. **Adder** (`sitting_sets.py`, `run_tag.sh`, `assemble.py --root`): recompute who is
   sitting, tag the new release, drop facts the zone already holds with the same value, and
   turn a changed cell into a replacement. New judges and new rulings come in this way.
3. `chain_zones.py seal` per zone, `chain_zones.py verify`, `replay.py`, then upload.

Any agent can seal a version: download the zone's `head.json`, versions and facts, seal, and
upload facts, then the version, then `head.json` last, after checking that the zone's head has
not moved since you downloaded it. If it moved, someone else sealed first: start again.
