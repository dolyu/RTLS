# Back up pi01 engine/web code and config, then deploy engine + web (tools/deploy.sh central).
# Field files kept: /var/lib/rtls/layout.json is not touched by deploy.sh; /etc/rtls/engine.json is
# REPLACED by config/engine.json, which is older than the live one (see CLAUDE.md): compare them before running this.
# Rollback: tools\deploy_central_safe.ps1 -Rollback   (restores the newest backup and restarts engine + web)
param([switch]$Rollback, [string]$Pi = "192.168.50.3")
$ErrorActionPreference = "Stop"
if ($Rollback) {
    ssh -o BatchMode=yes "crois@$Pi" 'b=$(ls -d ~/rtls_backup/* | tail -1); echo "restore $b"; cp -a $b/engine/. ~/rtls/engine/ && cp -a $b/web/. ~/rtls/web/ && sudo install -m644 $b/engine.json /etc/rtls/engine.json && sudo systemctl restart rtls-engine rtls-web && echo "engine $(systemctl is-active rtls-engine) web $(systemctl is-active rtls-web)"'
    exit
}
ssh -o BatchMode=yes "crois@$Pi" 'b=~/rtls_backup/$(date +%Y%m%d_%H%M%S); mkdir -p $b && cp -a ~/rtls/engine ~/rtls/web $b/ && cp -p /etc/rtls/engine.json $b/ && echo "backup $b"'
if ($LASTEXITCODE -ne 0) { throw "backup on $Pi failed, nothing deployed" }
$env:RTLS_PI01 = $Pi
Push-Location (Split-Path $PSScriptRoot)
try { & "C:\Program Files\Git\bin\bash.exe" tools/deploy.sh central } finally { Pop-Location; Remove-Item Env:RTLS_PI01 }
