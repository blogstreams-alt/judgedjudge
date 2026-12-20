#!/bin/bash
# tools/rulings/run_tag.sh SETS FACTSDIR  -- stream every source once, fingerprint it, write facts
set -o pipefail
B=https://com-courtlistener-storage.s3.us-west-2.amazonaws.com/bulk-data
REL=${REL:-2026-09-30}
S=$(dirname "$0"); SETS=$1; F=$2; mkdir -p "$F"
tag() {  # name mode
  RANGECAT_SHA="$F/$1.sha" python3 -I "$S/rangecat.py" "$B/$1-$REL.csv.bz2" 2>"$F/$1.dl" | lbzip2 -dc \
    | python3 -I "$S/tag_source.py" "$2" "$SETS" > "$F/$1.facts.jsonl" 2>"$F/$1.err"
  echo "$1 exit $?" >> "$F/run.log"
}
case "$3" in
  small) tag search_opinioncluster_panel panel; tag search_opinion_joined_by joined; tag people-db-positions positions; tag people-db-people people ;;
  *) tag "$3" "$4" ;;
esac
