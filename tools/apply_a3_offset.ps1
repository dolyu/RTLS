# Set range_offset_m_by_anchor {"A3": -1.4} in pi01 /etc/rtls/engine.json and restart rtls-engine
# (2026-12-17: A3 ranges read ~0.8 m long vs the other anchors, data/fieldtest_20261217/anchor_bias).
# Backup: /etc/rtls/engine.json.bak-a3offset.  Undo: tools\apply_a3_offset.ps1 -Undo
param([switch]$Undo, [string]$Pi = "192.168.50.3")
if ($Undo) {
    ssh -o BatchMode=yes "crois@$Pi" "sudo cp -p /etc/rtls/engine.json.bak-a3offset /etc/rtls/engine.json && sudo systemctl restart rtls-engine && echo engine `$(systemctl is-active rtls-engine)"
    exit
}
$py = 'import json; p="/etc/rtls/engine.json"; c=json.load(open(p)); c["range_offset_m_by_anchor"]={"A3": -1.4}; json.dump(c, open(p, "w"), indent=2, ensure_ascii=False); print(c["range_offset_m"], c["range_offset_m_by_anchor"])'
$py | ssh -o BatchMode=yes "crois@$Pi" "sudo cp -n -p /etc/rtls/engine.json /etc/rtls/engine.json.bak-a3offset && sudo python3 - && sudo systemctl restart rtls-engine && echo engine `$(systemctl is-active rtls-engine)"
