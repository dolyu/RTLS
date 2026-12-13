# crois 사용자가 sudo를 비밀번호 없이 쓰도록 설정 (Pi마다 비밀번호 1번)
$ips = "192.168.45.121", "192.168.45.188", "192.168.45.100", "192.168.45.137"
$n = 0
foreach ($ip in $ips) {
    $n++
    Write-Host ""
    Write-Host "=== rtls-pi0$n ($ip) : crois 비밀번호를 입력하세요 ===" -ForegroundColor Cyan
    ssh -t crois@$ip "echo 'crois ALL=(ALL) NOPASSWD: ALL' | sudo tee /tmp/010_crois-nopasswd >/dev/null && sudo visudo -cf /tmp/010_crois-nopasswd && sudo install -m 0440 -o root -g root /tmp/010_crois-nopasswd /etc/sudoers.d/010_crois-nopasswd && sudo rm -f /tmp/010_crois-nopasswd && echo SUDO-NOPASSWD-OK"
}
Write-Host ""
Write-Host "=== 확인 ===" -ForegroundColor Cyan
foreach ($ip in $ips) {
    $r = ssh -o BatchMode=yes crois@$ip "sudo -n true && hostname" 2>$null
    if ($r) { Write-Host "$ip OK ($r)" -ForegroundColor Green } else { Write-Host "$ip 실패" -ForegroundColor Red }
}
Write-Host "`n끝났어요. 이후 세팅은 Claude가 자동으로 진행해요." -ForegroundColor Yellow
Read-Host "`n창을 닫으려면 Enter"