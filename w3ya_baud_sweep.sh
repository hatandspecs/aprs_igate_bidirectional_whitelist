#!/bin/bash
# w3ya_baud_sweep.sh -- does W3YA-1's length edge move with this station's bit rate?
#
# Question (2026-12-18, w3ya-kpc3-clock-and-deviation article): if W3YA-1's
# receiver loses bit timing over the length of a frame, because the gap
# between its bit clock and the sender's is more than its timing loop can
# correct, the edge near 83 to 89 B moves when the sender's bit rate moves:
# longer frames pass at one sign of offset and fewer at the other. If the
# edge holds at +-1%, bit timing is not what sets it.
#
# Design: four blocks at 1200, 1212 (+1%), 1188 (-1%), 1200 baud. Each block
# is w3ya_matrix.py at 76, 83 and 89 B on-air, six cycles in shuffled order,
# 30 s apart, message format to TESTLEN, path W3YA-1 by name: the same frames
# as the 2026-11-29 E1 run, whose 1200-baud baseline was 76 B 10/24, 83 B
# 10/24, 89 B 0/24. Lengths are the frame as sent, which is the frame W3YA-1
# receives: naming W3YA-1 puts its address in the frame already, and its relay
# only sets the has-been-repeated bit.
#
# Only the bit rate changes. Dire Wolf's MODEM line sets it apart from the
# 1200/2200 Hz tones; gen_packets on the Pi confirmed the timing scales and
# that Dire Wolf still decodes 1200-baud frames with its receiver set 1% off,
# so this station's copy of W3YA-1's relays is not lost in the offset blocks.
# Each block's W3YA-1 beacon copy rate is the check on that.
#
# Runs on the Pi as igate (the service's own user, so no sudo). Changes only
# MODEM and KISS_PORT in igate.conf, from a backup that is restored on exit,
# Ctrl-C and errors included, then verified: MODEM 1200, KISSPORT 0.
#
#   nohup ./w3ya_baud_sweep.sh > baud_sweep.out 2>&1 &
#   ./w3ya_baud_sweep.sh --dry-run      # plan only, touches nothing
set -u
IG=/opt/aprs-igate
CONF=$IG/igate.conf
BAK=$CONF.bak-baud-2026-12-18
HERE=$(cd "$(dirname "$0")" && pwd)
# Defaults are the 2026-12-18 +-1% run. The step sweep that followed ran with
#   BLOCKS="C:1200 D:1182 E:1218 F:1170 G:1230 H:1242 I:1164 J:1254 K:1200" \
#   LENGTHS=76 INTERVAL=20 ./w3ya_baud_sweep.sh
BLOCKS=${BLOCKS:-"A:1200 P:1212 M:1188 B:1200"}
LENGTHS=${LENGTHS:-76,83,89}
CYCLES=${CYCLES:-6}
INTERVAL=${INTERVAL:-30}
SEED0=1218

say() { echo "$(date '+%F %T')  $*"; }

if [ "${1:-}" = "--dry-run" ]; then
  for b in $BLOCKS; do
    m=${b%%:*}; baud=${b#*:}
    say "block $m at $baud baud"
    python3 "$HERE/w3ya_matrix.py" --station KD3CCO-10=127.0.0.1:8001 --lengths $LENGTHS \
      --cycles $CYCLES --interval $INTERVAL --marker "$m" --seed $((SEED0 + $(printf %d "'$m"))) --max-frames 60 --dry-run | head -4
  done
  exit 0
fi

grep -q '^MODEM = 1200$' "$CONF" && grep -q '^KISS_PORT = 0$' "$CONF" \
  || { say "igate.conf is not at MODEM 1200 / KISS_PORT 0; refusing to start"; exit 1; }
[ -e "$BAK" ] || cp -p "$CONF" "$BAK"
orig=$(md5sum < "$BAK" | cut -c1-32)
say "backup $BAK md5 $orig"

restore() {
  trap - EXIT INT TERM
  say "restoring igate.conf"
  cp -p "$BAK" "$CONF"
  (cd "$IG" && ./deploy_igate.sh restart) > /dev/null 2>&1
  sleep 5
  now=$(md5sum < "$CONF" | cut -c1-32)
  say "igate.conf md5 $now (backup $orig)"
  grep -E '^(MODEM|KISSPORT|IGTXVIA)' "$IG/run/direwolf.conf"
  ss -ltn | grep -q ':8001 ' && say "WARNING: 8001 still listening" || say "nothing listening on 8001"
  (cd "$IG" && ./deploy_igate.sh is-running) && say "gateway running" || say "WARNING: gateway not running"
}
trap restore EXIT
trap 'say "interrupted"; exit 130' INT TERM

for b in $BLOCKS; do
  m=${b%%:*}; baud=${b#*:}
  sed -i -e "s/^MODEM = .*/MODEM = $baud/" -e "s/^KISS_PORT = .*/KISS_PORT = 8001/" "$CONF"
  say "block $m: MODEM $baud, restarting"
  (cd "$IG" && ./deploy_igate.sh restart) > /dev/null 2>&1
  for i in $(seq 60); do ss -ltn | grep -q ':8001 ' && break; sleep 2; done
  ss -ltn | grep -q ':8001 ' || { say "KISS port never opened; stopping"; exit 1; }
  grep -q "^MODEM    $baud\$" "$IG/run/direwolf.conf" || { say "rendered MODEM is not $baud; stopping"; exit 1; }
  grep -a "baud" "$IG/run/direwolf.log" | tail -1 | sed 's/\x1b\[[0-9;]*m//g'
  sleep 20
  say "block $m: sending"
  python3 "$HERE/w3ya_matrix.py" --station KD3CCO-10=127.0.0.1:8001 --lengths $LENGTHS \
    --cycles $CYCLES --interval $INTERVAL --marker "$m" --seed $((SEED0 + $(printf %d "'$m"))) --max-frames 60 \
    || { say "matrix run failed; stopping"; exit 1; }
  sleep 20
  say "block $m: done"
done
say "all blocks sent"
