#!/usr/bin/env bash
# Daily data retention for /var/lib/rtls (rtls-retention.timer, 09:20 KST = 00:20 UTC, right after the UTC day closes).
# Decided 2026-12-14 by the project owner: "PC 백업 후 14일 지나면 삭제".
#  1. JSONL files of past UTC days -> gzip (about 10x smaller). Today's files are never touched.
#  2. .jsonl.gz older than KEEP_FILE_DAYS are deleted ONLY if the PC backup marker
#     /var/lib/rtls/.exported/<YYYYMMDD> exists (written by tools/pc_backup.sh after sha256 check).
#     No marker -> keep the file and log a warning.
#  3. SQLite (pi01): rows older than KEEP_DB_DAYS are deleted, again only for exported days.
#  4. Disk use above WARN_PCT -> warning.
# Overrides: /etc/rtls/retention.env (KEEP_FILE_DAYS, KEEP_DB_DAYS, WARN_PCT).
set -u
KEEP_FILE_DAYS=14
KEEP_DB_DAYS=1
WARN_PCT=85
DATA=/var/lib/rtls
MARK=$DATA/.exported
[ -f /etc/rtls/retention.env ] && . /etc/rtls/retention.env
today=$(date -u +%Y%m%d)

for f in "$DATA"/raw/*.jsonl "$DATA"/jsonl/*.jsonl; do
  [ -f "$f" ] || continue
  case "$(basename "$f")" in *"$today"*) continue ;; esac
  nice -n 15 gzip -6 "$f" && echo "gzip $f"
done

limit=$(date -u -d "-$KEEP_FILE_DAYS days" +%Y%m%d)
for f in "$DATA"/raw/*.jsonl.gz "$DATA"/jsonl/*.jsonl.gz; do
  [ -f "$f" ] || continue
  d=$(basename "$f" | grep -o '20[0-9]\{6\}' | head -1)
  [ -n "$d" ] && [ "$d" -lt "$limit" ] || continue
  if [ -f "$MARK/$d" ]; then rm -f "$f" && echo "deleted $f (exported, older than $KEEP_FILE_DAYS days)"
  else echo "WARNING not deleting $f: day $d has no PC backup marker"; fi
done

if [ -f "$DATA/rtls.sqlite" ]; then
  cutday=$(date -u -d "-$KEEP_DB_DAYS days" +%Y%m%d)
  # prune only up to the oldest day that is NOT exported yet
  d=$(sqlite3 "file:$DATA/rtls.sqlite?mode=ro" "SELECT strftime('%Y%m%d', min(ts_ms)/1000, 'unixepoch') FROM pos")
  upto=""
  while [ -n "$d" ] && [ "$d" -lt "$cutday" ]; do
    [ -f "$MARK/$d" ] || { echo "WARNING sqlite: day $d not exported, stop pruning there"; break; }
    upto=$d; d=$(date -u -d "${d:0:4}-${d:4:2}-${d:6:2} +1 day" +%Y%m%d)
  done
  if [ -n "$upto" ]; then
    cut=$(( $(date -u -d "${upto:0:4}-${upto:4:2}-${upto:6:2} +1 day" +%s) * 1000 ))
    for t in range pos alive state_event; do
      n=$(sqlite3 "$DATA/rtls.sqlite" "PRAGMA busy_timeout=60000; DELETE FROM $t WHERE ts_ms < $cut; SELECT changes();" | tail -1)
      echo "sqlite $t: deleted $n rows up to UTC day $upto"
    done
    sqlite3 "$DATA/rtls.sqlite" "PRAGMA busy_timeout=60000; PRAGMA wal_checkpoint(TRUNCATE);" >/dev/null
  fi
fi

use=$(df --output=pcent "$DATA" | tail -1 | tr -dc 0-9)
[ "$use" -ge "$WARN_PCT" ] && echo "WARNING disk ${use}% used (limit $WARN_PCT%)"
df -h "$DATA" | tail -1
