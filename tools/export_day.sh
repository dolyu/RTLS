#!/usr/bin/env bash
# Export one UTC day of pos/range/alive/state_event from pi01 SQLite to the PC as CSV.gz (long format, UTC ms).
# Usage (Git Bash on PC): tools/export_day.sh 20261214 [out_dir]   -> out_dir/20261214/{pos,range,alive,state_event}.csv.gz
set -e
D=$1; OUT=${2:-/d/project/crois/RTLS/data}/$D; mkdir -p "$OUT"
s=$(date -u -d "${D:0:4}-${D:4:2}-${D:6:2}" +%s)000; e=$(( s + 86400000 ))
for t in pos range alive state_event; do
  ssh -F /dev/null crois@192.168.45.121 "sqlite3 -header -csv 'file:/var/lib/rtls/rtls.sqlite?mode=ro' \"SELECT * FROM $t WHERE ts_ms >= $s AND ts_ms < $e ORDER BY ts_ms\" | gzip -6" > "$OUT/$t.csv.gz"
  echo "$t $(du -h "$OUT/$t.csv.gz" | cut -f1)"
done
