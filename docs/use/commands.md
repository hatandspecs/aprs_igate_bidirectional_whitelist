# Commands

Everything `deploy_igate.sh` does, plus the tools for reading the station's packet logs.

## Commands

| Command | Does |
|---|---|
| `config` | Validate every configuration layer; print the resolved settings, which layer supplied each, and every override (passcode masked) |
| `build` | Build the container image |
| `up` | Render `direwolf.conf`, apply audio levels, set radio freq/mode, start; then start the web monitor if `WEB_MONITOR = yes`. With the gateway already running, starts only the monitor |
| `down` | Stop the gateway (and remove the container), and the web monitor |
| `restart` | `down` then `up` |
| `status` | Running or not, and the web monitor's address; also writes `run/status.html` |
| `logs` | Follow the raw Direwolf log |
| `monitor` | Follow the log **annotated** — recommended. `monitor raw` omits decode detail. Needs `gawk` |
| `audio` | Report mixer control ranges, current values, and what Direwolf sees — for calibrating levels |
| `is-running` | Exit 0 if the gateway is up, 1 if not; prints a one-line detail. Mode-aware, no side effects — for scripts |
| `watchdog` | Check the radio and the gateway, and restart if something broke. Silent when all is well; run from a timer — see [Recovering by itself](#recovering-by-itself) |
| `uninstall` | Tear down to a zero state |

**`./igate-archive.sh`** is a separate script rather than a subcommand, run
daily by `igate-archive.timer`. It copies each rotated generation of the packet
log onto the card (named by content hash, so a chunk is never stored twice),
appends one row to `archive/daily-summary.tsv`, and prunes both to
`ARCHIVE_KEEP_DAYS`. Nothing it does transmits or restarts anything, so it is
safe to run by hand at any time.

**`igate_counts.py`** is the one place that decides what a line in the console
log means. `igate-archive.sh` calls it for the exact per-day `day_*` and
`rx_stations_*` columns, and `igate_web.py` imports its label map for the live
counters, so the page and the archive cannot come to mean different things by
"gated up". It reads nothing but logs, writes nothing, and is safe to run by
hand:

```
python3 igate_counts.py --day 2026-11-16 run/direwolf.log       # one day
python3 igate_counts.py --all-days archive/frames/*.log.gz      # the archive
python3 igate_counts.py --fields                                # the columns
```

`--all-days` over the archived chunks **prints** a row per day for every day
still held, which is how to recover those figures for days that predate the
columns. It does not write them into `daily-summary.tsv`; merging them back is
a hand job for now. Pass the chunks oldest first: an unstamped `[rx>ig]` line
is attributed to the stamp of the frame above it.

**A log with no `-T` timestamps reports `day_undated` and zeros, not traffic.**
Captures from before 2026-11-08 carry no stamps, and crediting such a chunk's
whole contents to the day it was asked about would be wrong by about eight
times. Against `archive-2026-10/frames-15ft-2026-10-30.log.gz` it reports
128,904 undated lines and no day at all — which is 29,803 received plus 444
transmitted plus 28,757 gated up plus 69,900 offered, the four counts `grep -c`
gives on the same file.

All take an optional config-file argument: `./deploy_igate.sh up field.conf`.

### Recovering by itself

`up` waits `DEVICE_WAIT` seconds for the radio before giving up, and on the Pi
`aprs-igate.service` retries a failed start every 30 seconds, so a gateway whose
radio is missing or switched off at boot comes up on its own once the radio does.

That leaves two failures that happen after a start has succeeded, both of which
leave the service "active" while nothing is being gated:

* **The interface is unplugged and replugged**, possibly into another port. It can
  come back as a different ALSA card, and Direwolf is holding the old one.
* **The USB device is reset in place** — by RF getting into the cable, or by the
  kernel. `lsusb` still lists it, the card number has not moved, and Direwolf runs
  on happily logging `Audio input device 0 error code -19` and decoding nothing.

`./deploy_igate.sh watchdog` is the answer to both. It takes no action at all
until `up` has succeeded once, and then each time it runs it:

1. re-resolves the radio's card from `USB_ID`, and says so once if the radio is
   absent — an unplugged radio is waited for, not restarted into;
2. restarts if the gateway should be running and is not;
3. restarts if the radio is now on a different ALSA card than Direwolf is using;
4. restarts if Direwolf has logged new audio-device errors since the last check;
5. and, when all of that is healthy, says so once if nothing has been decoded off
   the air for `RF_QUIET_MINUTES` (default 30; 0 turns it off).

That last one restarts nothing, because there is nothing to restart. A radio with
no CAT link cannot be asked whether it is switched on, tuned to the right
frequency, turned up, or still connected to an antenna — and with it dead, the
gateway goes on beaconing into it and reporting itself healthy. The only visible
symptom is that decodes stop, so that is what is watched:

```
watchdog: nothing decoded from RF in 31 minutes. The gateway is fine —
watchdog:   check the radio is switched on and charged, still on the right
watchdog:   frequency, volume up, and its antenna connected.
```

Said once, not once a minute, with a matching `watchdog: hearing RF again` when a
packet decodes. `./deploy_igate.sh status` shows the same thing as a
`Last RF decode:` line. Set `RF_QUIET_MINUTES` higher on a quiet band, where half
an hour without a packet is normal.

Where the gateway is a systemd service, the restart goes through
`systemctl restart aprs-igate.service` so the new Direwolf belongs to that unit
rather than to the watchdog's own; otherwise the watchdog does the stop and start
itself. A restart interrupts whatever is being gated and can wait `DEVICE_WAIT`
for the radio, so no more than one is done every three minutes — except that the
limit clears whenever the radio is seen to be missing, since a radio that has gone
away and come back is a new situation rather than a loop. Output is a line or two when it
acts and nothing when it does not, which is what makes it safe on a one-minute
timer.

The Raspberry Pi image installs `igate-watchdog.timer` (every minute) and a udev
rule that asks for the same check the moment a USB sound card appears, so a replug
usually recovers within seconds. A Pi built before the watchdog existed does not
need a new card: `./build_pi_image.sh watchdog-files` writes the units, sudoers
drop-in and udev rule out for copying, and PI-SETUP.md has the procedure under
"Updating a running pi-gate over SSH". On a laptop in
docker mode nothing runs it automatically; run it by hand, or from `cron`:

```bash
* * * * * cd ~/aprs_igate_bidirectional_whitelist && ./deploy_igate.sh watchdog
```

### `selftest` — prove the station can still do its job

```bash
./deploy_igate.sh selftest KD3CCO-7
```

Puts a real APRS message onto APRS-IS addressed to a whitelisted station, then
watches this gateway's log for four things and says which one failed:

| Step | Evidence | Means |
|---|---|---|
| 1 | the server accepted it | APRS-IS and the passcode are fine |
| 2 | `[ig>tx]` | the server routed it back to this gateway |
| 3 | `[0L]` | the gateway transmitted it |
| 4 | an `ack` heard on RF | **the addressee received it** |

Only step 4 is delivery. Steps 2 and 3 are Dire Wolf reporting its own
intentions, and a station whose radio cannot reach anything produces both of
them exactly as a working one does.

A beacon is not a substitute. A beacon proves the transmitter keys; it says
nothing about whether a message reaches a radio, and this gateway has spent
hours beaconing to the map while unable to deliver anything.

Defaults come from `SELFTEST_TO`, `SELFTEST_FROM` and `SELFTEST_TIMEOUT` in
`igate.conf`. The target must be a station that will acknowledge — one of your
own radios, switched on and in range — and must match the whitelist, or the
gateway will correctly refuse and the test will fail at step 3 for the right
reason.

### `reach` — which digipeaters repeat this station

```bash
./deploy_igate.sh reach
```

Counts the station's own transmissions against its own receiver hearing them
come back digipeated, and names what repeated them.

```
  transmitted by KD3CCO-10:       356
  repeats heard:                171
  repeats per transmission:     48%
  transmissions repeated:       26% to 48%
                                (94 to 171 of 356)

  By frame type — the downlink is the gated messages, not the beacons:
    beacons           278 sent   163 repeats  58%
    gated messages     78 sent     8 repeats  10%

Heard directly by:
  W3TM-10      114
  K3DNA        35
  W3YA-1       11
  N3SNN-3      11

Relayed onward by, on a second hop:
  W3YA-1       47
  WO3T-1       40
  W3TM-10      20

Chains:
  K3DNA then WO3T-1   1
```

**Two numbers, because the obvious one overstates.** Repeats are counted as log
lines, and a frame repeated by two digipeaters is two of them — so the ratio is
*repeats per transmission* and can exceed 100%. The share of transmissions that
came back at all is bounded rather than measured: the busiest single path
element is a floor, since any one element appears at most once in a frame's
path, and the total is a ceiling. The beacons are byte-identical and APRS
carries no sequence number, so nothing in the log narrows it further. Quoting
the ratio alone as "the fraction repeated" gives the ceiling.

**"Heard directly by" is the first real callsign in the path**, which is the
station that heard this one off the air. A digipeater consuming a `WIDE1-1`
inserts its own callsign and marks the *alias* used, so `W3YA-1,WIDE1*` was
repeated by W3YA-1 — reporting `WIDE1` would name a routing alias as though it
were a station. Anything after the first hop heard the repeat, not this
station, and is counted separately.

**The onward sections stay empty with a single-hop path**, because one slot can
only ever be taken by one digipeater. They are the instrument for a multi-hop
`TX_VIA`: whether the second hop is reaching a digipeater the first one could
not, or buying another transmission of the same footprint.

**The frame-type split is why the two paths are worth separating.** Beacons go
out on `BEACON_VIA` and gated messages on `TX_VIA`, so the two lines measure
two different paths as well as two different kinds of frame. On this station
the gap is large — **58% against 10%** — and **path length is not the cause**.
Running the beacon on the same two-hop path as the messages for five days left
the beacon rate at 58% while the gated rate stayed at 10%, so the hop count is
eliminated. Two explanations remain and this measurement cannot separate them:
digipeaters declining third-party (`}`) frames, or a gated frame being about
30% longer and longer frames failing more at 1200 baud. The experiment that
separates those is a long beacon on a short path.

**The second hop is useless for beacons and load bearing for messages.** The
same run showed two-hop beacons repeated 131 of 223 against one-hop 32 of 53 —
no difference worth the channel time, so `BEACON_VIA` is one hop. But the
gated messages that got through were mostly carried by `WO3T-1`, which never
hears this station directly and appears only as a second-hop relay. `TX_VIA`
stays at two hops for that reason.

**It transmits nothing.** Every beacon already sent was a measurement; this
reads them out of the log.

aprs.fi cannot answer this question and never will. A digipeated copy carries
the same source and payload as the direct one, APRS-IS discards duplicates
within about thirty seconds, and a neighboring gate that hears the direct
transmission submits it first — so the repeat is dropped before it is visible
there, whatever the digipeater did. A station's own receiver has no such
problem: a repeat of its own beacon arrives over the air like any other frame,
carrying the callsign of whatever repeated it.

Use it to choose `TX_VIA`, and expect it to overturn the obvious choice. The
run above says the mountain-top digipeater hears this station on one beacon in
eight and the near one on one in four, so naming the mountain explicitly would
have made the gateway quieter rather than louder. Counts like those are a
question about your own neighbors, and this is how to answer it rather than
guess.

### `heard_spatial.py` — where this station hears, per cell

`reach` measures the transmit side. This measures the receive side, and it is
the tool to use for a before-and-after on antenna work.

```
analysis/heard_spatial.py archive-2026-10/frames-15ft-2026-10-30.log.gz --label oct --map
analysis/heard_spatial.py archive/frames/frames-2026-11-*.log.gz --label nov --map
analysis/heard_spatial.py --compare cells-oct.tsv cells-nov.tsv
```

The obvious comparison — this station's aprs.fi heard-directly map against a
neighboring iGate's — does not work, and it fails in a direction that
flatters the result. APRS-IS keeps the first copy of a packet and drops the
rest as duplicates. Two iGates that both hear a transmission contribute one
copy between them, and which one depends on whose path to the server was
quicker as much as on what either receiver did. So a neighbor's map moves
*down* when this station improves. Any ratio against it overstates the gain,
by an amount the data does not let you recover.

The denominator that does work is already in this station's own log. Every
packet arrives one of two ways: copied directly off the air, or copied as a
digipeated repeat. A repeat proves something transmitted in that cell and this
receiver had its chance. So per 2 km cell:

**direct share = packets copied directly / packets that originated there**

That normalizes away how much any cell happened to transmit, and it is
untouched by aprs.fi, by duplicate suppression, and by what any other station
does. Difference it cell by cell between two captures and the result is a map
of where the change helped. The one lean to know about: repeats arrive via
digipeaters whose path to this station also improves with height, so the share
is slightly optimistic — those are 49 W from 640 ft and near-certain decodes
either way, so the lean is small, but it is a lean.

```
     ring  cells  direct        packet share
      0-5     13      13  100%         50.9%
     5-10     16      12   75%         58.8%
    10-15      8       3   38%          6.2%
```

That is the 15 ft baseline, about eight days to 2026-10-30. Direct capture
holds up inside five miles, is still three cells in four out to ten, and falls
to 38% between ten and fifteen. That fall is where more height should act, and
it is a prediction specific enough to be wrong.

**Use the console log on both sides of a comparison.** It is the only format
captures made before `LOG_DIR` existed have. Measuring one month by console
log and the next by dated CSV lays the method difference on top of the effect
and nothing separates them afterwards; the CSV is a cross-check, not one half
of a comparison.

Five things this tool got confidently wrong before it was fixed, each now a
test in `test_heard_spatial.py`:

| it counted | which meant |
|---|---|
| `[0L]` lines | this station's own transmissions became its own coverage |
| object, item and third-party payloads | somebody else's coordinates became the sender's, putting a repeater 98 miles out |
| a mobile's last known position | a station copied from inside 14 miles was plotted at 126 |
| one frame in 1742 | a lucky decode of a corrupt path became a 98-mile reception |
| this station's own beacons, heard back after a digipeater repeated them | 306 of the home cell's 311 packets, reading it as 1.3% direct instead of 80.0% |

The last one is the one to remember, because it is the only one that is still
a *reception* and still real. It is excluded by default because how many of
your own beacons come back is itself a function of antenna height — leaving
them in puts the effect being measured into the denominator that is supposed
to control for it. `--include-own` keeps them for anyone who wants that.

### Reading the dated packet log directly

`LOG_DIR` holds one CSV per UTC day at `/opt/aprs-igate/logs/YYYY-MM-DD.log`,
pruned only at `ARCHIVE_KEEP_DAYS` (400), so it goes back to the day the dated
log was switched on. Unlike the console log it carries a `utime` per packet,
which makes it the only source that can answer *when*.

The columns these use are `utime`, `source`, `heard`, `name`, `latitude` and
`longitude`. Each snippet finds them by name from the header rather than by
position. The Pi ships `mawk`, so none of them use gawk extensions such as
`strftime` — times are converted with `date` in the shell instead.

**A direct copy is `heard == source`, or an empty `heard`.** Direwolf appends
`?` to an uncertain heard-station, so both fields get the `?` stripped before
comparing; skipping that counts every uncertain direct copy as digipeated.

#### When did something change?

Bins the log and prints a continuous time axis, so a dead radio shows up as
zeros rather than as missing rows.

```
cd /opt/aprs-igate/logs && BIN=1800 && S=$(date -d '2026-11-04 00:00' +%s) && E=$(date +%s) && cat 2026-11-0[3456].log 2>/dev/null | awk -F, -v BIN=$BIN -v S=$S -v E=$E '
/^chan,/{for(i=1;i<=NF;i++){if($i=="utime")u=i;if($i=="source")s=i;if($i=="heard")h=i};next}
!u||!s{next}
{src=$s;hrd=$h;sub(/\?$/,"",src);sub(/\?$/,"",hrd);if(src=="")next
 t=int($u/BIN)*BIN;pkt[t]++
 if(src=="KD3CCO-10"){ech[t]++;next}
 if(hrd==src||hrd==""){dir[t]++;k=t"|"src;if(!(k in seen)){seen[k]=1;sta[t]++}}}
END{for(t=int(S/BIN)*BIN;t<=E;t+=BIN)print t,pkt[t]+0,dir[t]+0,sta[t]+0,ech[t]+0}' | while read t p d s e; do m=""; [ "$p" -eq 0 ] && m="   <<< NO DECODES AT ALL"; printf '%s  rx=%-5s direct=%-4s stns=%-3s echoes=%-3s%s\n' "$(date -d @$t '+%a %m-%d %H:%M')" "$p" "$d" "$s" "$e" "$m"; done
```

`BIN=1800` is half-hourly for a first pass; re-run with `BIN=300` over the
suspect hour to tighten it.

How to read it, learned the hard way on 2026-11-05:

- **`direct` is the column that finds the edge.** `rx` is dominated by
  digipeated traffic arriving via strong near neighbors, which survives a
  dropped antenna; `echoes` is the most height-sensitive but at one or two
  beacons per bin it is far too sparse to time anything.
- **Compare like-for-like clock hours.** APRS traffic has a strong daily cycle,
  so a quiet bin at 03:00 is night. Pull two or three control days.
- **Interpolate inside the edge bin.** With a normal rate and a degraded rate
  either side, the fraction of the bin at the higher rate places the event to
  about a minute.
- **Cross-check against the log file's mtime**, which is the last decoded
  packet. On 11-05 the interpolation said 17:16 and the mtime said 17:12.
- **A fallen antenna is not an outage.** Receive drops hard but not to zero,
  because the nearest digipeaters are still audible. Zero decodes means the
  radio lost power or the station stopped.

#### What changed, per station

Matched windows either side of an event. `F` is the event time, `W` the window
length in seconds on each side.

```
cd /opt/aprs-igate/logs && awk -F, -v F=$(date -d '2026-11-05 14:46' +%s) -v W=8760 '
/^chan,/{for(i=1;i<=NF;i++){if($i=="utime")u=i;if($i=="source")s=i;if($i=="heard")h=i};next}
!u||!s{next}
{src=$s;hrd=$h;sub(/\?$/,"",src);sub(/\?$/,"",hrd)
 if(src==""||src=="KD3CCO-10")next
 d=(hrd==src||hrd=="")?1:0
 if($u>=F-W&&$u<F){if(d)bd[src]++;bt[src]++;all[src]=1}
 else if($u>=F&&$u<F+W){if(d)ad[src]++;at[src]++;all[src]=1}}
END{printf "%7s %7s %7s %7s  %s\n","bef_dir","bef_tot","aft_dir","aft_tot","station"
 for(k in all)printf "%7d %7d %7d %7d  %s\n",bd[k]+0,bt[k]+0,ad[k]+0,at[k]+0,k}' 2026-11-05.log | (read -r h; echo "$h"; sort -rn)
```

These are counts, so a Poisson test decides whether a change is real:
`P(X <= after | lambda = before)`. Each station is its own baseline, so
differing beacon rates between stations do not matter.

#### Is that station fixed or mobile?

**Run this before interpreting any per-station comparison.** A mobile driving
away looks exactly like a path that failed.

```
cd /opt/aprs-igate/logs && awk -F, '
/^chan,/{for(i=1;i<=NF;i++){if($i=="source")s=i;if($i=="latitude")la=i;if($i=="longitude")lo=i;if($i=="name")nm=i};next}
!s||$la==""||$lo==""{next}
nm&&$nm!=""{next}
{src=$s;sub(/\?$/,"",src);i=++n[src];LA[src,i]=$la+0;LO[src,i]=$lo+0
 k=src SUBSEP sprintf("%.3f,%.3f",$la,$lo);c[k]++
 if(c[k]>b[src]){b[src]=c[k];cen[src]=sprintf("%.5f %.5f",$la,$lo)}}
END{for(x in n){if(n[x]<5)continue;split(cen[x],p," ");near=0;mx=0
 for(i=1;i<=n[x];i++){dy=(LA[x,i]-p[1])*69.05;dx=(LO[x,i]-p[2])*52.4;d=sqrt(dx*dx+dy*dy)
  if(d<=0.25)near++; if(d>mx)mx=d}
 printf "%-12s n=%-5d within 0.25mi %5.1f%%  max %6.2f mi  %s\n",x,n[x],100*near/n[x],mx,(near/n[x]>=0.9?"FIXED":"mobile")}}' 2026-11-05.log | sort -k2 -t= -rn
```

The `0.25` threshold and the `69.05` / `52.4` miles-per-degree constants are
for this latitude; change them elsewhere. Three things this gets right that
simpler tests do not:

- **`nm&&$nm!=""` skips objects and items**, which travel under the
  originating station's callsign carrying the OBJECT's coordinates. W3TM-10
  originates `K3CR-U`, `K3CR-V` and `NARC mtg`; counting them made a fixed home
  iGate score 70.7% with 1.71 mi of apparent movement. This is the same
  confound the `heard_spatial.py` table above lists for coverage mapping.
- **It measures distance from the modal position, not cluster membership.** A
  fixed GPS station sitting on a rounding boundary splits across cells and
  scores like a mobile.
- **It is not position span.** One bad GPS fix destroys a max-minus-min
  measure.

**Scores fall in three groups and the middle one is a trap.** Exactly `100.0%`
means the position is hard-coded in the config with no GPS — unambiguously
fixed. An intermediate score means the station has a GPS and says nothing by
itself. A low score is real movement.

#### Who repeats this station, and what is a given station to it

Which digipeaters put this station's beacons back on the air:

```
cd /opt/aprs-igate/logs && awk -F, '
/^chan,/{for(i=1;i<=NF;i++){if($i=="source")s=i;if($i=="heard")h=i};next}
!s{next}
{src=$s;hrd=$h;sub(/\?$/,"",src);sub(/\?$/,"",hrd)
 if(src=="KD3CCO-10"&&hrd!=""&&hrd!=src)n[hrd]++}
END{for(k in n)printf "%6d  %s\n",n[k],k}' 2026-1*.log | sort -rn
```

And what one station actually is — mostly a digipeater, mostly a beacon, or
both. Change `CALL` to taste:

```
cd /opt/aprs-igate/logs && CALL=W3YA-1 && awk -F, -v C=$CALL '
/^chan,/{for(i=1;i<=NF;i++){if($i=="source")s=i;if($i=="heard")h=i};next}
!s{next}
{src=$s;hrd=$h;sub(/\?$/,"",src);sub(/\?$/,"",hrd)
 if(hrd!=C)next
 if(src==C)own++; else if(src=="KD3CCO-10")ours++; else other++}
END{printf "  its own beacons, heard direct : %d\n  OUR beacons it repeated       : %d\n  other stations it relayed     : %d\n",own,ours,other}' 2026-1*.log
```

A station's own-beacon count is what sizes it as a measurement reference: the
rate sets how large a change a comparison against it can resolve.

#### What was the weather doing?

**Not from this log.** Dire Wolf parses the weather fields out of a packet when
it writes the CSV, so the raw APRS `ddd/sssgGGGtTTT` string is in no column of
the dated log. The decoded values reach the annotated text output, which is
where the web monitor gets them, but that log's reach depends on traffic, 3.2
days as measured on 2026-11-18, and it is not per-UTC-day.

Use the regional ASOS archive. It runs from any machine, needs nothing
from the Pi, reaches back years, and comes from an instrument built for the
job:

```
curl -s "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=UNV\
&data=sknt&data=gust&data=drct&data=tmpf&year1=2026&month1=11&day1=5\
&year2=2026&month2=11&day2=6&tz=America%2FNew_York&format=onlycomma\
&latlon=no&missing=M&trace=T&direct=no&report_type=3"
```

Returns `station,valid,sknt,gust,drct,tmpf` -- one row per hourly observation,
local time, wind in knots. `M` is a missing value, and a missing `gust` means
no gust was reported rather than no wind. Change `station` and the dates.

**This is regional weather, tens of miles out, not site wind.** It will not
give the gust that bent a stake. What it does give is the difference between a
windy afternoon and a calm one, which is enough to decide whether wind belongs
in an explanation at all -- and a calm reading is the more informative result,
because it moves the cause from weather to the static load of whatever was
already wrong.

Worked example, 2026-11-05, the afternoon the mast came down at 14:46 EST:
10-12 kt sustained, gusts to 21 kt (about 24 mph), from 220 degrees. Breezy
and unremarkable. That is enough to topple an unguyed mast and nowhere near
enough to bring down a correctly guyed one, which is what makes it evidence
rather than background.

#### Keep positions out of the repository

Beacon coordinates in this project are rounded to a 6-character grid square on
purpose. A precise range and bearing from this station to a known one undoes
that rounding, so every command above reports counts and scatter rather than
position, and results written down should do the same.
