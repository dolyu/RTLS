"""MaUWB AT line parser (FW v01_01_006, AT manual v1.1.2) with diagnostics.

AT+RANGE=tid:0,mask:0F,seq:87,range:(106,107,65,90,0,0,0,0),ancid:(0,1,2,3,-1,-1,-1,-1)
  - range in cm, slot i belongs to anchor ancid[i]; mask bit i = slot valid.
AT+RDATA=x1,x2,x3,x4,x5   (role, address, device local time, length, data)
  - status payload from our tag sketch: "<alive>|<boot 4 hex>|<seq 5 dec>", e.g. "1|A3F0|00042"
    alive: 1 = ALIVE, 0 = NOT_ALIVE (heartbeat timeout), U = UNKNOWN (booting / init)

parse_line() never raises. It returns (kind, data, problems):
  kind: "range" | "rdata" | "other" | "error"
  problems: list of strings (bad mask, zero/missing range, parse failure ...)
"""
import re

RANGE_UNIT_TO_M = 0.01  # cm -> m (manual 3.15, confirmed by tape in Gate 1)
_FIELD_RE = re.compile(r"(\w+):(\([^)]*\)|[^,]+)")
_STATUS_RE = re.compile(r"^([01U])\|([0-9A-Fa-f]{4})\|(\d{5})$")


def _ints(text):
    return [int(v) for v in text.strip().strip("()").split(",") if v.strip() != ""]


def parse_range(body):
    problems = []
    fields = dict(_FIELD_RE.findall(body))
    try:
        tid = int(fields["tid"])
        seq = int(fields["seq"]) if "seq" in fields else None
        raw = _ints(fields["range"])
        ancid = _ints(fields["ancid"]) if "ancid" in fields else list(range(len(raw)))
        mask = int(fields["mask"], 16) if "mask" in fields else None
    except (KeyError, ValueError) as e:
        return None, [f"parse_fail:{type(e).__name__}"]
    if seq is None:
        problems.append("missing_seq")
    ranges = {}
    for i, cm in enumerate(raw):
        bit = None if mask is None else bool((mask >> i) & 1)
        aid = ancid[i] if i < len(ancid) else -1
        if bit is True and aid < 0:
            problems.append(f"bad_mask:slot{i}_set_without_anchor")
            continue
        if bit is True and cm <= 0:
            problems.append(f"zero_range:A{aid}")
            continue
        if bit is False and cm > 0:
            problems.append(f"bad_mask:slot{i}_range_without_bit")
            continue
        if (bit is None and cm > 0 and aid >= 0) or bit is True:
            ranges[aid] = cm * RANGE_UNIT_TO_M
    if mask is not None and mask >> len(raw):
        problems.append("bad_mask:bits_beyond_slots")
    if not ranges:
        problems.append("no_valid_range")
    return {"tid": tid, "seq": seq, "mask": None if mask is None else f"{mask:02X}", "ranges": ranges}, problems


def parse_status_payload(data):
    m = _STATUS_RE.match(data.strip())
    if not m:
        return None
    return {"alive": m.group(1), "boot_id": m.group(2).upper(), "status_seq": int(m.group(3))}


def parse_rdata(body):
    parts = body.split(",", 4)
    if len(parts) < 5:
        return None, ["parse_fail:rdata_fields"]
    role, addr, ltime, length, data = (p.strip() for p in parts)
    out = {"role": role, "addr": addr, "local_time": ltime, "length": length, "data": data}
    problems = []
    try:
        out["src_id"] = int(addr)
    except ValueError:
        out["src_id"] = None
        problems.append("rdata_bad_addr")
    st = parse_status_payload(data)
    if st is None:
        problems.append("rdata_unknown_payload")
    out["status"] = st
    return out, problems


def parse_line(line):
    line = line.strip()
    if "AT+RANGE=" in line:
        data, problems = parse_range(line.split("AT+RANGE=", 1)[1])
        return ("range" if data else "error"), data, problems
    if "AT+RDATA=" in line:
        data, problems = parse_rdata(line.split("AT+RDATA=", 1)[1])
        return ("rdata" if data else "error"), data, problems
    return "other", None, []
