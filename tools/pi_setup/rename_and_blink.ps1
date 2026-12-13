# 4대 Pi 호스트명을 rtls-pi01~04로 바꾸고, 초록 ACT LED를 번호만큼 깜빡이게 한다(10분).
$map = [ordered]@{ "192.168.45.121" = 1; "192.168.45.188" = 2; "192.168.45.100" = 3; "192.168.45.137" = 4 }
$sh = Join-Path $PSScriptRoot "pi_identify.sh"
foreach ($ip in $map.Keys) {
    $n = $map[$ip]
    Write-Host ""
    Write-Host "=== $ip -> rtls-pi0$n : sudo 비밀번호(crois 비밀번호)를 입력하세요 ===" -ForegroundColor Cyan
    scp -q $sh "crois@${ip}:/tmp/pi_identify.sh"
    ssh -t crois@$ip "sudo bash /tmp/pi_identify.sh $n"
}
Write-Host ""
Write-Host "초록 LED가 1번 깜빡임=rtls-pi01, 2번=pi02, 3번=pi03, 4번=pi04 (2초 쉬고 반복, 10분간)" -ForegroundColor Yellow
Write-Host "각 Pi에 번호 라벨을 붙여주세요." -ForegroundColor Yellow
Read-Host "`n창을 닫으려면 Enter"