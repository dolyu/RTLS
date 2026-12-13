# 4대 Pi에 pi_setup.sh 실행 (Wi-Fi 모드) -> 재부팅
#   -NoPasswdSudo : crois 사용자가 sudo를 비밀번호 없이 쓰도록 /etc/sudoers.d/010_crois-nopasswd 추가
# Pi마다 sudo 비밀번호(crois 비밀번호)를 한 번 묻는다 (NOPASSWD 설정 후엔 안 물음).
param([switch]$NoPasswdSudo)
$ErrorActionPreference = "Stop"
$ips = "192.168.45.121", "192.168.45.188", "192.168.45.100", "192.168.45.137"   # pi01..pi04
$broker = $ips[0]
$dir = $PSScriptRoot

# 4대 공통 MQTT 비밀번호를 랜덤 생성 (화면/로그에 출력하지 않음, 임시파일은 끝나면 삭제)
$chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 24; $rng.GetBytes($bytes)
$pass = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
$tmp = Join-Path $env:TEMP ("mq_" + [guid]::NewGuid().ToString("N"))
[IO.File]::WriteAllText($tmp, "$pass`n")

$envs = "PI_IPS='$($ips -join ' ')' BROKER_IP=$broker CHRONY_ALLOW=192.168.45.0/24 MQTT_PASS_STDIN=1"
$sudoers = ""
if ($NoPasswdSudo) {
    $sudoers = "echo 'crois ALL=(ALL) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/010_crois-nopasswd >/dev/null && sudo chmod 440 /etc/sudoers.d/010_crois-nopasswd && sudo visudo -cq && "
}
try {
    for ($i = 0; $i -lt 4; $i++) {
        $ip = $ips[$i]; $n = $i + 1
        Write-Host ""
        Write-Host "=== [$n/4] $ip -> rtls-pi0$n 세팅 (sudo 비밀번호를 물으면 crois 비밀번호 입력) ===" -ForegroundColor Cyan
        scp -q "$dir\pi_setup.sh" "$dir\pi_check.sh" "crois@${ip}:/tmp/"
        scp -q $tmp "crois@${ip}:/tmp/mqtt_pass"
        ssh -t crois@$ip "chmod 600 /tmp/mqtt_pass && cp /tmp/pi_check.sh ~/pi_check.sh && $sudoers sudo env $envs bash /tmp/pi_setup.sh $n < /tmp/mqtt_pass; rc=`$?; rm -f /tmp/mqtt_pass; echo SETUP_RC=`$rc"
    }
    Write-Host "`n=== 4대 재부팅 ===" -ForegroundColor Cyan
    foreach ($ip in $ips) { ssh -t crois@$ip "sudo systemctl reboot" 2>$null }
} finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
Write-Host "`n완료. 1~2분 뒤 재부팅이 끝나면 Claude에게 알려주세요." -ForegroundColor Yellow
Read-Host "`n창을 닫으려면 Enter"
