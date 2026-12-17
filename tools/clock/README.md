# Pi clock save (no RTC, no internet)

The Pis have no RTC and fake-hwclock is not installed. At boot systemd sets the clock from the
mtime of `/var/lib/systemd/timesync/clock`, which was last touched on 2026-12-13, so every reboot
went back to that date. This timer touches the file every minute, so a reboot resumes from about
the last minute the Pi was on (late by the time it was off).

Install (each Pi):

    sudo cp rtls-clock-save.service rtls-clock-save.timer /etc/systemd/system/
    sudo systemctl daemon-reload && sudo systemctl enable --now rtls-clock-save.timer

Undo: `sudo systemctl disable --now rtls-clock-save.timer && sudo rm /etc/systemd/system/rtls-clock-save.*`

After a power-off the clock is still late by the off time: run `tools/set_time.ps1` from the PC after
power-on. pi02-04 follow pi01 by chrony (`server rtls-broker`), so pi01 is the one that matters.
OnBootSec=2min leaves time to run set_time.ps1 before the first save after boot.
