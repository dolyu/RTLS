#!/usr/bin/env bash
# Run t09_report.py for R0..R3 on pi01 and merge: tests/t09_all.sh <start_ms> <end_ms> > out.json
S=$1; E=$2
echo "["; for t in R0 R1 R2 R3; do ssh -F /dev/null crois@192.168.45.121 "python3 ~/rtls/t09_report.py --tag $t --start-ms $S --end-ms $E"; [ $t != R3 ] && echo ","; done; echo "]"
