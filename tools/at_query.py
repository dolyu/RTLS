import sys, time, serial
port = sys.argv[1]; cmds = sys.argv[2:]
s = serial.Serial(port, 115200, timeout=0.2)
time.sleep(0.3); s.reset_input_buffer()
for c in cmds:
    s.write((c + "\r\n").encode())
    end = time.time() + 1.5; buf = b""
    while time.time() < end:
        buf += s.read(512)
    print(">>", c)
    for l in buf.decode(errors="replace").splitlines():
        if l.strip(): print("  ", l.strip())
