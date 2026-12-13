"""MaUWB AT+RANGE / AT+RDATA line parser.

Example line (Makerfabs blog, firmware-dependent):
  AT+RANGE=tid:0,mask:01,seq:182,range:(232,0,0,0,0,0,0,0),rssi:(-79.80,0.00,...),ancid:(0,-1,-1,...)

- range values are assumed to be centimetres (232 -> 2.32 m). Confirm with a tape measure in Gate 1.
- If ancid is present, slot i belongs to anchor ancid[i] (-1 = empty).
  If ancid is missing, slot i is anchor i.
- If mask is present, only slots whose bit is set are used. Otherwise any value > 0 is used.
"""
import re

_RANGE_RE = re.compile(r"AT\+RANGE=(.*)")
_FIELD_RE = re.compile(r"(\w+):(\([^)]*\)|[^,]+)")

RANGE_UNIT_TO_M = 0.01  # cm -> m. Change here if Gate 1 shows another unit.


def _to_list(text):
    text = text.strip().strip("()")
    return [v.strip() for v in text.split(",") if v.strip() != ""]


def parse_range(line):
    """Return dict or None.

    {"tid": int, "seq": int|None, "ranges": {anchor_id: metres}, "rssi": {anchor_id: dBm}}
    """
    m = _RANGE_RE.search(line)
    if not m:
        return None
    fields = {k: v for k, v in _FIELD_RE.findall(m.group(1))}
    if "range" not in fields:
        return None
    try:
        tid = int(fields.get("tid", "0"))
        seq = int(fields["seq"]) if "seq" in fields else None
        raw = [float(v) for v in _to_list(fields["range"])]
        rssi = [float(v) for v in _to_list(fields["rssi"])] if "rssi" in fields else []
        ancid = [int(v) for v in _to_list(fields["ancid"])] if "ancid" in fields else list(range(len(raw)))
        mask = int(fields["mask"], 16) if "mask" in fields else None
    except ValueError:
        return None

    ranges, rssis = {}, {}
    for i, value in enumerate(raw):
        if mask is not None and not (mask >> i) & 1:
            continue
        aid = ancid[i] if i < len(ancid) else i
        if aid < 0 or value <= 0:
            continue
        ranges[aid] = value * RANGE_UNIT_TO_M
        if i < len(rssi):
            rssis[aid] = rssi[i]
    return {"tid": tid, "seq": seq, "ranges": ranges, "rssi": rssis}


def parse_rdata(line):
    """AT+RDATA=role,id,local_time,length,data -> dict or None (format per Makerfabs wiki v1.0.8)."""
    if "AT+RDATA=" not in line:
        return None
    parts = line.split("AT+RDATA=", 1)[1].split(",", 4)
    if len(parts) < 5:
        return None
    return {"role": parts[0], "id": parts[1], "local_time": parts[2], "length": parts[3], "data": parts[4].strip()}
