<#
.SYNOPSIS
  Set the clocks of the 4 RTLS Pis to this PC's clock (UTC), then show each Pi's offset.

.DESCRIPTION
  The Pis have no RTC. After a power cycle they resume from the time fake-hwclock saved at the
  last shutdown, so on a site without internet they can be hours or days off and differ from each
  other by tens of seconds. The engine on pi01 mixes rx_ts_ms from several Pis, so a skew between
  Pis makes the range gate reject almost every range (see the 2026-12-17 field test).

  For each Pi this opens ssh, waits until the remote shell is ready, then sends the PC's current
  UTC epoch over stdin and runs `sudo date -u -s @<epoch>` there, so the ssh connect time does not
  add to the error (only the one-way LAN delay, a few ms). Then `chronyc makestep` is run.

  -CheckOnly only measures the offsets and changes nothing.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\set_time.ps1 -CheckOnly
  powershell -ExecutionPolicy Bypass -File tools\set_time.ps1
  powershell -ExecutionPolicy Bypass -File tools\set_time.ps1 -RestartEngine
#>
param(
    [switch]$CheckOnly,
    [switch]$RestartEngine,
    [string]$User = "crois",
    [string[]]$Hosts = @("192.168.50.3", "192.168.50.4", "192.168.50.5", "192.168.50.6")
)
$ErrorActionPreference = "Stop"

function Get-PcEpoch {
    $ticks = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    return ($ticks / 1000.0).ToString("0.000", [Globalization.CultureInfo]::InvariantCulture)
}

# Runs $Remote on the Pi; the remote side prints READY, reads one line (the PC epoch) and continues.
# Returns @{ Sent = <epoch sent>; Out = <remaining stdout lines> }.
function Invoke-TimedSsh([string]$HostName, [string]$Remote) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "ssh"
    $psi.Arguments = "-o BatchMode=yes -o ConnectTimeout=10 $User@$HostName `"$Remote`""
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $line = $p.StandardOutput.ReadLine()
    if ($line -ne "READY") {
        $err = $p.StandardError.ReadToEnd()
        throw "no READY from $HostName (got '$line') $err"
    }
    $sent = Get-PcEpoch
    $p.StandardInput.WriteLine($sent)
    $p.StandardInput.Close()
    $out = $p.StandardOutput.ReadToEnd()
    $p.WaitForExit(30000) | Out-Null
    return @{ Sent = [double]$sent; Out = $out.Trim() }
}

if (-not $CheckOnly) {
    foreach ($h in $Hosts) {
        $remote = 'echo READY; read t; sudo date -u -s @$t >/dev/null && sudo chronyc -a makestep >/dev/null 2>&1; echo set'
        try {
            $r = Invoke-TimedSsh $h $remote
            Write-Host ("{0,-14} set to {1} ({2})" -f $h, $r.Sent, $r.Out)
        } catch { Write-Warning "$h : $_" }
    }
    # Save now so a reboot resumes from about this time instead of the old one: systemd starts the
    # clock from the mtime of /var/lib/systemd/timesync/clock (see tools/clock/), fake-hwclock if present.
    foreach ($h in $Hosts) {
        & ssh -n -o BatchMode=yes -o ConnectTimeout=10 "$User@$h" "sudo mkdir -p /var/lib/systemd/timesync && sudo touch /var/lib/systemd/timesync/clock; command -v fake-hwclock >/dev/null && sudo fake-hwclock save; true" 2>$null
    }
}

Write-Host ""
Write-Host "Offset Pi - PC (s), measured over ssh after connect:"
foreach ($h in $Hosts) {
    try {
        $r = Invoke-TimedSsh $h 'echo READY; read t; date -u +%s.%N; hostname; chronyc -n tracking | grep -E \"^(Reference|Leap)\" | tr -s \" \" | paste -sd \";\"'
        $lines = $r.Out -split "`n"
        $pi = [double]::Parse($lines[0], [Globalization.CultureInfo]::InvariantCulture)
        Write-Host ("{0,-14} {1,-10} {2,8:+0.000;-0.000}  {3}" -f $h, $lines[1].Trim(), ($pi - $r.Sent), ($lines[2..9] -join ' '))
    } catch { Write-Warning "$h : $_" }
}

if ($RestartEngine -and -not $CheckOnly) {
    & ssh -n -o BatchMode=yes "$User@$($Hosts[0])" "sudo systemctl restart rtls-engine && systemctl is-active rtls-engine"
}
