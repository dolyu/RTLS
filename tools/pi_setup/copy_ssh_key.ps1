# Pi 4대에 PC의 SSH 공개키를 등록한다. Pi마다 crois 비밀번호를 한 번씩 입력하면 된다.
$ips = "192.168.45.121", "192.168.45.188", "192.168.45.100", "192.168.45.137"
$pub = Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" -Raw
foreach ($ip in $ips) {
    Write-Host ""
    Write-Host "=== $ip : crois 비밀번호를 입력하세요 ===" -ForegroundColor Cyan
    $pub | ssh -o StrictHostKeyChecking=accept-new crois@$ip "mkdir -p ~/.ssh && chmod 700 ~/.ssh && grep -qxF '$($pub.Trim())' ~/.ssh/authorized_keys 2>/dev/null || cat >> ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys && echo KEY-OK"
}
Write-Host ""
Write-Host "=== 확인 (비밀번호 없이 접속되면 성공) ===" -ForegroundColor Cyan
foreach ($ip in $ips) {
    $h = ssh -o BatchMode=yes -o ConnectTimeout=5 crois@$ip hostname 2>$null
    if ($h) { Write-Host "$ip OK ($h)" -ForegroundColor Green } else { Write-Host "$ip 실패" -ForegroundColor Red }
}
Read-Host "`n창을 닫으려면 Enter"
