import json,sys,math,types
m=types.ModuleType("paho");m.mqtt=types.ModuleType("paho.mqtt");m.mqtt.client=types.ModuleType("paho.mqtt.client")
sys.modules.update({"paho":m,"paho.mqtt":m.mqtt,"paho.mqtt.client":m.mqtt.client})
sys.path.insert(0,"engine"); import engine as E
f,z,line=sys.argv[1],float(sys.argv[2]),(sys.argv[3] if len(sys.argv)>3 else None)
f0=sys.argv[1]
cfg=json.load(open(__import__("os").path.join(__import__("os").path.dirname(f0), "engine.json.pi01-20261218-before-home")))
cfg["range_offset_m_by_anchor"]={}
cfg["anchors"]={"A0":[0,0,1.5],"A1":[3.15,0,1.5],"A2":[0,4.5,1.5],"A3":[3.15,4.5,1.5]}; cfg["tag_height"]={"R1":z}
class C:
    def __init__(s): s.msgs=[]
    def publish(s,t,p,qos=0): s.msgs.append(json.loads(p))
for name,om,hz in (("kalman 5Hz",None,5),("kalman 1Hz",None,1),("median raw 1s",{"enabled":True,"window_ms":1000,"source":"raw"},1),("median filtered 1s",{"enabled":True,"window_ms":1000,"source":"filtered"},1)):
    cfg["output_median"]=om
    c=C(); e=E.Engine(cfg,c); nxt=None; T=[0]; E.now_ms=lambda: T[0]
    for l in open(f,encoding="utf-8"):
        p=l.split(" ",2)
        if p[1]!="rtls/v1/anchor/A0/range": continue
        o=json.loads(p[2]); ts=o["rx_ts_ms"]; T[0]=ts
        e.solve((o["tag_id"],o["range_seq"]),{"ts":ts,"ranges":{k:[v] for k,v in o["ranges_m"].items()},"src":{"A0"}})
        if nxt is None: nxt=ts+1000/hz
        if ts>=nxt: e.publish_all(); nxt+=1000/hz
    P=[(m["x_m"],m["y_m"]) for m in c.msgs]
    steps=sorted(math.hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(P,P[1:]))
    extra=""
    if line: y0=float(line); e2=sorted(abs(p[1]-y0) for p in P); extra=f" | cross med {100*e2[len(e2)//2]:.1f} 95% {100*e2[int(.95*len(e2))]:.1f}"
    print(f"  {name:20s} n{len(P):4d} step max {100*steps[-1]:5.1f} cm, >10cm {sum(s>.1 for s in steps):3d}, >20cm {sum(s>.2 for s in steps):3d}{extra}")
