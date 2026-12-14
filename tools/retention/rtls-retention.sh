#!/usr/bin/env bash
# Daily data retention for /var/lib/rtls (rtls-retention.timer, 03:30 local). NOT INSTALLED YET.
#  - JSONL files of past UTC days: gzip (about 10x smaller), delete .gz older than KEEP_FILE_DAYS
#  - SQLite (pi01 only): delete rows older than KEEP_DB_DAYS (space is reused; no VACUUM)
# Today's files are never touched. Settings: /etc/rtls/retention.env (optional).
set -u
KEEP_FILE_DAYS=14
KEEP_DB_DAYS=7
DATA=/var/lib/rtls
[ -f /etc/rtls/retention.env ] && . /etc/rtls/retention.env
today=$(date -u +%Y%m%d)
for f in "$DATA"/raw/*.jsonl "$DATA"/jsonl/*.jsonl; do
  [ -f "$f" ] || continue
  case "$(basename "$f")" in *"$today"*) continue ;; esac
  nice -n 15 gzip -6 "$f" && echo "gzip $f"
done
find "$DATA"/raw "$DATA"/jsonl -name '*.jsonl.gz' -mtime +"$KEEP_FILE_DAYS" -print -delete 2>/dev/null
if [ -f "$DATA/rtls.sqlite" ]; then
  cut=$(( ($(date +%s) - KEEP_DB_DAYS * 86400) * 1000 ))
  for t in range pos alive state_event; do
    n=$(sqlite3 "$DATA/rtls.sqlite" "PRAGMA busy_timeout=30000; DELETE FROM $t WHERE ts_ms < $cut; SELECT changes();" | tail -1)
    echo "sqlite $t deleted $n rows older than $KEEP_DB_DAYS days"
  done
  sqlite3 "$DATA/rtls.sqlite" "PRAGMA busy_timeout=30000; PRAGMA wal_checkpoint(TRUNCATE);" >/dev/null
fi
df -h "$DATA" | tail -1
