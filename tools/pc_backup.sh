#!/usr/bin/env bash
# Daily PC backup of RTLS data (Windows Task Scheduler -> Git Bash, 09:50 KST, after the Pis gzip at 09:20 KST).
# Decided 2026-12-14 by the project owner: "PC 백업 후 14일 지나면 삭제".
# For every past UTC day that a Pi still holds and that has no marker yet (catch-up if the PC was off):
#   - copy that day's files (raw A?_<day>.jsonl[.gz] from every Pi, engine jsonl from pi01)
#     to D:\project\crois\RTLS\data\<day>\<pi>\, gzip on the fly if not yet compressed
#   - export pi01 SQLite tables for that day as CSV.gz (long format, UTC ms)
#   - verify sha256 of every copied file against the Pi, then write the Pi marker /var/lib/rtls/.exported/<day>
# Only after that marker does the Pi's retention delete files older than 14 days.
set -u
BASE=${RTLS_BACKUP_DIR:-/d/project/crois/RTLS/data}
LOG=$BASE/backup.log
SSH="ssh -n -F /dev/null -o ConnectTimeout=10 -o BatchMode=yes"
declare -A PI=([pi01]=192.168.45.121 [pi02]=192.168.45.188 [pi03]=192.168.45.100 [pi04]=192.168.45.137)
mkdir -p "$BASE"
log() { echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
today=$(date -u +%Y%m%d)
fail=0
for pi in pi01 pi02 pi03 pi04; do
  ip=${PI[$pi]}
  days=$($SSH crois@$ip "ls /var/lib/rtls/raw /var/lib/rtls/jsonl 2>/dev/null | grep -o '20[0-9]\{6\}' | sort -u; echo ---; ls /var/lib/rtls/.exported 2>/dev/null; true") || { log "$pi unreachable"; fail=1; continue; }
  have=$(echo "$days" | sed '/---/,$d'); done_=$(echo "$days" | sed '1,/---/d')
  for d in $have; do
    [ "$d" -lt "$today" ] || continue
    echo "$done_" | grep -qx "$d" && continue
    out="$BASE/$d/$pi"; mkdir -p "$out"; ok=1
    # list that day's files with sha256 of the bytes we will store (.gz as-is, plain files gzip -n first)
    list=$($SSH crois@$ip "cd /var/lib/rtls; for f in raw/*_$d.jsonl* jsonl/${d}_*.jsonl*; do [ -f \"\$f\" ] || continue; case \"\$f\" in *.gz) s=\$(sha256sum < \"\$f\");; *) s=\$(gzip -n -c \"\$f\" | sha256sum);; esac; echo \"\${s%% *} \$f\"; done")
    while read -r sum f; do
      [ -n "$f" ] || continue
      name=$(basename "${f%.gz}").gz
      case "$f" in *.gz) $SSH crois@$ip "cat /var/lib/rtls/$f" > "$out/$name" ;;
                   *)    $SSH crois@$ip "gzip -n -c /var/lib/rtls/$f" > "$out/$name" ;; esac
      got=$(sha256sum < "$out/$name" | cut -d' ' -f1)
      if [ "$got" = "$sum" ]; then echo "$sum  $name" >> "$out/SHA256SUMS"; log "$pi $d $name ok $(du -h "$out/$name" | cut -f1)"
      else log "$pi $d $name SHA256 MISMATCH"; ok=0; fi
    done <<< "$list"
    [ -n "$(echo "$list" | tr -d '[:space:]')" ] || { log "$pi $d no files listed"; ok=0; }
    if [ "$pi" = pi01 ]; then
      s=$(date -u -d "${d:0:4}-${d:4:2}-${d:6:2}" +%s)000; e=$(( s + 86400000 ))
      for t in pos range alive state_event; do
        $SSH crois@$ip "sqlite3 -header -csv 'file:/var/lib/rtls/rtls.sqlite?mode=ro' \"SELECT * FROM $t WHERE ts_ms >= $s AND ts_ms < $e ORDER BY ts_ms\" | gzip -n -6" > "$out/db_$t.csv.gz" \
          && gzip -t "$out/db_$t.csv.gz" && log "$pi $d db_$t.csv.gz ok $(du -h "$out/db_$t.csv.gz" | cut -f1)" || { log "$pi $d db_$t export failed"; ok=0; }
      done
    fi
    if [ $ok = 1 ]; then
      $SSH crois@$ip "mkdir -p /var/lib/rtls/.exported && date -u +%FT%TZ > /var/lib/rtls/.exported/$d" && log "$pi $d marker written"
    else fail=1; log "$pi $d NOT marked (will retry next run)"; fi
  done
done
exit $fail
