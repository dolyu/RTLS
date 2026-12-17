# Install rtls-clock-save.timer on the 4 Pis (see README.md). Undo: -Remove
param([switch]$Remove, [string[]]$Hosts = @("192.168.50.3", "192.168.50.4", "192.168.50.5", "192.168.50.6"))
$dir = $PSScriptRoot
foreach ($h in $Hosts) {
    if ($Remove) {
        ssh -n -o BatchMode=yes "crois@$h" "sudo systemctl disable --now rtls-clock-save.timer; sudo rm -f /etc/systemd/system/rtls-clock-save.service /etc/systemd/system/rtls-clock-save.timer; sudo systemctl daemon-reload; echo `$(hostname) removed"
        continue
    }
    scp -q -o BatchMode=yes "$dir\rtls-clock-save.service" "$dir\rtls-clock-save.timer" "crois@${h}:/tmp/"
    ssh -n -o BatchMode=yes "crois@$h" "sudo install -m 644 /tmp/rtls-clock-save.service /tmp/rtls-clock-save.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now rtls-clock-save.timer >/dev/null 2>&1 && sudo systemctl start rtls-clock-save.service && echo `$(hostname) `$(systemctl is-active rtls-clock-save.timer) clock=`$(stat -c %y /var/lib/systemd/timesync/clock | cut -c1-19)"
}
