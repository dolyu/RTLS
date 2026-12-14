#!/usr/bin/env python3
"""Compare what the 4 anchors (via their Pi collectors) received, from each Pi's local raw archive.

Run on the PC (Git Bash / PowerShell), needs ssh keys to crois@Pis:
  python tests/compare_sources.py --minutes 60
  python tests/compare_sources.py --start-ms 1797208857549 --end-ms 1797212457549

For each Pi it extracts the window from /var/lib/rtls/raw/<A>_<UTC day>.jsonl on the Pi (compact TSV, gzip),
then matches the same UWB cycle across sources:
  RANGE: key (tag, seq) and arrival within MATCH_MS of the first source  (seq wraps every 256 cycles ~10 s)
  RDATA: key (tag, boot_id, status_seq)
Reports per source: lines, parse problems, coverage of all cycles seen by any source, content agreement with
the majority, arrival delay vs the first source (mean / P95 / max), and chrony offsets.
Writes tests/results/compare_sources_<UTC>.md and .csv.
"""
import argparse
import collections
import gzip
import io
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "gateway"))
from uwb_parser import parse_line  # noqa: E402

PIS = {"A0": "192.168.45.121", "A1": "192.168.45.188", "A2": "192.168.45.100", "A3": "192.168.45.137"}
MATCH_MS = 1500
SSH = ["ssh", "-F", "/dev/null", "-o", "ConnectTimeout=5"]

REMOTE = r'''
import glob, json, sys, time
S, E, A = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
days = sorted({time.strftime("%Y%m%d", time.gmtime(t / 1000)) for t in (S, E)})
for d in days:
    try:
        f = open(f"/var/lib/rtls/raw/{A}_{d}.jsonl", encoding="utf-8", errors="replace")
    except OSError:
        continue
    with f:
        for line in f:
            i = line.find('"rx_ts_ms": ')
            if i < 0:
                continue
            ts = int(line[i + 12:line.index(",", i)])
            if S <= ts < E:
                m = json.loads(line)
                sys.stdout.write(f"{ts}\t{m['raw']}\n")
'''


def fetch(anchor, ip, s, e):
    cmd = SSH + [f"crois@{ip}", f"python3 - {s} {e} {anchor} | gzip -3"]
    out = subprocess.run(cmd, input=REMOTE.encode(), capture_output=True, check=True).stdout
    for line in gzip.open(io.BytesIO(out), "rt", encoding="utf-8"):
        ts, raw = line.rstrip("\n").split("\t", 1)
        yield int(ts), raw


def chrony(ip):
    try:
        out = subprocess.run(SSH + [f"crois@{ip}", "chronyc tracking | grep 'System time'"],
                             capture_output=True, text=True, timeout=15).stdout
        v, word = out.split(":")[1].split()[0:4:3]
        return float(v) * 1000 * (1 if word == "fast" else -1)
    except Exception:
        return None


def pct(n, d):
    return round(100 * n / d, 2) if d else None


def p95(v):
    return sorted(v)[int(0.95 * (len(v) - 1))] if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--start-ms", type=int)
    ap.add_argument("--end-ms", type=int)
    a = ap.parse_args()
    end = a.end_ms or (time.time_ns() // 1_000_000 - 5000)
    start = a.start_ms or int(end - a.minutes * 60000)

    stats = {k: collections.Counter() for k in PIS}
    ranges = collections.defaultdict(list)  # (tag, seq) -> [(ts, src, tuple(ranges))]
    rdata = collections.defaultdict(list)   # (tag, boot, seq) -> [(ts, src)]
    for src, ip in PIS.items():
        t0 = time.time()
        for ts, raw in fetch(src, ip, start, end):
            st = stats[src]
            st["lines"] += 1
            kind, data, problems = parse_line(raw)
            for p in problems:
                st["problem:" + p.split(":")[0]] += 1
            if kind == "range" and data:
                st["range"] += 1
                rg = tuple(sorted((k, round(v, 3)) for k, v in data["ranges"].items()))
                ranges[(data["tid"], data.get("seq"))].append((ts, src, rg))
            elif kind == "rdata" and data:
                st["rdata"] += 1
                s = data.get("status") or {}
                rdata[(data.get("src_id"), s.get("boot_id"), s.get("status_seq"))].append((ts, src))
            else:
                st["other"] += 1
        print(f"{src}: {stats[src]['lines']} lines in {time.time() - t0:.1f} s", file=sys.stderr)

    # cluster RANGE records of one cycle (seq wraps, so split by time)
    cycles = []
    for key, recs in ranges.items():
        recs.sort()
        cur = []
        for r in recs:
            if cur and r[0] - cur[0][0] > MATCH_MS:
                cycles.append(cur)
                cur = []
            cur.append(r)
        cycles.append(cur)
    n_cyc = len(cycles)
    cov = collections.Counter()
    agree = collections.Counter()
    dup = collections.Counter()
    delay = collections.defaultdict(list)
    n_by_sources = collections.Counter()
    mismatch_examples = []
    for c in cycles:
        srcs = collections.Counter(r[1] for r in c)
        n_by_sources[len(srcs)] += 1
        for s, n in srcs.items():
            cov[s] += 1
            dup[s] += n - 1
        maj = collections.Counter(r[2] for r in c).most_common(1)[0][0]
        first = min(r[0] for r in c)
        for ts, s, rg in c:
            if rg == maj:
                agree[s] += 1
            elif len(mismatch_examples) < 5:
                mismatch_examples.append({"src": s, "ts": ts, "got": dict(rg), "majority": dict(maj)})
            delay[s].append(ts - first)
    # what the engine would get when reading only some sources (union of their cycles)
    combos = [("A0",), ("A0", "A1"), ("A0", "A1", "A2"), ("A0", "A1", "A2", "A3")]
    combo_cov = {}
    for cb in combos:
        n = sum(1 for c in cycles if any(r[1] in cb for r in c))
        combo_cov["+".join(cb)] = (n, pct(n, n_cyc))
    # RDATA coverage
    n_rd = len(rdata)
    rcov = collections.Counter(s for recs in rdata.values() for s in {r[1] for r in recs})

    offs = {s: chrony(ip) for s, ip in PIS.items()}
    rows = []
    for s in PIS:
        d = delay[s]
        n_rec = sum(1 for c in cycles for r in c if r[1] == s)
        rows.append({
            "source": s, "pi": PIS[s], "lines": stats[s]["lines"], "range_lines": stats[s]["range"],
            "rdata_lines": stats[s]["rdata"], "other_lines": stats[s]["other"],
            "parse_problems": sum(v for k, v in stats[s].items() if k.startswith("problem:")),
            "problem_kinds": {k[8:]: v for k, v in stats[s].items() if k.startswith("problem:")},
            "cycle_coverage_pct": pct(cov[s], n_cyc), "cycles_missed": n_cyc - cov[s], "duplicate_lines": dup[s],
            "content_agree_pct": pct(agree[s], n_rec),
            "delay_vs_first_mean_ms": round(statistics.mean(d), 1) if d else None,
            "delay_vs_first_p95_ms": p95(d), "delay_vs_first_max_ms": max(d) if d else None,
            "rdata_coverage_pct": pct(rcov[s], n_rd), "chrony_offset_ms": None if offs[s] is None else round(offs[s], 3),
        })
    stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    base = os.path.join(HERE, "results", f"compare_sources_{stamp}")
    cols = [k for k in rows[0] if k != "problem_kinds"]
    with open(base + ".csv", "w", encoding="utf-8", newline="") as f:
        f.write(",".join(cols) + "\n")
        for r in rows:
            f.write(",".join("" if r[k] is None else str(r[k]) for k in cols) + "\n")
    md = [f"# 출처(앵커 4개) 비교 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(start / 1000))} ~ "
          f"{time.strftime('%H:%M:%S', time.localtime(end / 1000))} (로컬)",
          "", f"- 구간 {round((end - start) / 60000, 1)} 분, UWB 주기(어느 출처든 1번 이상 받은 tag·seq) {n_cyc}개, "
          f"상태(RDATA) 패킷 {n_rd}개",
          f"- 주기당 받은 출처 수 분포: {dict(sorted(n_by_sources.items()))}",
          "- 엔진이 읽는 출처 조합별 주기 수신(합집합): " + ", ".join(f"{k} {v[1]} % (누락 {n_cyc - v[0]})" for k, v in combo_cov.items()), "",
          "| 출처 | 줄 수 | RANGE | RDATA | 파싱 문제 | 주기 수신율 | 누락 주기 | 내용 일치(다수결) | 지연 평균 / P95 / 최대 (ms) | RDATA 수신율 | chrony (ms) |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['source']} | {r['lines']} | {r['range_lines']} | {r['rdata_lines']} | {r['parse_problems']} "
                  f"{r['problem_kinds'] or ''} | {r['cycle_coverage_pct']} % | {r['cycles_missed']} | {r['content_agree_pct']} % | "
                  f"{r['delay_vs_first_mean_ms']} / {r['delay_vs_first_p95_ms']} / {r['delay_vs_first_max_ms']} | "
                  f"{r['rdata_coverage_pct']} % | {r['chrony_offset_ms']} |")
    md += ["", "지연 = 같은 주기를 가장 먼저 받은 출처 대비 각 Pi의 수신 시각 차(Pi 시계 기준, chrony 오프셋 포함).",
           "", "불일치 예 (최대 5개):", "```", json.dumps(mismatch_examples, ensure_ascii=False, indent=1), "```"]
    open(base + ".md", "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))
    print(f"\nsaved {base}.md / .csv", file=sys.stderr)


if __name__ == "__main__":
    main()
