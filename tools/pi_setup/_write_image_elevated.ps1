# burn_sd.ps1 이 관리자 권한으로 호출하는 내부 스크립트. 직접 실행하지 마세요.
# 압축 해제된 .img 를 \\.\PhysicalDriveN 에 그대로 쓰고, 다시 읽어 sha256 으로 검증한다.
param(
    [Parameter(Mandatory = $true)][int]$DiskNumber,
    [Parameter(Mandatory = $true)][long]$ExpectSize,
    [Parameter(Mandatory = $true)][string]$Image,
    [Parameter(Mandatory = $true)][string]$Log
)
$ErrorActionPreference = 'Stop'
function Write-Log($m) { $l = "[{0:HH:mm:ss}] (admin) {1}" -f (Get-Date), $m; Write-Host $l; try { Add-Content -Path $Log -Value $l -Encoding UTF8 } catch {} }
try {
    $d = Get-Disk -Number $DiskNumber
    if ($d.IsBoot -or $d.IsSystem) { throw "디스크 $DiskNumber 는 시스템 디스크입니다. 중단." }
    if ($d.BusType -notin @('USB','SD','MMC')) { throw "디스크 $DiskNumber BusType=$($d.BusType). 중단." }
    if ($d.Size -ne $ExpectSize) { throw "디스크 $DiskNumber 크기가 달라졌습니다. 중단." }
    $imgLen = (Get-Item $Image).Length
    if ($imgLen % 512 -ne 0 -or $imgLen -gt $d.Size) { throw "이미지 크기 이상: $imgLen" }

    Write-Log "디스크 $DiskNumber 파티션 삭제(Clear-Disk)"
    if ($d.PartitionStyle -ne 'RAW') { Clear-Disk -Number $DiskNumber -RemoveData -RemoveOEM -Confirm:$false }

    [long]$chunk = 4MB
    $buf = New-Object byte[] $chunk
    $src = [IO.File]::OpenRead($Image)
    $dst = New-Object IO.FileStream("\\.\PhysicalDrive$DiskNumber", [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite, 4096, [IO.FileOptions]::WriteThrough)
    $sw = [Diagnostics.Stopwatch]::StartNew(); $done = 0L; $nextPct = 10
    try {
        while (($n = $src.Read($buf, 0, $chunk)) -gt 0) {
            $dst.Write($buf, 0, $n); $done += $n
            $pct = [int](100 * $done / $imgLen)
            if ($pct -ge $nextPct) { Write-Log ("쓰기 {0}% ({1:N0} MB, {2:N1} MB/s)" -f $pct, ($done/1MB), ($done/1MB/$sw.Elapsed.TotalSeconds)); $nextPct += 10 }
        }
        $dst.Flush()
    } finally { $src.Close(); $dst.Close() }
    Write-Log "쓰기 완료 $([int]$sw.Elapsed.TotalSeconds)s. 읽어서 검증 중..."

    $sha = [Security.Cryptography.SHA256]::Create()
    $rd = New-Object IO.FileStream("\\.\PhysicalDrive$DiskNumber", [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite, 4096, [IO.FileOptions]::None)
    try {
        $left = $imgLen
        while ($left -gt 0) {
            $want = [int][Math]::Min($chunk, $left)
            $n = $rd.Read($buf, 0, $want); if ($n -le 0) { throw "읽기 실패" }
            [void]$sha.TransformBlock($buf, 0, $n, $null, 0); $left -= $n
        }
        [void]$sha.TransformFinalBlock($buf, 0, 0)
    } finally { $rd.Close() }
    $cardHash = ([BitConverter]::ToString($sha.Hash) -replace '-','').ToLower()
    $imgHash  = (Get-FileHash $Image -Algorithm SHA256).Hash.ToLower()
    if ($cardHash -ne $imgHash) { throw "검증 실패: 카드 $cardHash / 이미지 $imgHash" }
    Write-Log "검증 OK ($imgHash)"
    Update-Disk -Number $DiskNumber -ErrorAction SilentlyContinue
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    Start-Sleep 8
    exit 2
}
