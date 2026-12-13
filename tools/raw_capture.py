import sys, time, serial
s = serial.Serial(sys.argv[1], 115200, timeout=0.2); end = time.time() + float(sys.argv[2])
while time.time() < end:
    l = s.readline().decode(errors="replace").strip()
    if l: print(l)
