#!/bin/bash
# usage: sudo bash pi_identify.sh N   -> hostname rtls-pi0N, ACT LED blinks N times repeatedly for 10 min
set -e
N="$1"; NAME="rtls-pi0$N"
hostnamectl set-hostname "$NAME"
if grep -q '^127\.0\.1\.1' /etc/hosts; then sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$NAME/" /etc/hosts; else printf '127.0.1.1\t%s\n' "$NAME" >> /etc/hosts; fi
systemctl restart avahi-daemon 2>/dev/null || true
cat > /tmp/blink.sh <<EOF
L=/sys/class/leds/ACT
echo none > \$L/trigger
end=\$((SECONDS+600))
while [ \$SECONDS -lt \$end ]; do
  for i in \$(seq $N); do echo 1 > \$L/brightness; sleep 0.3; echo 0 > \$L/brightness; sleep 0.4; done
  sleep 2
done
echo mmc0 > \$L/trigger
EOF
setsid nohup bash /tmp/blink.sh >/dev/null 2>&1 < /dev/null &
echo "DONE: $(hostname) - ACT LED blinks $N times, repeating for 10 min"