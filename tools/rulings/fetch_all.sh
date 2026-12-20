#!/bin/bash
# Stream CourtListener bulk files from their public S3 bucket and keep only the small
# fields the rulings files need. Needs python3 and lbzip2. About 63 GB is streamed
# (opinions alone is 55 GB); only a few hundred MB of TSV is written.
#   tools/rulings/fetch_all.sh DATADIR
set -eo pipefail
B=https://com-courtlistener-storage.s3.us-west-2.amazonaws.com/bulk-data
REL=${REL:-2026-09-30}
S=$(dirname "$0"); D=${1:-data}; mkdir -p "$D"
get() { python3 -I "$S/rangecat.py" "$B/$1-$REL.csv.bz2" | lbzip2 -dc; }
get search_opinioncluster_panel | python3 -I "$S/extract_generic.py" opinioncluster_id,person_id > "$D/panel.tsv"
get search_opinion_joined_by    | python3 -I "$S/extract_generic.py" opinion_id,person_id > "$D/joined.tsv"
get people-db-people            | python3 -I "$S/extract_generic.py" id,name_first,name_middle,name_last,name_suffix,slug > "$D/people.tsv"
get opinion-clusters            | python3 -I "$S/extract_generic.py" id,date_filed,case_name,case_name_short,docket_id,slug,precedential_status > "$D/clusters.tsv"
cut -f5 "$D/clusters.tsv" | tail -n +2 | sort -un > "$D/need_dockets.txt"
get dockets  | python3 -I "$S/extract_generic.py" id,court_id,docket_number --only-ids "$D/need_dockets.txt" --id-col id > "$D/dockets.tsv"
get opinions | python3 -I "$S/extract_opinions.py" > "$D/opinions.tsv"
