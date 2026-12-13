<#
  burn_sd.ps1 - RTLS용 Raspberry Pi SD카드 굽기 (Raspberry Pi OS Lite 64-bit, cloud-init 초기설정)

  사용법 (일반 PowerShell 창에서):
      powershell -ExecutionPolicy Bypass -File D:\project\crois\RTLS\pi_setup\burn_sd.ps1 -Number 2

  - 호스트명 rtls-pi0N, 사용자 crois(-User로 변경), SSH(비밀번호), Asia/Seoul, 키보드 us, Wi-Fi 국가 KR, eth0 DHCP
  - pi 비밀번호와 Wi-Fi SSID/비밀번호는 매번 이 창에서 직접 입력 (저장/로그 안 함)
    * pi 비밀번호는 SHA-512 crypt 해시로, Wi-Fi 비밀번호는 WPA PSK(64자리 hex)로만 카드에 기록
  - 카드 쓰기는 관리자 권한 필요 → UAC 창에서 "예"
#>
param(
    [Parameter(Mandatory = $true)][ValidateRange(1, 4)][int]$Number,
    [string]$Image = "",
    [string]$User = "crois",
    [switch]$ConfigOnly   # 이미 구워진 카드에 설정만 다시 넣기 (지우기/쓰기 안 함, UAC 없음)
)
$ErrorActionPreference = 'Stop'
$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Host_   = "rtls-pi0$Number"
$LogDir  = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force $LogDir | Out-Null
$Log     = Join-Path $LogDir "burn_$Host_.log"
function Write-Log($m) { $l = "[{0:HH:mm:ss}] {1}" -f (Get-Date), $m; Write-Host $l; try { Add-Content -Path $Log -Value $l -Encoding UTF8 } catch {} }
try { Set-Content -Path $Log -Value "=== burn $Host_ $(Get-Date -Format s) ===" -Encoding UTF8 } catch {}

try {
    # ---------- 1. 이미지 ----------
    if (-not $Image) {
        $Image = Get-ChildItem (Join-Path $Root 'images') -Filter '*raspios*arm64-lite.img.xz' |
                 Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
    if (-not $Image -or -not (Test-Path $Image)) { throw "이미지 파일이 없습니다 (pi_setup\images)." }
    $shaFile = "$Image.sha256"
    if (Test-Path $shaFile) {
        Write-Log "이미지 sha256 검증 중..."
        $want = ((Get-Content $shaFile -Raw).Trim() -split '\s+')[0].ToLower()
        $got  = (Get-FileHash $Image -Algorithm SHA256).Hash.ToLower()
        if ($want -ne $got) { throw "sha256 불일치: $got" }
        Write-Log "sha256 OK"
    }
    Write-Log "이미지: $Image"
    $RawImg = $Image -replace '\.xz$', ''
    if (-not (Test-Path $RawImg)) {
        Write-Log "압축 해제 중 (WSL xz, 몇 분 소요)..."
        $wslPath = (wsl -d Ubuntu-24.04 -- wslpath -a ($Image -replace '\\','/')).Trim()
        wsl -d Ubuntu-24.04 -- xz -dkT0 $wslPath
        if (-not (Test-Path $RawImg)) { throw "압축 해제 실패" }
    }
    Write-Log "쓰기용 이미지: $RawImg"

    # ---------- 2. 대상 디스크 ----------
    $cands = @(Get-Disk | Where-Object {
        $_.BusType -in @('USB','SD','MMC') -and -not $_.IsBoot -and -not $_.IsSystem -and
        $_.Size -ge 14GB -and $_.Size -le 34GB })
    Get-Disk | Select-Object Number, FriendlyName, BusType, @{n='GB';e={[math]::Round($_.Size/1GB,1)}}, IsBoot, IsSystem | Format-Table -Auto | Out-String | Write-Host
    if ($cands.Count -ne 1) { throw "SD카드 후보 디스크가 정확히 1개가 아닙니다 ($($cands.Count)개). 카드 1장만 꽂고 다시 실행하세요." }
    $d = $cands[0]
    $desc = "디스크 {0}: {1} ({2}, {3:N1} GB)" -f $d.Number, $d.FriendlyName, $d.BusType, ($d.Size/1GB)
    Write-Log "대상 $desc"
    Write-Host ""
    if ($ConfigOnly) { Write-Log "ConfigOnly: 카드 지우기/쓰기 생략, bootfs 설정만 넣음" } else {
    Write-Host "  >>> $desc 의 모든 데이터를 지우고 $Host_ 로 굽습니다. <<<" -ForegroundColor Yellow
    $ans = Read-Host "  진행하려면 yes 입력 후 Enter"
    if ($ans.Trim() -ne 'YES') { throw "사용자가 취소했습니다." } }

    # ---------- 3. 비밀번호/Wi-Fi 입력 ----------
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = $utf8
    function ConvertTo-Plain($s) { $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s); try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) } }
    while ($true) {
        $p1 = ConvertTo-Plain (Read-Host "  $User 사용자 비밀번호" -AsSecureString)
        $p2 = ConvertTo-Plain (Read-Host "  $User 비밀번호 확인" -AsSecureString)
        if ($p1 -and $p1 -ceq $p2) { break }
        Write-Host "  비밀번호가 비었거나 일치하지 않습니다. 다시 입력하세요." -ForegroundColor Red
    }
    $hash = ($p1 | wsl -d Ubuntu-24.04 -- sh -c "sed '1s/^\xef\xbb\xbf//' | tr -d '\r' | openssl passwd -6 -stdin")
    $p1 = $null; $p2 = $null
    if ($hash -notmatch '^\$6\$') { throw "비밀번호 해시 생성 실패 (WSL openssl)" }
    Write-Log "$User 비밀번호 해시 생성 OK"

    $ssid = Read-Host "  Wi-Fi SSID (Wi-Fi 안 쓰면 Enter)"
    $pskHex = $null
    if ($ssid) {
        while ($true) {
            $w = ConvertTo-Plain (Read-Host "  Wi-Fi 비밀번호" -AsSecureString)
            if ($w.Length -ge 8 -and $w.Length -le 63) { break }
            Write-Host "  WPA 비밀번호는 8~63자입니다." -ForegroundColor Red
        }
        $py = 'import sys,hashlib;d=sys.stdin.buffer.read().decode(''utf-8-sig'').replace(chr(13),'''').split(chr(10));print(hashlib.pbkdf2_hmac(''sha1'',d[1].encode(),d[0].encode(),4096,32).hex())'
        $pskHex = (("$ssid`n$w`n") | wsl -d Ubuntu-24.04 -- python3 -c $py).Trim()
        $w = $null
        if ($pskHex -notmatch '^[0-9a-f]{64}$') { throw "Wi-Fi PSK 생성 실패" }
        Write-Log "Wi-Fi 설정 포함 (PSK 해시로 저장)"
    } else { Write-Log "Wi-Fi 설정 없음 (유선만)" }

    # ---------- 4. cloud-init 파일 생성 (임시 폴더) ----------
    $stage = Join-Path $env:TEMP ("rtls_ci_" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $stage | Out-Null
    function Save-LF($path, $text) { [IO.File]::WriteAllText($path, ($text -replace "`r`n", "`n"), $utf8) }
    function Q($s) { '"' + ($s -replace '\\', '\\' -replace '"', '\"') + '"' }

    $userData = @"
#cloud-config
hostname: $Host_
manage_etc_hosts: true
timezone: Asia/Seoul
keyboard:
  model: pc105
  layout: "us"
users:
  - name: $User
    groups: users,adm,dialout,audio,netdev,video,plugdev,cdrom,games,input,gpio,spi,i2c,render,sudo
    shell: /bin/bash
    lock_passwd: false
    passwd: $hash
enable_ssh: true
ssh_pwauth: true
runcmd:
  - [ sh, -c, "raspi-config nonint do_wifi_country KR || true" ]
  - [ sh, -c, "systemctl enable --now ssh || true" ]
"@
    $net = @"
network:
  version: 2
  renderer: NetworkManager
  ethernets:
    eth0:
      dhcp4: true
      optional: true
"@
    if ($ssid) {
        $net += @"

  wifis:
    wlan0:
      dhcp4: true
      optional: true
      regulatory-domain: "KR"
      access-points:
        $(Q $ssid):
          password: "$pskHex"
"@
    }
    $meta = "instance_id: $Host_-$(Get-Date -Format yyyyMMddHHmmss)`n"
    Save-LF (Join-Path $stage 'user-data') ($userData + "`n")
    Save-LF (Join-Path $stage 'network-config') ($net + "`n")
    Save-LF (Join-Path $stage 'meta-data') $meta
    $hash = $null; $pskHex = $null

    # ---------- 5. 카드 쓰기 (관리자) ----------
    if (-not $ConfigOnly) {
    Write-Log "카드 쓰기 시작 - UAC 창에서 '예'를 눌러주세요."
    $helper = Join-Path $Root '_write_image_elevated.ps1'
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @(
        '-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$helper`"",
        '-DiskNumber', $d.Number, '-ExpectSize', $d.Size, '-Image', "`"$RawImg`"", '-Log', "`"$Log`"")
    if ($p.ExitCode -ne 0) { throw "이미지 쓰기 실패 (exit $($p.ExitCode)). 로그 확인: $Log" } }

    # ---------- 6. bootfs에 설정 복사 ----------
    Write-Log "bootfs 파티션 찾는 중..."
    $boot = $null
    for ($i = 0; $i -lt 30 -and -not $boot; $i++) {
        Update-HostStorageCache -ErrorAction SilentlyContinue
        $boot = Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue |
                Where-Object { $_.DriveLetter -and (Test-Path "$($_.DriveLetter):\cmdline.txt") } | Select-Object -First 1
        if (-not $boot) { Start-Sleep 2 }
    }
    if (-not $boot) { $keep = $stage; $stage = $null; throw "bootfs 드라이브를 찾지 못했습니다. 카드를 뽑았다 다시 꽂고 알려주세요. (설정 파일 보관: $keep)" }
    $bd = "$($boot.DriveLetter):\"
    Write-Log "bootfs = $bd"
    foreach ($f in 'user-data','network-config','meta-data') { Copy-Item (Join-Path $stage $f) (Join-Path $bd $f) -Force }
    New-Item -ItemType File -Force (Join-Path $bd 'ssh') | Out-Null
    $cmd = (Get-Content (Join-Path $bd 'cmdline.txt') -Raw).Trim()
    if ($cmd -notmatch 'ieee80211_regdom=') { $cmd += ' cfg80211.ieee80211_regdom=KR' }
    Save-LF (Join-Path $bd 'cmdline.txt') ($cmd + "`n")
    Remove-Item -Recurse -Force $stage
    Write-Log "bootfs 파일: $((Get-ChildItem $bd -File | Where-Object Name -in 'user-data','network-config','meta-data','ssh','cmdline.txt' | ForEach-Object Name) -join ', ')"
    Write-Log "cmdline.txt: $cmd"
    Write-Log "DONE $Host_ - 작업 표시줄에서 '하드웨어 안전하게 제거' 후 카드를 뽑으세요."
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    if ($stage -and (Test-Path $stage)) { Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue }
    exit 1
}
finally {
    Write-Host ""; Read-Host "  창을 닫으려면 Enter" | Out-Null
}
