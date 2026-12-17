# Set range_gate base_m=0.5, reset_after_ms=300 in pi01 /etc/rtls/engine.json and restart rtls-engine
# (2026-12-17 field test, data/fieldtest_20261217/gate_compare.md). Backup: /etc/rtls/engine.json.bak-20261217
# Undo: tools\apply_gate.ps1 -Undo   (restores the backup and restarts)
param([switch]$Undo, [string]$Pi = "192.168.50.3")
if ($Undo) {
    ssh -o BatchMode=yes "crois@$Pi" "sudo cp -p /etc/rtls/engine.json.bak-20261217 /etc/rtls/engine.json && sudo systemctl restart rtls-engine && systemctl is-active rtls-engine"
    exit
}
$py = 'import json; p="/etc/rtls/engine.json"; c=json.load(open(p)); c["range_gate"].update(base_m=0.5, reset_after_ms=300); json.dump(c, open(p, "w"), indent=2, ensure_ascii=False); print(c["range_gate"])'
$py | ssh -o BatchMode=yes "crois@$Pi" "sudo cp -n -p /etc/rtls/engine.json /etc/rtls/engine.json.bak-20261217 && sudo python3 - && sudo systemctl restart rtls-engine && echo engine `$(systemctl is-active rtls-engine)"
