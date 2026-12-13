"""Send AT commands to a MaUWB device and print the replies.

  python at_tool.py --port COM5                       # interactive: type AT commands, empty line to quit
  python at_tool.py --port COM5 "AT?" "AT+GETCFG?"    # send listed commands then exit
  python at_tool.py --port COM5 --anchor 0            # set as Anchor 0 (normal packets, report ON), save, restart
  python at_tool.py --port COM6 --tag 0               # set as Tag 0

Command arguments follow the PoC work instruction / Makerfabs wiki (AT+SETCFG=id,role,rate,filter;
AT+SETCAP=tag_capacity,slot_ms,extMode). Check them against your firmware's AT manual first.
"""
import argparse
import time

import serial


def send(ser, cmd, wait=1.5):
    ser.reset_input_buffer()
    ser.write((cmd + "\r\n").encode("ascii"))
    buf = b""
    t0 = time.time()
    while time.time() - t0 < wait:
        buf += ser.read(512)
    out = buf.decode("ascii", errors="backslashreplace").strip()
    print(f">>> {cmd}\n{out}\n")
    return out


def setup(ser, dev_id, role):
    # Queries need a '?' suffix on FW v01_01_006 (AT+GETCFG? etc.)
    for q in ["AT+GETVER?", "AT+GETCFG?", "AT+GETCAP?", "AT+GETRPT?"]:
        send(ser, q)
    for cmd in [
        "AT?",
        f"AT+SETCFG={dev_id},{role},1,0",  # id, role(0 tag / 1 anchor), 6.8M, filter off
        "AT+SETCAP=4,25,0",                 # 4 tags, 25 ms slot, normal packet
        "AT+SETRPT=1",                      # range report ON
        "AT+SAVE",
    ]:
        out = send(ser, cmd)
        if "OK" not in out:
            raise SystemExit(f"STOP: '{cmd}' did not reply OK -> {out!r}")
    send(ser, "AT+RESTART", wait=3)
    for q in ["AT+GETCFG?", "AT+GETCAP?", "AT+GETRPT?"]:
        send(ser, q)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--anchor", type=int, help="configure as anchor with this id (0-7)")
    g.add_argument("--tag", type=int, help="configure as tag with this id")
    ap.add_argument("commands", nargs="*")
    args = ap.parse_args()

    with serial.Serial(args.port, args.baud, timeout=0.5) as ser:
        time.sleep(0.5)
        if args.anchor is not None:
            setup(ser, args.anchor, 1)
        elif args.tag is not None:
            setup(ser, args.tag, 0)
        elif args.commands:
            for c in args.commands:
                send(ser, c)
        else:
            while True:
                c = input("AT> ").strip()
                if not c:
                    break
                send(ser, c)


if __name__ == "__main__":
    main()
