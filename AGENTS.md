# AGENTS.md — bidirectional APRS iGate with a strict whitelist

A two-way APRS iGate that transmits **only** messages addressed to a callsign on
a whitelist. It runs on a Raspberry Pi 3B+ (`igate@aprs-igate.local`) driving an
FT-2900R through a Digirig Lite, and on a laptop in Docker.

## Start here

| Read | For |
|---|---|
| `README.md` | Short, for someone else: what it is, and how to clone and build a pi-gate or run it under Docker |
| `docs/README.md` | Index of everything else |
| `docs/design/design-and-prototype.md` | Design doc: numbered FR/NFR with honest status, faults found, §15 open items |
| `docs/build/pi-gate-setup.md` | Building and deploying the Pi image, troubleshooting |
| `igate.conf` | Every setting, documented inline with the evidence behind it |
| `docs/station/OPERATIONS.md` | Station log: what was done to the hardware and when, and which date windows are contaminated |
| `analysis/README.md` | Index of the analysis scripts |

## Layout (reorganized 2026-12-23)

- **Top level is only what builds and runs a gateway**: `deploy_igate.sh`,
  `build_pi_image.sh`, the `.conf` and `.example` files, `igate_web.py`,
  `igate_counts.py`, `igate-archive.sh`, `selftest_inject.py`, `Dockerfile`,
  `entrypoint.sh`, and `radios/`, `systemd-units/`, `udev/`, `web/`.
  **Do not move these.** A pi-gate's `/opt/aprs-igate` mirrors this layout and
  its systemd units name these paths, so a move breaks the next update.
- **`tests/`** holds the gateway's own tests; each sets `HERE` to the
  repository root. **`analysis/`** holds every study script, its two tests,
  `environment-analysis.yml`, `aprsfi.secrets` and the FTX-1 bench configs.
  Run analysis scripts from the root: `python3 analysis/NAME.py ...`.
  `heard_spatial.py` reads `igate.conf` from the root.
- **`analysis/` and `docs/` never reach a pi-gate.** `build_pi_image.sh` and
  the update `rsync` in `docs/build/pi-gate-setup.md` exclude them, along with
  `archive-*` and `analysis-out`, which earlier images carried by accident.
  `.dockerignore` excludes them too. The patterns have no trailing slash on
  purpose: those names are symlinks now, and `archive-*/` does not match a
  link, in `.gitignore` or in rsync.
- **The old 2,600-line README was split by section** into `docs/build/`
  (hardware, quickstarts, radio setup, pi-gate design, deployment modes),
  `docs/use/` (commands, configuration, monitoring, testing, safety) and
  `docs/design/how-a-message-travels.md`, text unchanged and heading levels
  kept, so the old anchors still work in their new files. Notes below that say
  "README, <section>" mean the file holding that section now.
- **The data lives in the private `hamradio-source` repository**, in
  `lab-notebook/aprs-igate/`, since 2026-12-23. `archive-2026-10`,
  `archive-2026-11-28`, `archive-2026-12-20` and `analysis-out` here are
  gitignored symlinks to it, so every path in this file still works. **A new
  capture goes there**: make the folder in `lab-notebook/aprs-igate/` and
  symlink it here, or it is a local-only copy again. Three tests use
  `archive-2026-10/` when it is present and skip those checks when not; on a
  fresh clone without hamradio-source they skip. `run/` and `pi-build/` stay
  here and stay local.

The design doc separates **Specification** (what it must do) from **Findings**
(what was observed). Keep that separation when editing it.

## Things that cost a lot to rediscover

- **Read back `run/direwolf.conf` after changing any path setting.** Direwolf
  splits config lines on whitespace, so `IGTXVIA 0 WIDE1-1 WIDE2-2` silently
  means `WIDE1-1` and throws the rest away. Nothing downstream complains.
- **`TX_VIA` and `BEACON_VIA` are separate.** `TX_VIA` is the path on gated
  messages (`IGTXVIA`); `BEACON_VIA` is the beacon's (`PBEACON via=`). Blank
  `BEACON_VIA` inherits `TX_VIA`. They differ because the beacon goes out ~1,400
  times a month and a gated message a handful of times.
- **This station cannot hear a digipeater that answers within about 2
  seconds of a frame it is still following with another frame.** It is half
  duplex. When `BEACON_EVERY` and `STATUS_EVERY` share a factor the two go out
  in the same second, and the echo of the first lands while the radio is keyed
  for the second. That produced a published claim that W3YA-1 suppresses
  duplicates, retracted 2026-11-22. **Never measure a repeat rate from beacons
  that go out in pairs**, and check for two `[0L` lines in one second before
  trusting any such figure.
- **CARTO's positron basemap now demands an API key, and it broke a page
  that was already published.** Every tile renders as an "API KEY REQUIRED"
  watermark and the map loses all geography; markers and rings still draw, so
  nothing errors and nothing looks wrong in the code. It took out the
  interactive map shipped with the 2026-11-21 article, which was correct the
  day it went up. Both map tools now use `tiles="OpenStreetMap"`, which needs
  no key. **Render any folium page and look at it before trusting it**, and
  re-check the published ones from time to time: this class of breakage
  arrives long after the commit.
- **Never send test traffic as `MYCALL`** — Direwolf drops frames it originated.
  `selftest` sends as `SELFTEST_FROM`, **KD3CCO-15 since 2026-12-19 03:47 UTC**
  (KD3CCO-1 before; the blank default is now `IGLOGIN_CALL-15`), and refuses
  if that equals `MYCALL` or `IGLOGIN_CALL`. KD3CCO-1 is now the digi-pi-ter's
  callsign (`aprs-pi-digipeter`), so an analysis that finds self-tests by
  source must look for both calls across that time.
- **`IS GATED` in the monitor is not proof of transmission.** `[0L]` means the
  frame reached the modem, not that the radio keyed. Only an acknowledgement
  proves delivery, which is what `selftest` measures.
- **Powering the radio off is invisible to every layer of monitoring**
  (2026-11-01). On the Digirig profile the C-Media codec is in the dongle and
  powered from the Pi's USB, so the sound card and the CM108 PTT node stay
  present with the radio dead. `radio_devices_missing` finds nothing missing,
  the watchdog takes no action, Direwolf keeps running, and every frame handed
  to the modem is still logged `[0L]`. The station looks healthy in the log
  and on the web monitor while transmitting into an unpowered radio -- the
  same signature as the backwards PTT cable in `radios/digirig.conf`, reached
  from the other direction. **Only an acknowledgement proves the air path**,
  which is what `selftest` is for, and at four hours it can be that long
  before anything notices. Write deliberate radio-off windows into
  `docs/station/OPERATIONS.md`; nothing else will record them.
- **A mast that has dropped a section leaves no trace in any data**
  (2026-11-01). It degrades marginal paths and nothing else, which is
  indistinguishable from weather. Guy tension is a scheduled visual check, not
  a troubleshooting step, and the height belongs in `docs/station/OPERATIONS.md` whenever
  it is confirmed -- a reach figure is only as good as the last time somebody
  counted the segments.
- **Taped telescoping joints are the root cause of both mast failures**
  (established by inspection 2026-11-06). The chain is: a taped joint slips,
  the mast shortens, the three guys go slack, the mast becomes an unguyed
  cantilever, and the base takes a bending moment it was never meant to see.
  11-01 was caught at step 2; 11-05 ran to the end and bent the stake.
  **Guy tension drives the slip rather than merely suffering from it**: a guy
  pulls down along the mast axis, which is the direction a section telescopes,
  so re-tensioning reloads the joint that just moved. This repeats until stop
  collars are fitted, and a height written down after a repair is only good
  until the next joint slips.
- **The weather at the time of a past event is recoverable from the station's
  own packet log** (2026-11-06). Several of the WX stations in the gated
  traffic -- N3DXC, N3TUQ-2 among them -- put wind, gust and temperature in
  the comment field of every beacon, and those beacons are in the dated log
  like any other packet. They are tens of miles out, so this is a **regional
  proxy and not site wind**, but it separates "windy afternoon" from "dead
  calm", which is enough to test whether wind was the thing that bent the
  11-05 base stake. Command in README.md.
- **`reach` counts beacons**, so it measures `BEACON_VIA`, not `TX_VIA`.
- **"The web monitor is down" is usually the client, not the Pi** (2026-10-14).
  The service was `active (running)`, listening on 8080, one `tail -F`, `/`
  returning 200 with 10 KB of HTML, `/api/status` valid JSON and `/events`
  streaming live packets — and the page still would not load, on an Android
  phone, until the browser was granted Android's **local network devices**
  permission. Recent Android gates that separately from internet access, so the
  browser reaches the whole web while every LAN address fails. Check the client
  before the gateway: `curl -sS -o /dev/null -w '%{http_code}\n'
  http://127.0.0.1:8080/` on the Pi settles the server side in one command, and
  it must then be retested **from the device that is actually failing** — a
  laptop answering 200 by name proves nothing about a phone. Nothing is logged
  per request, so a journal holding only the startup lines is not evidence that
  requests are arriving. Full list of client-side causes in README.md, "When the
  page will not load at all".
- **A digipeater missing from a path on aprs.fi proves nothing.** APRS-IS
  deduplicates on source, destination and payload over ~30 s and ignores the
  path, and a digipeated copy arrives 1.5-3 s late, so it loses to any iGate that
  heard the original directly — and W3SWL-2 at 4 mi and W3TM-10 at 3.5 mi always
  do. The error is one-sided: a digi *appearing* in a path is real evidence, a
  digi *absent* is no evidence. For "did anything repeat this station," the only
  authority is the gateway's own receiver — `reach`, or `grep
  'KD3CCO-10>APDW17' run/direwolf.log | grep -i W3YA-1`. §14.9 of the design doc
  has the worked example: one transmission recorded two ways, supporting opposite
  conclusions.
- **This station is not the only igate that transmits to KD3CCO-7.** N3TJJ-7
  and N3TJJ-13 both gate messages down to it, verified 2026-11-28: one `ack62`
  went out from KD3CCO-10, N3TJJ-7 and N3TJJ-13 within eighteen seconds, each
  through KE4MHE-10. **A message failing to reach the handheld is therefore not
  evidence about this gateway at all** until the other two are accounted for,
  and a downlink that works proves nothing about this station either. Check
  `grep -a '::KD3CCO-7' run/direwolf.log | grep -av 'KD3CCO-10>'` before
  attributing either outcome here.
- **The handheld's transmit path was deliberately pinned to `W3YA-1` as part of
  the W3YA-1 investigation, and a test left running reads exactly like a
  coverage finding.** For that run the FT5D sent `KD3CCO-7>APY05D,W3YA-1` with
  no WIDE at all, so every copy of it in the log arrived through W3YA-1 because
  nothing else was asked to repeat it. Returned to `WIDE1-1,WIDE2-1` on
  2026-11-28, after which one beacon arrived **four ways** in seventeen seconds:
  direct at audio level 25, W3YA-1 first hop, then WO3T-1 and KE4MHE-10 on the
  second. The lesson is about the window, not the setting: **read the handheld's
  configured path out of the frames before drawing a coverage conclusion from
  them.** The 2026-11-08 archive has it generic, so the 11-07/11-08
  measurements are unaffected, and `WIDE1-1,WIDE2-1` is the normal state to
  expect.
- **W3YA-1 arrives at the lowest audio level of the eight digipeaters this
  receiver hears, and that is its deviation, not its signal.** Level 20
  against 26 to 48 for the other seven (2026-11-09 to 12-08, one receive-gain
  window), K3DNA on identical hardware at 48. Its manager's settings
  (2026-12-18) show `XMITLVL 36` against a default of 100. **The 2026-11-28
  reading of this as "the weakest, most marginal link" was wrong**: on FM the
  level tracks deviation and receive gain, not signal strength, and the
  length wall is on W3YA-1's receive side, which its transmit drive does not
  touch. See "W3YA-1's own settings, its slow clock and its low deviation".
- **`systemctl start` on an active oneshot does nothing** — use `restart`.
  `systemctl is-active` reports the unit, not the gateway; `./deploy_igate.sh
  status` reports what is actually running.
- **`igate.local.conf` and `igate.secrets` exist only on the Pi** and are
  excluded from the deployment rsync. Do not expect them in the repository.
- **Never decode the packet log strictly.** It carries other stations' APRS
  comment text verbatim and plenty of it is Latin-1, not UTF-8 — a degree sign
  in a bearing is `0xB0`. `UnicodeDecodeError` is a `ValueError`, so a broad
  `except ValueError` will swallow it and look like a clean shutdown.
- **In the monitor's logs, `rc=None` means the pipeline is still running**, not
  that it ended. A reader that stops must kill its pipeline or it orphans one.
- **Count console-log lines with `igate_counts.py`, never with a fresh grep.**
  It owns the bracket shapes (both, stamped and bare), the UTC bucketing of
  direwolf's local `-T` stamps, the keepalive exclusion, and the used-hop test
  that stops a third-party payload making the gateway its own digipeater. A
  second copy of that logic is how `reach` and the monitor disagreed twice.
- **Card-durability settings live outside the repo's own config.**
  `rootflags=data=journal` is on the kernel command line, because `data=` cannot
  be changed by the remount `fstab` drives. The swap writeback file is disabled
  by `[Main]` / `Mechanism=zram` in `/etc/rpi/swap.conf.d/` — stock Pi OS
  defaults to `zram+file` and keeps a `/var/swap` file that `swapon --show` does
  not reveal; check `/sys/block/zram0/backing_dev` instead. Both are written by
  `build_pi_image.sh`, so a rebuilt card inherits them and a hand-built one
  does not.
- **Transmit deviation is measured with Carson's rule, not a meter.**
  `dF = BW/2 - Fmax`, with `Fmax` 2200 Hz for APRS: 10 kHz occupied on a band
  scope is 2.8 kHz deviation, which is where this station measured on
  2026-10-03, good to about 50 Hz against 4 kHz gridlines. Target is 2.5-3.0 kHz.
  `direwolf -x m` generates the tone, the gateway service has to be stopped
  first, and it goes into a dummy load, never onto 144.390. The full procedure,
  the Bessel-null alternative and the pre-emphasis caveat are in
  `./deploy_igate.sh audio` and §14.8 of the design doc. A handheld transmitting
  in the same room reads a meaningless bandwidth — that is front-end
  compression, not its deviation.
- **A test that builds its own fixture proves nothing about the machine.** The
  UPS shutdown was "verified" against a simulated `/sys/class/gpio` tree that
  the test created, so it could only confirm the arithmetic it already used. On
  the real Pi the service crash-looped 11,735 times without arming, for two
  days, while three documents called it verified.
- **BCM numbers are not sysfs numbers, and the two kernel interfaces number
  lines differently.** Both of these are true at once on
  6.18.34+rpt-rpi-v7 (checked 2026-10-12), and mixing them up wastes an
  evening:

  * `/sys/class/gpio` — **global** numbering, base allocated dynamically by
    gpiolib. It is **512** here, so BCM17/18/27 are **529/530/539**. This is
    what a script exporting a pin must use, and `ups-shutdown.sh` computes it
    at runtime rather than hard-coding it: `ups: sysfs GPIO base is 512; BCM
    17/27 are 529/539`.
  * `/sys/kernel/debug/gpio` — prints lines **chip-relative** in the current
    format (`gpiochip0: 54 GPIOs` then `gpio-0`…`gpio-53`), so BCM18 appears
    there as plain **`gpio-18`**. That is the right number for reading state
    back:

        sudo grep -E "gpio-18 " /sys/kernel/debug/gpio
        #  gpio-18  (GPIO18   |power_ctrl   ) out lo

  Never hard-code either; read the base from the kernel for sysfs, and use
  chip-relative offsets for debugfs. A verification command greping the wrong
  namespace reports a working overlay as a broken one.
- **`bash -n deploy_igate.sh`** after any edit. It is 2,800 lines of bash and
  there is no test suite.

## Commands

```
./deploy_igate.sh config      # resolved settings, with which layer set each
./deploy_igate.sh restart     # render direwolf.conf and restart
./deploy_igate.sh selftest    # end-to-end: inject, gate, transmit, acknowledge
./deploy_igate.sh reach       # which digipeaters repeat this station, from logs
./deploy_igate.sh monitor     # live packet flow

./igate-archive.sh            # daily archive + summary row; safe to run by hand
analysis/heard_spatial.py CAPTURE    # receive coverage per 2 km cell; safe, reads only
./igate_counts.py --day D LOG # exact per-UTC-day traffic counts; safe, reads only
analysis/digi_relay_audit.py LOGDIR  # who relayed what, at what length; safe, reads only
analysis/beacon_repeat_rate.py LOGDIR# how often each digi repeats us; safe, reads only
analysis/message_site_map.py OUTDIR  # 2026-11-21 site map, PNG + folium; needs the
                              # repeater_monitoring env and plain python
analysis/heard_both_ways.py analyze LOGS -o DIR   # who we hear and who hears us, four
analysis/heard_both_ways.py mobiles DIR           # mobile vs fixed density per cell
analysis/heard_both_ways.py draw DIR              # ways. analyze is stdlib and runs
                              # under -I; draw needs the repeater_monitoring
                              # env and plain python. Output is gitignored.
tests/test_archive.sh             # 63 checks, incl. replay against archive-2026-10/
tests/test_web_logging.py         # 66 checks: the monitor panel's bounds and window
tests/test_igate_counts.py        # 37 checks: line classification and day bucketing
analysis/test_heard_spatial.py       # 51 checks, incl. replay against archive-2026-10/
analysis/test_beacon_repeat_rate.py  # 32 checks: pairing, dedup, UTC bucketing, CIs
```

**`igate-archive.sh` is a separate script, not a subcommand**, run by
`igate-archive.timer` at 00:20 UTC. It copies each rotated generation of the
packet log onto the card by content hash, appends one row to
`archive/daily-summary.tsv`, and prunes both to `ARCHIVE_KEEP_DAYS`. It
transmits nothing and restarts nothing, so unlike `selftest` and `reach` it is
safe for an assistant to run.

  **Three groups of columns, and mixing them up is the trap this file used to
  set.** `rx_*` are exact for the named UTC day, from the dated CSV on the
  card. `day_*` are exact for the named UTC day, from the console log's `-T`
  timestamps, computed by `igate_counts.py`. `win_*` are a ROLLING WINDOW over
  whatever the console log still held when the archiver ran, which is **not a
  constant span**: 8 days at 48 beacons a day, 3.2 days at 720. They are
  superseded, still written because months of history sit behind them, and
  **no longer rendered anywhere** (2026-11-18). The `chunks_saved` column is
  the health signal: above 1 on a routine day means rotation is outpacing the
  timer.

  **An empty field means not measured. It is not a zero.** Rows written before
  a column existed are short, and the archiver pads with empty fields rather
  than zeros so nothing can average a day that was never counted as a quiet
  one. Read the file by column NAME; the header widened from 11 columns to 25
  on 2026-11-17 and will widen again.

**`heard_spatial.py` answers "how much better does the antenna hear", and the
answer does NOT come from comparing against another station.** APRS-IS keeps
the first copy of a packet and drops the rest, so a neighboring iGate's
heard-directly map moves DOWN when this station improves; a ratio against it
overstates the gain and nothing in the data recovers by how much. The
denominator that works is this station's own log: packets copied directly
divided by packets that originated in the same 2 km cell, where the
denominator comes from digipeated repeats of traffic this receiver had the
chance to copy.

  **Use the console log on both sides of a before/after.** It is the only
  format old captures have. Measuring one month by console log and the other
  by `LOG_DIR` CSV puts the method difference on top of the effect. The CSV is
  a cross-check, not one half of a comparison.

  Four ways this tool gave a confident wrong answer before it was fixed, all
  now covered by tests: `[0L]` lines are this station TRANSMITTING; object,
  item and third-party payloads carry somebody else's coordinates; a mobile's
  last known position is not where it was copied from; and one lucky frame in
  1742 is not a 98-mile path. The fifth is subtler and worth keeping in mind
  anywhere else it might apply — **this station's own beacons come back off
  the air after a digipeater repeats them**, 306 of 311 packets in the home
  cell, reading it as 1.3% direct instead of 80.0%. They are excluded by
  default, because how many come back is itself a function of antenna height.

**15 ft baseline, from `archive-2026-10/frames-15ft-2026-10-30.log.gz`** (~8
days to 2026-10-30): 21,406 placed packets, 4,430 copied directly, 1,236 cells
with traffic, 46 with a direct copy, 14 stations with a real direct path.
Direct capture by ring: 100% of active cells inside 5 miles, 75% at 5-10, then
**38% at 10-15**. That fall is where the mast should act, and it is the
prediction to test against a Nov 22-30 capture.

**`heard_both_ways.py` answers "who do I hear, and who hears me", and only
half of that is a measurement.** Stations this station copied (directly, and
at all) are rich: 43 and 795 over 16 days, because anything that transmits in
range leaves a frame. Stations that copied THIS station are 9 and 16, because
**a station only reveals that it heard us if it acts on the frame.** A
digipeater repeats it and we copy the repeat, which names it in the path. An
iGate forwards it to APRS-IS and the q-construct names it when the frame comes
back down the server stream. An ordinary station that copies the beacon and
does nothing is invisible here and always will be. **Those two are lower
bounds, not coverage.**

The bound is loose in a specific way. APRS-IS keeps only the FIRST copy, this
station gates its own repeats within a second, and the server then discards
every other iGate's copy -- so the gating counts measure who won a race, not
who hears better. Only 90 of our frames in 16 days came back gated by somebody
else, 71 of them by W3TM-10 alone.

| | stations | reach |
|---|---|---|
| 1. we copied directly | 43 | frames p90 35 mi, max 99 |
| 2. we copied at all | 795 | frames p90 144 mi, max 629 |
| 3. copied us directly | 9 | farthest station 62 mi |
| 4. copied us at all | 16 | farthest station 150 mi |

Much of that right-hand asymmetry is our own TX path, not the antenna: this
station beacons `WIDE1-1`, one fill-in hop, while the traffic it receives has
come through `WIDE2-2` from several states away.

Four things that are easy to get wrong here, two of them found the hard way:

- **Only `qAR` and `qAO` name a station that copied us off the air**, and both
  do -- `qAO` is a receive-only iGate, not a weaker kind of hearing. `qAC`,
  `qAS`, `qAU`, `qAX` and `qAZ` name a SERVER. Matching `qA[A-Z]` puts a
  Tier-2 host on the map as a station that hears this one.
- **Take positions per frame, never per station.** Applying a station's latest
  position to all of its frames put N0XGA-9 at 253 miles into the
  directly-heard set off one frame copied while it was local. Per frame the
  farthest direct copy is 99 miles and the p90 is 35. Same trap as
  `heard_spatial.py`, which already had a test for it.
- **Beacons lie, and the lies are large.** Null island, 23N/113E, 90N/180E and
  sign-flipped longitudes are all in real traffic. 110 frames from 9 stations
  are dropped by a North America box, and the count is printed rather than
  hidden.
- **The projection is azimuthal equidistant about the gateway**, not flat
  lat/lon, which is wrong by about 10% at the 500-mile frame and wrong exactly
  where it matters: the range rings stop meaning what they say. Verified
  isometric to 0.003 mi at 500 miles.

**Mobiles trace the road network, and that is the clearest spatial result
this station has produced.** `heard_both_ways.py mobiles` colours 2-mile cells
by how many DISTINCT mobile stations transmitted from each. Against an
OpenStreetMap base the lit cells land on I-80, I-99 through Altoona, the
Turnpike through Bedford and Somerset, I-81 at Harrisburg and Chambersburg,
and US-322 east. 410 mobiles, 370 fixed, 15 balloons/aircraft/boats; 26,046
mobile frames in 2,145 occupied cells. The busiest cells are not local: 15
distinct mobiles in one cell 80 miles out on I-81, 14 at 63 miles on the
Turnpike, against 13 in the State College cells.

- **"Mobile" needs two tests, because each one alone fails in a known
  direction.** The SYMBOL is what the operator says the station is, and it is
  the only evidence for a station heard once -- but 19 stations moved more
  than a mile while claiming a fixed symbol. The SPAN is what the station
  actually did, and it is undersampled: a mobile copied twice in one parking
  lot looks fixed. Either test qualifies. Symbol alone would have found 391,
  movement alone 285, and the union is 410.
- **Balloons, aircraft and boats get their own layer.** They move, but they do
  not trace roads: one balloon drifting 80 miles paints a line through country
  no car can reach. Folding them in corrupts the pattern and dropping them
  silently hides 15 stations.
- **Cells are squared per latitude band.** A constant degree step in longitude
  makes cells that are square at one latitude and wrong everywhere else; the
  longitude step is recomputed for each band.

**The output is gitignored and should stay that way.** The PNG aggregates into
4- and 25-mile cells and is safe to publish. `rx_frames.tsv` and the folium
page carry one row per position report, which is where real stations' cars
were -- the same reason `archive-*/` is ignored.

`selftest` and `reach` transmit or read for real, on my hardware — give me the
command rather than running it.

## Where it stands (2026-11-01)

All functional requirements met.

**The baseline window ran unbroken from 2026-10-04 16:25 EDT to 2026-10-12,
eight days and three hours**, on the configuration of the time: slim jim on the
**fifteen-foot** mast, 50 ft of RG-8X, station in the spare room, no UPS. The
mast is twenty-seven feet as of 2026-10-30 (below), so every figure here
is a fifteen-foot measurement and is not comparable to anything taken after
that date. `run/` is tmpfs, so any reboot restarts it — check `uptime -s`
against that timestamp before trusting a sample. Everything below was measured in that one window and
supersedes the 09-27/09-28 pair, which was a different antenna and position and
was never comparable.

**The mast is twenty-seven feet as of 2026-10-30**, up from fifteen. A
33 ft Spiderbeam telescoping mast with the thinnest top segments left out --
so the figure is the erected height, not the catalog one. It was "about 28" by
segment count until a tape measure settled it at 27 on 2026-11-15; every
document written before that date carries the old figure. Nothing else changed: same N9TAX monoband 2 m slim jim, same
coax, same configuration. By the two-ray model 15 -> 27 ft is worth about
**+5.1 dB**, and the radio horizon goes from 5.5 to about 7.4 miles -- but the
ridges here set the limit more often than the horizon does, so the gain should
show on marginal paths rather than on stations already solid.

  **Do not write "doubled" or "thirty feet".** Both were said in passing on
  10-30 before the segments were counted, and both are in this file's history.

  **Measured at 27 ft on 2026-11-15**, by tape on the rebuilt mast, closing
  the open item this section used to carry. Everything written before that date
  says "about 28"; the direction of every conclusion is unaffected, and the
  two-ray figure drops from +5.4 to +5.1 dB.

  **The height was not constant inside the 10-30 to 11-05 window.** Two taped
  joints slipped during it, so the 27 ft figure describes the rebuilt mast
  rather than that window. The 15-to-27-foot contrast is large enough that its
  direction survives either way.

  **November 2026 is the first clean twenty-seven-foot month**, and aprs.fi resets
  its per-station statistics on the 1st. October is therefore the fifteen-foot
  baseline, with three caveats to carry into any comparison:

  * **Oct 30-31 are already at twenty-seven feet** -- two of thirty-one.
  * **Oct 13-18 ran the `BEACON_VIA` two-hop experiment**, about 15% of the
    month's ~1,490 beacons. Two-hop beacons are digipeated further, so more
    stations heard and gated them, which inflates October's "stations which
    heard KD3CCO-10" list and its TX-side packet counts specifically. **This
    biases the aprs.fi month-to-month comparison AGAINST November**: the list
    can shrink while transmit genuinely improved. The window cannot be sliced
    out of the aprs.fi page, and the frame log does not reach back that far
    (see "The log's reach is set by traffic"), so it cannot be corrected for
    either -- **use the measured baseline below instead of the monthly page**
    for anything about reach.
  * **November has holes, but they have known edges, so slice it rather than
    discarding it.** Two mast failures from one cause: a taped joint slipped on
    11-01 and was caught in fifteen minutes, and another slipped on 11-05 and
    took the mast down. Off the air 11-05 22:12 UTC to 11-06 18:00 UTC, back
    up on an angle-iron base stake. Every edge is timestamped to the minute in
    `docs/station/OPERATIONS.md`, recovered from the dated packet log -- which is the point.
    What the edges do **not** fix is the height inside the 10-30 to 11-05
    window: two joints are known to have let go in it, so the mast was
    somewhere at or below its nominal twenty-seven feet and drifting. **A contaminated window with a known start and end is
    excisable; a contaminated month is not.** Use `docs/station/OPERATIONS.md`'s
    data-quality table as the exclusion list and compare matched windows
    between the holes. What cannot be sliced is the aprs.fi monthly page,
    which is one more reason to prefer the station's own log to it.

  **Change nothing in the configuration during November.** A change made
  mid-month confounds the comparison. If something is worth changing, change it
  before 11-01 or wait for 12-01. (Written when November was expected to be one
  clean month. It is not, but the rule still holds for a different reason: the
  windows between the mast failures are only comparable to each other if
  nothing else moved.)
  `igate-selftest.timer` was confirmed active on 2026-10-30, so `BEACON_TO`
  stays `RF` -- the condition under which this file calls for `BOTH` does not
  hold.

### Measure height per station, not in aggregate (2026-11-05)

The mast falling on 11-05 ran the experiment the whole 15-to-27-foot exercise
has been trying to run: the same antenna, same radio, same feedline, at 27 feet
and then at ground level, with the change timed to the minute. Direct packets
over matched 2 h 26 m windows either side of it, by station:

| Station | Class | Before | After | p | |
|---|---|---|---|---|---|
| WO3T-1 | fixed, max scatter 0.00 mi | 35 | 0 | 6e-16 | **lost** |
| KE4MHE-10 | fixed, max scatter 0.02 mi | 17 | 0 | 4e-8 | **lost** |
| W3YA-1 | fixed, max scatter 0.00 mi | 11 | 7 | 0.14 | **no detectable change** |
| W3TM-1 | parked all day, max 0.01 mi | 15 | 15 | 0.57 | no change |
| W3TM-10 | fixed; objects faked movement | 5 | 0 | 0.007 | lost |
| W3TM-9 | MOBILE, max 3.98 mi | 11 | 0 | -- | discarded |
| KF0JZM-7 | MOBILE, max 2.22 mi | 2 | 0 | -- | discarded |

Non-moving stations: **78 -> 22 direct packets, -72%.**

**Paths split in two; they do not taper.** Some stations lost everything and
others lost nothing measurable.

  **What this ranks is LINK MARGIN, not terrain.** The first reading of it was
  "terrain -- some paths need height to clear a ridge". That does not survive
  the station list: **W3TM-1 and W3TM-10 are 194 ft apart at Roger's QTH**, and
  W3TM-1 was unchanged (15 -> 15) while W3TM-10 went 5 -> 0. Identical path,
  opposite outcome, because the transmitters differ -- a 50 W Kenwood mobile
  against a CSN iGateMini that beacons mostly over TCPIP and rarely on RF.
  Terrain is one cause of thin margin; the far station's power and antenna are
  others, and this measurement cannot separate them. Do not read the table as a
  terrain map.

**So compare per station, with a control, and the aggregate stops mattering.**

- **Instruments: WO3T-1 and KE4MHE-10.** Both fixed, both went to zero. A mast
  change shows up here or nowhere.
- **Null channel: W3YA-1.** Fixed, and unmoved by the antenna going from 28
  feet to the ground. **If W3YA-1's direct count changes between two windows,
  height is not the explanation** -- look at the radio, feedline, audio levels
  or receiver.
- **Not W3TM-1**, despite its flat 15 -> 15. It is one of Roger's mobiles, and
  it was parked for this event only. A control has to still be there next
  month.

This needs no clean month -- two matched windows at confirmed heights are
enough, which is what makes the November holes survivable.

  **Check mobility first, every time. Classifying by SSID or by eye does not
  work, and two obvious tests do not either.** Three methods were tried on
  2026-11-05 and the first two gave wrong answers:

  | Test | Why it fails |
  |---|---|
  | Position **span** (max minus min) | One bad GPS fix destroys it. Called W3TM-10 a mobile that moved 1.4 mi, on 9 packets |
  | Largest **cluster share** of rounded positions | Bin edges. A fixed GPS station straddling a 3-decimal boundary scores ~32%, indistinguishable from a mobile |
  | **Distance from the modal position** | Works -- but only after objects are excluded |

  The working test: round positions to 3 decimals, take the most common cell
  as the center, and measure each packet's distance from it. Fixed if
  essentially everything is within 0.25 mi. GPS jitter is hundredths of a
  mile; driving is miles.

  **And exclude packets carrying a NAME, because objects and items are not the
  station's own position.** W3TM-10 originates `K3CR-U`, `K3CR-V` and
  `NARC mtg`, which travel under its callsign with the OBJECT's coordinates.
  That made a fixed home iGate score 70.7% with 1.71 mi of apparent movement;
  filtering named packets returns it to 100% and 0.00 mi. Any station that
  originates objects will look mobile without this filter.

  **Scores cluster in three groups, and the middle one is the trap.** Exactly
  100.0% means the position is hard-coded in the config with no GPS at all --
  unambiguously fixed. Intermediate scores mean the station has a GPS, and
  say nothing by themselves. Low scores are real movement.

  **All the log-analysis commands live in README.md, "Reading the dated packet
  log directly"** -- the time-binned profile that dates an event, the matched
  per-station before/after, this mobility test, and the repeater breakdown.
  One copy, so they cannot drift.

  **The control's power scales with window length**, so p = 0.14 on W3YA-1
  means "no detectable change", not "identical". At this sample size a real
  55% loss could hide. A one-day window resolves 17%, an 8-day window 6% --
  which is the right direction for matched October and November windows.

  **Open: the "448 distinct stations heard via somebody's digipeater" figure
  below may not mean what it says.** The 11-05 log contains HI8MSB, TA5FW,
  PY1IP and a dozen more at similar distances, which is not 2 m propagation.
  Third-party traffic that a local iGate transmitted onto RF, the same wrapping
  this station uses for whitelisted messages. `heard_spatial.py` is unaffected
  -- it discards anything beyond 400 km as a busted position -- but a raw count
  of distinct stations is not. Check before quoting it again.

    **The mechanism is confirmed live, 2026-11-06 13:07:43 EST.** A single
    ten-minute watch of the web monitor caught
    `KB2WAC-1>APJI43,...:}KB2WAC-13>APJIO4,TCPIP,KB2WAC-1*:;443.150/R*...`
    -- a third-party wrapper arriving on RF, carrying an inner station and a
    repeater object in central New York. Direwolf unwrapped it and correctly
    declined to gate it ("Do not relay with TCPIP in path"), so the whitelist
    and the relay logic are behaving. What it means for counting is that
    inflation of a distinct-station count is not a hypothesis. Filter on the
    third-party DTI (`}`) when counting stations; confirm what the `dti` column
    actually holds for these on the 11-05 log first, since Direwolf unwraps
    before logging.

    **Three days of summary rows point the same way, and are not a trend.**
    From `/api/status` on 2026-11-06, `rx_stations` ran 240 -> 315 -> 434 over
    11-03, 11-04 and 11-05 while `rx_packets` ran 9,420 -> 11,654 -> 6,791.
    The highest distinct-station count falls on the day with the fewest packets
    and a four-hour hole in it. A count that moves against traffic is not being
    driven by propagation. Three days decides nothing on its own; it agrees
    with the live capture above, which is a different kind of evidence.

    **Do not try to read the 11-05 outage out of daily totals.** Two intact
    days differ by 24% (9,420 against 11,654), and the outage removed about
    17% of a UTC day. The noise is larger than the signal, which is the whole
    reason for matched clock-hour windows.

### The fifteen-foot baseline: 2026-10-22 to 10-30, measured not estimated

Archived off the Pi on 2026-10-30 before the mast went up:
`archive-2026-10/` (gitignored -- it is large and every position in it is a
real station's coordinates). 378,997 lines, 30,247 frames.

**Transmit**, from `./deploy_igate.sh reach`:

| frame type | sent | repeats heard | rate |
|---|---|---|---|
| beacons (`!`) | 394 | 306 | 77% |
| gated messages (`}`) | 50 | 13 | 26% |

  Heard directly by W3TM-10 (182), W3YA-1 (113), K3DNA (15), WO3T-1 (9).
  Relayed on a second hop by WO3T-1 (9), all via the chain `K3DNA then
  WO3T-1` -- the same asymmetry the 10-18 experiment found, on a clean window.

**Receive**, computed from the archived frames: **22 distinct stations heard
directly**, 4,731 direct packets, and 448 distinct stations heard via
somebody's digipeater. Direct, by packet count: WO3T-1 2918, W3YA-1 691,
K3DNA 403, W3TM-10 300, N3DXC-2 113, KB3EWY-9 85, W3TM-9 83, N3SE-9 43,
KF0JZM-7 22, W3AKU-7 16, the rest in single figures.

  **"Direct" means no USED hop before `qAR`** -- no `*` anywhere in the path.
  Testing for a bare `SOURCE>DEST,qAR` path instead counts 6 stations, because
  it throws away everything heard direct that happened to request `WIDE1-1`.

**394 beacons over 8.2 days is 48 a day**, which was the 30-minute interval
exactly, so the window has no outage in it. **The interval has had three values,
per `git log -S BEACON_EVERY -- igate.conf`**, and the expected count depends on
which one a window falls in:

| On the air | `BEACON_EVERY` | Position beacons a day |
|---|---|---|
| through 2026-11-14 | `30:00` | 48 |
| 2026-11-14 to 2026-11-21 00:15 UTC | `2:00:00`, read as 2 minutes (see below) | 720 |
| from 2026-11-21 00:15 UTC | `120:00` | 12 |

A capture after 2026-11-21 showing ~12 a day is healthy, not an outage.
Anything that scales with packet count, aprs.fi's "heard directly" counts
included, moves with these rates. aprs.fi credits only the first copy to
reach APRS-IS, so compare a digipeater's count to W3SWL-2's (which hears this
station directly and usually wins), never to its own earlier total. Done that
way, KE4MHE-10's share was ~2.5% in November and ~1.2% in December 2026, and
its 115-to-1 drop in raw count is the rate change, not the path.

### An absolute path in igate.conf is readable by the station and invisible to its monitor

`~/aprs-igate` is a **symlink to `/opt/aprs-igate`**. `deploy_igate.sh` run
from the symlink resolves `SCRIPT_DIR` to the `/home` path, so anything it
writes down is a `/home/...` path. `igate-web.service` runs with
`WorkingDirectory=/opt/aprs-igate` and **`ProtectHome=yes`**, so `/home` does
not exist for it at all.

An absolute `/home/igate/aprs-igate/logs` in `igate.conf` is therefore written
to correctly by the station and read as *absent* by its own web monitor. Found
2026-10-30: every logging count on the panel read zero while the dated log was
filling normally, and only `live_log_bytes` was right -- because that one
derives from the script's own directory rather than from the config.

  **`LOG_DIR` and `ARCHIVE_DIR` are RELATIVE** (`logs`, `archive`) and each
  program resolves them against its own install directory, which is the same
  directory from either side of the symlink. An absolute path still works and
  is still a trap; prefer relative for anything both the station and the
  monitor must read.

  The same applies to any future setting naming a path. The test for it is not
  "can I read this at a shell" -- it is "can a unit with `ProtectHome=yes`
  read it".

### Direwolf 1.7 ignores unknown config keywords in silence

**Verified on the station 2026-10-30.** A config file containing
`NOTAREALSETTING 42` drew no complaint of any kind -- not a warning, not a
line number, nothing. Direwolf read the file, reported "Reading config file",
and carried on.

So **a directive appearing in `run/direwolf.conf` is not evidence that Direwolf
honors it.** Anything added to that file has to be confirmed by its effect, not
by the absence of an error. This nearly shipped a `LOGDIR` line that might have
been discarded every day until the day the data was wanted, which is the one
day it could not be recovered.

  **The dated packet log is passed as `-l`**, the documented command-line flag
  (`direwolf -h`: `-l logdir   Directory name for log files.`), built by
  `build_logdir_flag` and spliced into the launch in `cmd_up`. The rendered
  conf is unchanged by the feature -- byte-identical to the one that ran
  before it -- which is also what makes it safe to deploy mid-experiment.

  The same caution applies to `IGMSP`, `IGFILTER`, `IGTXVIA` and `IGTXLIMIT`:
  `docs/build/pi-gate-setup.md` says no complaint about them means the version parsed them.
  That reasoning is wrong for 1.7. They are believed because their EFFECTS
  have been observed, not because the parser stayed quiet.

### The monitor's traffic numbers, and what each one is worth (2026-11-17)

The logging panel used to show five figures that were not what their column
headings said, and omitted the two most useful numbers in the log. Rebuilt in
three layers, each with a different guarantee. **Do not flatten them back into
one table.**

**`igate_counts.py` is the single owner of what a console-log line means.**
`igate-archive.sh` shells out to it for the `day_*` and `rx_stations_*`
columns; `igate_web.py` imports `LABEL_METRIC` from it for the live counters.
Two copies of that classification is how `reach` and the monitor disagreed
twice before. If a new tool needs to count frames, import it.

**The window columns were being read as daily figures.** The old panel mapped
`win_beacons` to a column headed `beacons` in a table keyed by date.
`win_beacons` counts the whole console log, and that span is not eight days
any more: 720 beacons a day fills 8 MB far faster than 48 a day did. Measured
on 2026-11-18, the live file covered 20 hours and the whole retained set, live
plus two compressed rotations, covered **3.2 days**. Either way a window total
in a dated row is not that day's figure. **The `win_*` columns are no longer
rendered at all** (2026-11-18); the dated table carries only `day_*` and
`rx_*`.

**Gating was not counted at all.** `tx_stats` deliberately excludes `[rx>ig]`
so its frame count stays comparable with `reach`, which discarded the biggest
number in the log: in the October capture, 28,757 uplink gatings in eight days
against 29,803 frames heard, a 96.5% gating rate. `day_gated_up` is that
number per day. The keepalive `[rx>ig] #` is not a packet -- 23,663 of that
capture's 52,420 `rx>ig` lines are keepalives, so counting them overstates the
uplink by 82%.

**`[ig>tx]` is the server's firehose, not near-misses on the whitelist.** The
live feed labels every unmatched one "IS DROP -- did NOT match the whitelist",
which is literally true and gives a false impression: October holds 69,900 in
eight days, about 8,700 a day, and they are N8GD-1 position beacons and N3DXC
weather telemetry. APRS-IS sends traffic for stations this gateway has heard
recently on top of the `IGFILTER g/` subscription. The useful statement is the
ratio -- 69,900 offered, 50 transmitted -- so the panel prints `day_is_offered`
beside `day_gated_down` and calls the chip "not whitelisted" rather than
"dropped".

**`day_partial` is the column that keeps the rest honest.** `run/` is a tmpfs,
so a reboot erases the console log and that day's `day_*` counts are an
undercount while the `rx_*` counts for the same day are intact. The sparklines
draw such a day as a stub at the baseline, never as a short bar: drawn to
scale a reboot reads as a quiet day.

**A log with no stamps reports `day_undated`, never zero.** Everything before
2026-11-08 predates `-T`. Against the October capture `igate_counts.py`
reports 128,904 undated lines and no day at all, which is exactly rx 29,803 +
tx 444 + gated up 28,757 + offered 69,900. Reading zero as "quiet" is how the
`-T` regression went unnoticed for six days.

**Unique stations over a window is a union and cannot be summed.** Seven daily
counts of ~300 is not 2,100 distinct stations. `rx_stations_win` is computed
by the archiver from the seven dated CSVs and the panel reads it rather than
adding anything up. It excludes MYCALL; the older `rx_stations` includes it,
because this station's own beacons come back off the air after a digipeater
repeats them -- 319 frames in the October capture -- and that column has
history behind it. `rx_own` carries the own-call count separately.

**The live counters are "since the service started", not a day.** They come
off the annotated event feed, so they cost nothing and read no files -- which
keeps `igate_web.py`'s invariant that it never reads the raw Direwolf log,
the file that carries the APRS-IS passcode. `tail -F` replays its last ten
lines on restart and `docker logs --tail 30` thirty, so the first forty lines
after a pipeline restart are dropped if they match a recently published event.
Verified against five forced restarts of a six-frame feed: the counters stay
at six rather than reaching thirty.

**Two display bugs fixed at the same time.** `systemctl show` prints
`ActiveState=inactive` for a unit that does not exist and exits 0, so the
archive timer reported as installed-and-stopped on every Docker deployment;
`LoadState` tells them apart. And `chip("logchip", ...)` called
`querySelector("b").textContent` on a `<small>` with no `<b>`, so the one path
written for a logging panel reporting itself unavailable threw a TypeError
that propagated into the fetch's `.catch` and set the state chip to
**"unreachable" while the server was answering normally**. That path was
latent rather than active -- `_collect` catches `OSError` at every call site
-- but it is a third entry for the list under "the web monitor is down is
usually the client".

### The station is beaconing every 2 minutes, not every 2 hours (found 2026-11-17)

**Measured on the Pi, not inferred.** `day_beacons` for 2026-11-17 is **720**,
against an intended 12. The live log's own position beacons sit 120 s apart
(309 gaps of exactly 120 s, 702 beacons in 23.4 h, 30 per hour every hour).
The status beacon is 240 s apart, 351 a day against an intended 6.

**Cause: `every=` takes `MM:SS`, and `2:00:00` is not two hours.** Commit
`205f646` (2026-11-14) changed `igate.conf` from `BEACON_EVERY = 30:00` to
`BEACON_EVERY = 2:00:00`, which looks like a tidy-up and is not. Direwolf
renders it into `PBEACON ... every=2:00:00` and reads it as 2 minutes; `30:00`
meant 30 minutes and `120:00` means 120 minutes. The interval table under the
beacon-count check above gives the full history. `STATUS_EVERY = 4:00:00` has
the same fault.

**Confirmed from outside the station on 2026-11-20.** aprs.fi reported
roughly **45 packets an hour**, which is 30 position plus 15 status exactly.
A third measurement, independent of both the console log and the card CSV,
of the same fault.

**`igate.conf` was corrected on 2026-11-20** to `BEACON_EVERY = 120:00` and
`STATUS_EVERY = 240:00`, each with a comment naming the `MM:SS` trap.
`./deploy_igate.sh config` renders `every 120:00` and `every 240:00`, and all
217 tests pass against the new values.

**The gateway has not been restarted**, because that is an on-air change and
so the operator's. Until `./deploy_igate.sh restart` runs on the Pi, the
station is still beaconing at 45 an hour whatever this repository says.
Confirm after the restart with `grep -E '^[CP]BEACON' run/direwolf.conf`,
which should show `every=120:00` and `every=240:00`.

**What this invalidates.** It ran from 2026-11-14 to whenever the gateway is
restarted, so any beacon-rate or channel-share figure from that window is
wrong, including
"an 8-day November window holds roughly 98 beacons" above and the channel
share section dated 2026-11-07. The W3YA-1 repeat-rate denominators are
measured per-beacon and survive, but **do not pool pre-11-14 and post-11-14
beacons**: they are different populations at 60x the rate.

**It also shortened the log's reach.** 720 beacons and 907 beacon repeats a
day fill the 8 MB rotation far faster than 48 a day did, so "the log holds
about eight days" is false while the fault stands. Measured on 2026-11-18:
`run/direwolf.log` itself spanned 20 hours, 00:04 to 20:27, and the whole
retained set including `.1.gz` and `.2.gz` spanned **3.2 days** back to
2026-11-15T15:04. An earlier note in this file said 26 hours, which was the
live file alone and not the retained reach.

**The new `day_beacons` column is what found it**, on the first night it ran.

**Fixed on the Pi 2026-11-20 at 19:15 EST.** `systemctl restart
aprs-igate.service`, not `deploy_igate.sh restart` over ssh: direwolf runs
inside the unit's cgroup, and starting it from a login shell would put it
outside. Verified on the air -- the 120 s cadence runs to 19:14:56, then one
position beacon at 19:16:47 (`delay=1:00`) and one status at 19:18:47
(`delay=3:00`), where the fault would have put five in that span. The faulty
file is kept on the Pi as `igate.conf.bak-20261120`.

### The station goes deaf to its own echo when it sends two frames at once (corrected 2026-11-22)

**This section claimed on 2026-11-20 that W3YA-1 suppresses a repeated
identical payload. That was wrong.** The even-gap evidence measured this
station's own transmit pattern, not the digipeater. The correction came from
the 2026-11-21 message session, where the handheld sent byte-identical copies
with no second frame behind them. Keep reading before quoting any repeat rate
measured at a short beacon interval.

**The mechanism.** During the fault window `BEACON_EVERY` was 120 s and
`STATUS_EVERY` 240 s, and **197 of 204 status beacons went out in the same
second as a position beacon**. A digipeater answers 1 to 2 seconds later. The
station is half duplex, so while it keys the second frame of the pair it
cannot hear the echo of the first. Every fourth minute, by the clock, the
position beacon's echo arrived while the radio was transmitting.

That alone produces gaps between heard repeats that are all even multiples of
120 s, with no digipeater behavior involved.

**The effect is graded by how fast each digipeater answers, which is what
settles it.** Over 11-20 06:05 to 11-21 19:01, 407 position beacons, of which
198 shared their second with a status beacon:

| digipeater | median echo delay | paired slots | solo slots |
|---|---|---|---|
| KE4MHE-10 | 6 s | 63.6% | 60.3% |
| WO3T-1 | 3 s | 23.7% | 51.7% |
| **W3YA-1** | **2 s** | **0.0%** | **34.0%** |
| W3TM-10 | 2 s | 11.1% | 15.8% |

KE4MHE-10 answers after the pair has finished and is untouched. WO3T-1 loses
half. W3YA-1 answers soonest and loses everything. **No duplicate filter
inside one digipeater can produce a gradient across four independent
digipeaters keyed to their own answer latency.**

**Two independent counterexamples, from frames this station did not send.**
On 2026-11-21 the handheld transmitted `@self third{27` three times, byte
identical, at 10:23:37, 10:24:10 and 10:24:41, and **W3YA-1 repeated all
three** -- three duplicates inside 64 seconds. `@self garage 3{28` was
repeated twice, 126 s apart. And the accumulating version of the idea fails
too: the position beacon has **exactly one distinct payload across all 407
transmissions**, so if suppression built up with repetition the solo-slot rate
would decay over 13 hours. It rises, by hour: 38, 33, 27, 33, 27, 33, 7, 27,
47, 47, 47, 47, 53 percent.

**What is still true.** The 30-minute column below is uncontaminated, because
at that spacing the position and status beacons rarely share a second.

| digipeater | at 30 min spacing | at 120 s spacing (contaminated) |
|---|---|---|
| KE4MHE-10 | 69.2% [53.8-85.6] | 53.1% |
| WO3T-1 | 59.0% [36.0-83.4] | 37.8% |
| **W3YA-1** | **52.6% [42.4-63.5]** | 11.5% |
| W3TM-10 | 8.1% [0.0-16.5] | 12.6% |
| any of them | 88.9% [84.3-93.8] | 73.0% |

**The 52.6% is the figure to quote**, and it agrees with the 55% in the
stop-collars article and the 56% from the length test. **Do not quote the
120 s column for anything.** The old reading of it -- that W3YA-1 was the only
station whose interval did not overlap -- is an artifact of W3YA-1 having the
shortest echo delay.

**Consequences, and these are the ones to carry forward.**

- **Never measure a repeat rate from beacons that go out in pairs.** Check
  first: `grep -c` the `[0L` lines and look for two in the same second. If
  `BEACON_EVERY` and `STATUS_EVERY` share a factor, every shared slot is
  unmeasurable for any digipeater answering inside about 3 seconds.
- **An echo this station does not hear is not an echo the digipeater did not
  send.** The whole repeat-rate method reads the station's own receiver, which
  is the right call for path questions and is blind for the 1 to 2 seconds
  after it keys.
- **`beacon_repeat_rate.py` is sound; its 120 s input was not.** The tool
  reports what the receiver heard, which is what it should do. Pass it
  beacons that went out alone.
- **`linktest_sweep.py` is unaffected either way.** Its frames are single
  transmissions and carry a cycle number.
- The ~20% W3YA-1 control rate on `WIDE1-1,WIDE2-2` recorded below is still
  open, and duplicate suppression is no longer a candidate explanation.

### One metric with two names over two unstated spans (found 2026-11-18)

Reported as the monitor miscounting: the page said 12 gated to RF over two
days and 6 gated down. Both numbers were correct and were the same rate.

| Read | Was | Over |
|---|---|---|
| `Gated to RF` 12 | tile, `sum(day_gated_down)` | the 7-day window, which held 2 measured days at 6 each |
| `gated down` 6 | live chip, `live.gated_down` | since the monitor restarted, 23.9 h |

6 a day either way, confirmed three independent ways: the live stream counter
gave 6 in 23.9 h; `igate_counts.py` recomputed 6 on each of 11-16, 11-17 and
11-18; the legacy whole-log grep gave 28, which is exactly the per-day counts
summed over the days the log still covered.

**The defect was wording and scope, not arithmetic.** The live row called it
`gated down` and the tile called it `Gated to RF`, and the live row's span sat
in a trailing chip reading `live since 20:32`, a wall clock that gave no
duration and did not look like it governed the five counters to its left.
Fixed on 2026-11-18: live labels now match the tile labels exactly, the span
leads the row as a duration from the new `dur()` helper, and every tile
sub-line states its own window. `test_web_logging.py` asserts all of it as
text, because there is no JS engine in the suite.

**Do not reintroduce a second name for a metric that already has one.** The
live chip and the tile read the same field and must read the same words.

**Every date on that panel is a UTC day** and now says so. UTC bucketing is
deliberate: it is how direwolf names the dated logs and the only reason
`rx_packets` off the card and `day_rx_frames` off the console log can be
compared at all, which is what made them agree to 0.03%. Unlabeled it reads as
a fault, because through the local evening the UTC date is already tomorrow's:
at 20:27 local on 2026-11-18 the panel showed `2026-11-19` with a few hours of
traffic under it.

### Everything gated to RF is this station's own traffic (2026-11-18)

All 28 frames gated down in the retained log were KD3CCO-1 to KD3CCO-7: 19
four-hourly `selftest` messages and the 9-frame length-sweep burst on 11-15
between 15:04 and 15:10. Nothing addressed to `KD3CCP*`, `W3EDP*` or `W3TM*`
was gated down in 3.2 days.

**This is not a fault.** `WHITELIST_CALLS = KD3CCO*, KD3CCP*, W3EDP*, W3TM*`
and gating down is demand-driven, so the other three prefixes simply had no
message traffic. Worth knowing before quoting the figure: **"6 gated to RF a
day" is the station relaying its own heartbeat**, not traffic for anyone else,
and it will read as a working downlink to anyone who does not check.

The same capture shows 22,786 frames offered by the server against those 6,
so the `not whitelisted` counter is server firehose, not whitelist
near-misses.

### The web monitor cannot answer a path question (2026-11-07)

`/api/status` is station state plus log row counts, with no packet-level data.
`/events` holds `HISTORY = 300` events, which at this station's traffic is
about **nine minutes**. Neither can reconstruct a path. The file that carries
full digipeater paths is `run/direwolf.log`, and it is not served over HTTP on
purpose, because it contains the APRS-IS passcode (`igate_web.py:19`). A path
question means either the Pi's own logs or aprs.fi.

**aprs.fi is now usable from the workstation.** The key is in `analysis/aprsfi.secrets`,
gitignored, separate from `igate.secrets` by design: `apply_secrets` in
`deploy_igate.sh` reports any key there other than `IGLOGIN_PASSCODE` as a
layer warning, and `build_pi_image.sh` copies that file to the Pi, which has no
use for it. Usage and the limits of the API are in README.md under "The aprs.fi
API, for paths this station never heard". The short version: last position
only, so one path sample per station; `what=msg` filters on `dst` only; ten
entries per query.

**aprs.fi's `path` is one duplicate, not a coverage statement.** A `loc` entry's
`path` comes from the packet at `lasttime` and is whichever copy APRS-IS kept.
On 2026-11-07 it read `W3YA-1,WIDE1,N3DXC-2,WIDE2*,qAS,K3MJW-10` for KD3CCO-7
while this station's own dated log had that handheld copied DIRECT at 09:53:35,
09:54:35 and 10:48:01. Reading that path as "this station did not hear it" is
wrong, and this session made exactly that mistake before checking the log. The
APRS-IS side does answer what the local logs cannot, which is whether another
gateway carried something this station missed, but it takes both sources to
tell that case apart from a discarded duplicate.

**W3YA-1 is the only first hop this handheld gets.** Every digipeated copy of
KD3CCO-7 in the 2026-11-07 window begins `W3YA-1,WIDE1`, with WO3T-1 or
KE4MHE-10 taking the second hop afterward. Those two never heard the handheld
directly, they heard W3YA-1's repeat. Treat second-hop digipeaters in this
log as evidence about W3YA-1's coverage, not the handheld's.

### Channel load on 144.390 and decoding against it (2026-12-20)

Three scripts, read-only against the logs, behind the draft
`hamradio-source/_articles/aprs-channel-load-2026-12.md`:

| Script | Does | Writes |
|---|---|---|
| `channel_load.py LOGDIR OUTDIR [--txd 0.30] [--tail 0.03]` | Parses every `frames-*.log.gz` into one row per frame, with airtime from exact AX.25 bit stuffing | `events.csv.gz`, `coverage.csv` |
| `channel_load_decode.py OUTDIR` | Infers missed digipeater beacons from fixed timers, with the load around each slot | `slots.csv` |
| `channel_load_report.py OUTDIR` | Every number, table and figure in the article | `report.txt`, `scenario.csv`, `fig_*.png` |
| `channel_load_map.py OUTDIR` | Folium map of the eight nearby digipeaters, colored by site (W3TM-10 residential, the rest mountaintop), thin lines, each label giving distance and packets repeated (rx frames with sender != src, from `events.csv.gz`). Imports positions and helpers from `returning_digis_maps.py` | `aprs_channel_load_2026-12_digipeaters_map.html` |

`channel_load_map.py` needs folium, which the analysis env lacks; it was run
with the `mesh_geo_analysis` env. The PNG is
`google-chrome --headless=new --hide-scrollbars --window-size=1200,900
--virtual-time-budget=8000 --screenshot=digis_map.png file://...`.

Run the other three in the `environment-analysis.yml` env (statsmodels is needed); OUTDIR has
been `analysis-out/channel-load/`, gitignored. LOGDIR is one folder of
symlinks: `archive-2026-11-28/frames-2026-11-09*` through
`frames-2026-11-28-live.log.gz`, plus everything in `archive-2026-12-20/`,
which was pulled from the Pi on 2026-12-20 (`/opt/aprs-igate/archive/frames/`
for 11-29 to 12-17, `run/direwolf.log.1.gz` as `-run1`, and the live log as
`-live`). Duplicate frames across overlapping files are dropped in the parse.
Coverage is 2026-11-09 03:05 UTC to 2026-12-20 19:19 UTC with one hole,
12-18 00:00 to 02:50 UTC.

- **"Load" means busy fraction**: the share of time with at least one decoded
  frame on the air, overlaps counted once, from the exact union of intervals.
  Offered load G counts overlaps twice and is what the ALOHA and CSMA models
  take; convert with busy = 1 - exp(-G). A frame's airtime is 0.30 s preamble +
  stuffed bits / 1200 + 0.03 s tail; the logged timestamp is the frame's end.
- **`EXCLUDE` in the report script removes the 11-29 16:43 to 18:42 UTC
  sweeps and the 12-18 23:32 to 00:33 UTC off-rate baud test**, per
  docs/station/OPERATIONS.md. Add any new contaminated window there, not by hand.
- **Periods**: November (Nov 9 to Dec 6, KE4MHE-10 relaying), early December
  (Dec 8 to 16), now (Dec 17 onward); Dec 7 belongs to none. Results on
  2026-12-20: busy 9.02%, 3.71%, 5.73%.
- **Beacon streams are kept only if they keep time**: median residual 5 s or
  less and 80% of gaps usable. Without that filter N3DXC-2's hourly streams
  and W3VO-1 invent a miss in every gap.
- **Do not build a 10 ms occupancy grid over the whole span.** It ran out of
  memory (exit 144). `_measure` in the report script computes the union
  exactly from merged intervals and matched the grid within 0.07 points.
- **Do not name a variable `C` in a script that uses statsmodels formulas.**
  It shadows patsy's `C()` and fails as "'list' object is not callable".
- **Weak stations decode better at higher load** (W3TM-10, N3DXC-2), which is
  propagation driving both, not collisions. Any decode-against-load figure
  carries that confound.
- **The parser keeps Dire Wolf's decoded speed** (`kmh`, from the "N km/h
  (M MPH)" line after each frame) and the first decoded line (`desc`). Third
  party frames (`}`) carry someone else's position, so `mobile_sources()`
  excludes them: a station is "moving" if at least 10% and at least 3 of its
  own position reports show 10 km/h or more. Without that exclusion, fixed
  iGates such as KB2WAC-1 that gate third-party traffic show up as mobile.
  On 2026-12-20: about half the stations sending positions moved, but they
  carried 8% to 10% of the airtime. **Separate the SANTA* trackers**; their
  test runs made the Dec 18 and 19 09:00 to 10:00 peak, not commuters.
- **W3YA-1 is in the slot table through `DRIFTING`** in
  `channel_load_decode.py` (added 2026-12-20): its 91 B beacon only, against
  a local period (median of the 21 nearest one-period gaps, 3% tolerance),
  because its clock is ~23% slow and wanders ~2% a day and fails the strict
  timer test. 995 of 1,560 decoded (63.8%), matching the 62% in the W3YA-1
  notes; odds ratio per 5 points 1.05 (0.91 to 1.20). Its 84 B stream
  interleaves two schedules and is left out. Distances from the FN10cs
  center: W3TM-10 5.7 km, W3YA-1 10.3, K3DNA 26.1, WO3T-1 41.9, KE4MHE-10
  56.4, W3VO-1 59.5, N3SNN-3 74.2, N3DXC-2 99.2. **When reading own-beacon
  relays by W3YA-1, remember this receiver misses ~36% of W3YA-1's
  transmissions**; its own beacons show no load effect, so a load effect on
  its relays points at W3YA-1's input.
- **SmartBeaconing stations cannot be measured with the missed-beacon
  method**, which needs a fixed timer. Only fixed-timer digipeater beacons
  and this station's own beacons give a known number sent.
- **Own-beacon relays against load fall from 82% to 71% across bins, but most
  of that is day and hour**: odds ratio per 5 points 0.835 raw, 0.905
  (0.781 to 1.048) with day and hour fixed effects. W3YA-1 alone holds at
  0.899 (0.841 to 0.961). 4,606 of the 5,191 beacons are the 11-14 to 11-20
  two-minute week, so check any new figure against day fixed effects.

### W3YA-1's own settings, its slow clock and its low deviation (2026-12-18)

W3YA-1's manager read the KPC-3+ `DISPLAY` listing on 2026-12-18. The redacted
copy (`MYREMOTE` and `RTEXT` removed) is `w3ya1-kpc3-settings-2026-12-18.txt`,
**gitignored: it stays on this machine and is not in the public repository**;
**the emailed original carries
the remote-access password (`RTEXT`) in plain text, so it never goes into the
repository or an article.** Written up as
`hamradio-source/_articles/w3ya-kpc3-clock-and-deviation-2026-12.md` (draft).

**Run `w3ya_kpc_health.py FRAMES OUTDIR [MAPDIR]` before re-deriving any of
this.** It needs matplotlib and scipy, plus folium for the map; on this machine
the `mesh_geo_analysis` env has all three, and `environment-analysis.yml`
lists them. FRAMES is a directory of `frames-*.log.gz` archive chunks.

**What the settings rule out** (checked against the KPC-3+ manual, Rev H):

- **No setting limits a relayed frame's length.** `PACLEN` covers only frames
  built from the serial port, and 128 was the default. `PBBS 100` is the
  default for a 128K unit. So the 102-byte emission ceiling, the 97-byte
  wall and the station-dependent edge below it are not configuration.
- **Named paths and `WIDEn-N` are separate code**: `DIGIPEAT ON` relays
  `W3YA-1` by name, adding nothing; `UITRACE WIDE,30` relays `WIDEn-N`,
  inserting the callsign (+7 B) with a 30 s duplicate window. `UIDIGI` traps
  `WIDE4-4` to `WIDE7-7`; `UIFLOOD WPA,30,ID`; `UIDUPE 30`; `UIDWAIT OFF`;
  `TXDELAY 18`; `MYALIAS` off. **A named relay is not 7 bytes longer**; the
  2026-11-14 article's sweep table said it was and is corrected in place.
- **`PACLEN` was raised to 200 on 12-18.** Predicted to change nothing; any
  relay over 102 B after that edge falsifies the prediction.
- **The `BTEXT` beacon is never heard**: 0 copies in 39 days of archive.

**What this station's logs show, 2026-11-09 to 2026-12-16:**

| Finding | Value | Control |
|---|---|---|
| 10-min beacon slot | 12.28 min, x1.228 | K3DNA (same `APN391`): 10.0 exactly |
| hourly beacons | 73.7 min, x1.228 | WO3T-1 ID: 60.00 |
| daily range of the stretch | x1.193 to x1.290 | worst week 11-16 to 11-22 |
| own beacons decoded here | 2,739 of 4,421, 62% | WO3T-1: 907/913 ID, 1,797/1,830 position |
| 86 B against 93 B beacons | 62% against 62 to 63% | no length effect at this receiver |
| runs of misses | geometric: 629 single misses against 645 expected | independent failures, not outages |
| audio level, median | 20 | other seven 26 to 48; K3DNA 48 |
| mark/space ratio | +1.9 dB | other seven +4.9 to +7.4 |
| daily stretch vs decode rate | Spearman -0.63, p 2e-5, 38 days | partial on load -0.57, p 2e-4 |

- **Every other digipeater keeps time.** Section 6 of the script, over each
  digipeater's own beacons heard direct (40 copies or more): K3DNA 10.00,
  W3VO-1 10.00 and its hourly ID 60.00, N3SNN-3 20.02, WO3T-1 29.88 and ID
  60.00, N3DXC-2 30.03, W3TM-10 30.03, all within 0.4% of a whole minute and
  97 to 100% of gaps on that grid. W3YA-1 is 1.228 on both schedules and only
  32 to 61% on its own grid, because the period drifts, mostly within a day. KE4MHE-10 has
  no direct stream of 40. K3DNA's commonest gap is 20 min (two interleaved
  beacons); the period rule divides by 2 to 4 for that case, never below the
  shortest gap.
- **The same factor on the 10-minute and 60-minute beacons means a slow timer,
  not added delay.** It is not the crystal: the same processor times the
  1200-baud bits, and a 23% error would make W3YA-1 undecodable. Missed timer
  interrupts would fit; that is inference.
- **Not temperature** (N3DXC weather, Spearman +0.22, p 0.20, 36 days).
  **Load adds 3 to 4 points on top of a ~21% base**: daily +0.33 (p 0.04),
  but within a day, gap length against frames/min decoded here during the
  gap is Spearman +0.43 with day and hour medians removed, median gap 12.12
  min in the quietest fifth to 12.52 in the busiest. Every 12th gap (past
  the serial correlation) still gives +0.42 and +0.53, n 143.
- **Section 7 treats the beacon train as a clock signal** (article section
  "The beacon train as a clock signal"). Autocorrelogram: W3YA-1's comb
  washes into a flat floor by ~240 min, the controls stay needle-thin to 6 h;
  peak area 0.61 to 0.64 at every lag to 2.5 h (misses independent at every
  lag). Peak width against lag, log-log slope: W3YA-1 0.82 pooled, 0.79
  within-day (drift, mostly within the day); W3TM-10 0.48 (random walk,
  period 30.03 = 30 min + ~2 s, fits a timer restarted after each TX);
  WO3T-1 0.05 and 0.07 (constant; the 0.5 to 0.8 s floor is Dire Wolf's
  whole-second timestamps). Serial correlation of one-slot gaps: W3YA-1
  +0.46 at lag 1, zero by ~2.5 h; W3TM-10 within noise. Epoch folding per
  day agrees with the median gap (r 0.88), Spearman vs copy -0.67, not
  meaningfully sharper; Rayleigh Z/N median 0.43 for W3YA-1 against 1.00 for
  WO3T-1. O-C on the 14 days with 18 unbroken hours: steadiest 63 s rms,
  worst (11-20) 258 s, one arch, ~2% slow all morning and ~2% fast after.
- **W3YA-1's position beacons run on its time-of-day clock**:
  `BLT n EVERY 00:30:00 STARTING AT 00:00:00` (and 00:10, hourly at 00:20
  and 00:50). The beacon slowness and `DAYTIME` are one clock.
- **The 23% is not in the bit clock** (23% would fail every frame within a
  few bits). Resync on every transition (NRZI plus stuffing, one at least
  every 7 bits) stops drift building up only while the receiver's timing loop
  out-corrects the gap between clocks; beyond that it slips steadily and
  fails at a fixed time into the frame. So a smaller bit-timing gap COULD set
  a length edge. **Tested 2026-12-18 and ruled out** (docs/station/OPERATIONS.md entry,
  `w3ya_baud_sweep.sh`, `w3ya_baud_report.py`, archive
  `archive-2026-11-28/experiments-2026-12-18/`): 89 B 0/24 at 1188, 1200 and
  1212 baud while 76 and 83 B relayed at all three; W3YA-1 relayed 76 B sent
  at 1164, 1170 and 1230 baud (-3%, -2.5%, +2.5%). A loop holding 3% over 620
  bits does not fail 89 B for a gap under 0.5%. Still open: a processor
  falling behind (test: relay rate by length, slow vs fast spells, not yet
  done), and receive audio, radio, site.
- **Dire Wolf's `MODEM n` sets transmit AND receive rate.** Any off-rate test
  from this one station also receives W3YA-1's (1200-baud) relays off-rate.
  On generated audio the receiver decodes 1200 baud from a 1164 to 1260
  setting; on W3YA-1's real signal its slicer count (the `|` marks after the
  audio level, of 9) fell to 1 or 2 at ±2.5 to 3%. Past about ±2.5%, a zero
  is this receiver, not W3YA-1. W3YA-1's own tolerance edges, and the 977-baud
  "23% universe" check, need a second receiver held at 1200.
- **`MODEM` is not validated by `deploy_igate.sh`**; any integer renders.
  `gen_packets` on the Pi reads packets from a FILE, not the command line (a
  44-byte WAV means it read nothing).
- **APRS-IS refuses the login name `N0CALL`.** `aprsis_listen.py` logs in as
  `LISTEN1`, passcode -1 (receive-only); no callsign needed for listening.
- **Every W3YA-1 relay rate this station has measured is likely low by about
  the 62% copy rate.** The zero at 97 B and up survives it.
- **Compare audio levels only inside one receive-gain window.** The volume
  knob moved at 2026-12-09 02:24 UTC (docs/station/OPERATIONS.md); the script stops levels
  at 21:24 EST on 12-08.
- **The combined beacon train drops 16 back-to-back pairs.** The hourly
  WIDE2-2 and WIDE2-1 beacons sometimes go out 1 to 5 s apart; counted as two
  slots they add a phantom slot and shift every later slot number by one,
  which shows up as one-slot jumps in O-C. `w3ya_beacons` keeps the first of
  any two copies under 60 s apart (fixed 2026-12-18; copy rate 2,755/4,437
  became 2,739/4,421, still 62%).
- **Count slots only across runs of up to 4 misses for W3YA-1** (pulsar
  "phase connection"). Its period moves by up to ~0.7 min a slot, so longer
  silences make the slot count ambiguous. `slot_numbers(..., brk_slots=4.5)`.
- **The beacon slot is measured from single-slot gaps (10.8 to 14.5 min).**
  On the slowest days the slot drifts by up to half a minute, so the
  rounded-gap count of beacons sent is good to a few percent, not to a beacon.

**The plan with W3YA-1's manager, in order** (docs/station/OPERATIONS.md 2026-12-18 entry):

1. Record the 12-18 visit: when `PACLEN` changed, and whether anything was
   power-cycled or reseated.
2. Set `DAYTIME`, read it 24 h later. Predicted 3.9 to 5.4 h lost. Can be done
   remotely; changes nothing on the air.
3. Raise `XMITLVL` in steps while this station reads W3YA-1's audio level,
   aiming for the neighbors' 35 to 48 (current receive gain is x1.33 the
   window above, so re-measure the neighbors first). A week on either side
   compares decode rates; the wall should not move.
4. Digi-pi-ter as W3YA-1 for one to two hours on the FT-2900R, KPC-3+
   disconnected, with a length sweep at 83, 89, 95 and 99 B naming W3YA-1.
   Swaps the radio too, so a moved wall cannot say which. **The iGate runs a
   substitute radio that day**: the VX-6R at 5 W, chosen 2026-12-18 over the
   Radtel RT-880G (10 W) for its receiver, since decode rates are the
   measurement and 5 W did not move the cliff in November. Install
   it a day early, re-measure W3YA-1's and WO3T-1's beacon decode rates and
   the audio levels on it, and send the same sweep to the KPC-3+ through it
   that morning, so the KPC and Pi sweeps share transmitter and receiver.
   Sweep: 74 B control, 83, 89, 95, 99, and 150 B as the positive control.
   Disable the handheld's battery saver, dual watch and APO, and check
   `TXDELAY` against its key-up time before trusting a zero. Not 12-23 to
   12-26. Log the swap in docs/station/OPERATIONS.md: new radio, new gain window.
5. TNC-only swap into W3YA-1's own radio (aprs-pi-digipeter BENCH-TEST.md
   step 10), same sweep. This one separates the KPC-3+ from the radio.

**Remote administration** is the KPC-3+'s `MYREMOTE`: connect to that
callsign, answer a challenge built from `RTEXT`, and any command can be
changed. Dire Wolf has no equivalent, so after a swap to the digi-pi-ter,
changes need SSH or a site visit.

### W3YA-1: the whole-archive audit (2026-11-15) supersedes the 97-byte ceiling

**Run `analysis/digi_relay_audit.py <logdir>` before re-deriving any of this.** It
parses every Dire Wolf log, with and without `-T` timestamps, and reports who
relayed what at which length. Pull the logs first:

```bash
scp 'igate@aprs-igate.local:/opt/aprs-igate/archive/frames/*.log.gz' ./logs/
```

**The archives are disjoint, contiguous windows, so do not deduplicate.** The
11-11 file ends 2026-11-10T22:04:18 and the 11-12 file starts 22:04:23. But
`run/direwolf.log.1.gz` and `.2.gz` are **byte-identical** to two of the
archives, and `logfiles()` drops them; counting both double-counts two days.
Timestamps exist only from 2026-11-08T22:05 on, so earlier frames can be dated
only to their file's window.

Audited over **166,803 frames in twelve logs**, 2026-10-27 to 2026-11-15:

| Fact | Value |
|---|---|
| W3YA-1 max frame **emitted** | **102 B** (not 97; 220 copies above 97) |
| W3YA-1 max **decoded** | 95 B |
| W3YA-1 max **as sent** by another station | 91 B (K3ARL-6) |
| KD3CCO-10 relayed by W3YA-1, ≤82 B as sent | **556 of 2,250** |
| KD3CCO-10 relayed by W3YA-1, >82 B as sent | **0 of 304** |
| KD3CCO-1 as an RF source | **never appears**; it is a message addressee only |

- **The published 97-byte ceiling was wrong and both articles are corrected.**
  It came from one day of this archive. The real ceiling is 102, and it does
  **not** explain the downlink failure: a 91-byte gated message would be
  relayed at 98, under it. **Do not reinstate the 97 figure or the "capped at
  90 bytes for anybody" argument.**
- **W3YA-1 is still a genuine outlier on emission.** Max emitted per digipeater:
  N3DXC-2 251, KE4MHE-10 228, WO3T-1 224, **K3DNA 224**, N3SNN-3 224, W3VO-1
  202, W3TM-10 121, **W3YA-1 102**. K3DNA announces the same `APN391`
  Kantronics KPC-3+ firmware, so 102 is a property of that site, not the TNC.
- **The real effect is a cliff at 82/83 bytes as sent, for this station only.**
  Controlled three ways: it holds inside **every** transmit path (`W3YA-1` alone
  0/52, `W3YA-1,WIDE2-1` 0/15, `WIDE1-1` 0/28, `WIDE1-1,WIDE2-2` 0/91, against
  20-59% below 82); inside the same log window and antenna era (0/135 against
  43-50%); and across data types, since `}` and `>` frames appear on both sides.
- **`PACLEN` is ruled out by measurement.** Holding the information field at 55
  bytes and changing only the digipeater count, on-air 82 was relayed 6 of 15
  and on-air 89 was relayed 0 of 15. The **whole frame** is the variable, not
  the field `PACLEN` governs.
- **Other digipeaters carry my long frames fine.** Max of mine relayed:
  KE4MHE-10 150, WO3T-1 150, N3SNN-3 123, N3DXC-2 116, W3VO-1 91, **K3DNA 91**,
  NJ3T-4 91, **W3YA-1 82**, W3TM-10 69. K3DNA relayed 12 of the >82 B frames
  W3YA-1 relayed none of, from 26 km against W3YA-1's 10.
- **The cap is on the whole frame and the hop count does not move it.** W3YA-1
  emitted length by its own hop position, max emitted / max info field: hop 1
  98/64, hop 2 **102/61**, hop 3 100/51, hop 4 97/42, hop 5 94/25, hop 6 94/25,
  hop 7 89/13. **Max emitted stays flat while the field that fits under it
  falls 7 bytes per added path entry**, which is a second independent
  refutation of `PACLEN`. The taper below 96 at six-plus entries tracks sample
  size (320, 68, 18), not a tighter rule. `hop_report()` in the audit script
  reproduces this.
- **The cap belongs to W3YA-1, not to the hop count.** Max emitted at the same
  path-entry count, W3YA-1 against neighbours: 2 entries 98 vs 143-185;
  3 entries 102 vs 149-157; 4 entries 99 vs 167-217; 5 entries 100 vs 224;
  7 entries 94 vs 148-228. It never passes 102 anywhere on 20,000 copies.
- **My blocked frames are inside W3YA-1's own envelope, which kills every
  length explanation.** A 91-byte gated message is 2 path entries and a 57-byte
  info field; W3YA-1 would emit it as 98 bytes with 3 entries and the same
  field. At 3 path entries it has emitted **68 copies at exactly 98 bytes, 200
  at 98 or longer, all with fields of 57 bytes or more**, max 102 and 61. So do
  not re-open frame length as the cause of the 82-byte cliff.
- **Byte counting is exact and two traps make that non-trivial.** Read logs as
  **Latin-1, never UTF-8**: 199 frames carry valid multi-byte UTF-8 sequences
  and a text decode counts two bytes as one character. And Dire Wolf renders
  unprintable bytes as `<0xNN>`, six logged characters for one on-air byte,
  **including spaces** -- `<0x20>` occurs 10,241 times, `<0x0d>` 38,826,
  Mic-E `<0x1c>` 10,849. The 11 `(Not AX.25)` lines have no address field and
  are skipped. Verified against hand-counted frames: the Sheetz `{16}` frame is
  44 info bytes and 78 on-air.
- **Power is ruled out across 5 to 75 W, about 12 dB (2026-11-15).** On the
  single-entry `W3YA-1` path at **Low1, 5 W**: 74 B control 5 of 15, 86 B
  **0 of 15**, 90 B **0 of 15**. At Low3, 30 W: 74 B 10 of 22, 86 B 0 of 12,
  90 B 0 of 15. Pooled, **0 of 57 above the cliff at a 41% control rate**,
  p about 1 in 70,000. **Receiver overload at W3YA-1 is dead**, and so is any
  mechanism that eases with less drive, supply sag pulling the transmitter
  during a long frame included. Do not propose power, a Yagi, or a stronger
  signal again.
- **The 5 W handheld matches the 30 W station.** In the 69-82 B overlap where
  both transmitted, W3YA-1 relayed 6 of 14 of KD3CCO-7 and 42 of 95 of
  KD3CCO-10: 43% against 44%. The handheld never exceeded 80 B, so it says
  nothing about the cliff, but the link is plainly not signal-limited.

- **The bit pattern is not the variable either (2026-11-15).** Three paddings
  at the same 90 bytes, interleaved within every cycle on the explicit
  `W3YA-1` path at Low1: `.` repeated **0 of 12**, `U` (0x55, DC balanced)
  **0 of 12**, pseudo-random printable **0 of 12**, control 74 B **4 of 12**.
  `0 of 36` at a 33% control rate, p about 1 in 800,000. So a standing offset
  or a spectral line walking the slicer is out. What survives of the
  transmitted-signal family is only what no bit pattern touches: carrier
  frequency error, deviation asymmetry and sound-card clock drift. **All three
  are in turn hard to reconcile with K3DNA**, which decodes this station at 91
  bytes on the same `APN391` firmware from 2.6x the distance, so the cause
  points at W3YA-1's installation rather than its firmware.
- **~~Next test: swap the FT-2900R for the VX-6R.~~ CANCELED 2026-11-26.**
  A larger swap was run instead and moved nothing. Do not buy, borrow or dig
  out that radio.

### The 2026-11-26 three-transmitter result: it is the modem, not the station

> **Qualified 2026-11-29.** The archive census shows the channel's four
> hardware-modem digipeaters (K3DNA and NJ3T-4 on KPC-3, WO3T-1 and W3VO-1 on
> UIdigi) relayed **2 of 1,375** at 89 to 96 B, so "hardware modem gets
> through" does not hold across the channel. The 4/7 below is a property of
> the FT5DR, not of hardware modems. See "The population analysis" below.
> The published 2026-11-26 article was rewritten in place on 2026-11-29 to
> drop the modem conclusion; it now reports the census and the preamble test.

A second transmitter was built for the day: **KD3CCO-9**, an FTX-1 Optima on
the laptop, Direwolf in the project's own Docker image, 20 W to an N9TAX.
That is a different radio, sound card, antenna and power level from the
iGate, and it behaves **identically** to it. Frames were handed to each
station byte-exact over KISS by `w3ya_matrix.py`, on an explicit `W3YA-1`
path so a relay is unambiguous.

| On air | FT5DR, internal TNC | KD3CCO-9, Direwolf | KD3CCO-10, Direwolf | pooled Direwolf |
|---|---|---|---|---|
| 76 B | 4/7 | 16/24 | 5/8 | 21/32 |
| 83 B | 1/1 | 4/24 | 2/8 | 6/32 |
| **89 B** | **4/7** | **0/24** | **0/8** | **0/32** |
| 95 B | 0/6 | 0/24 | 0/8 | 0/32 |

**0 of 32 against 4 of 7 at 89 B, Fisher p = 0.0004, and no difference
whatever at the 76 B control (p = 0.81).** The KD3CCO-9 column pools three
transmit configurations that all gave 0/8: plain FM at 44100, D-FM at 44100,
and D-FM at 48000.

- **The contemporaneous control is the strongest part.** At **18:11:32**,
  between frames `{22` and `{23` of the last sweep, W3YA-1 relayed a **93 B**
  frame from NJ3T-4, and a 92 B one from W3YMW minutes earlier. Same
  digipeater, same channel, same minutes it refused every 89 B frame from
  KD3CCO-9. That kills time of day, propagation, W3YA-1 being busy or
  degraded, and any universal length ceiling in one observation.
- **Everything clearing 89 B at W3YA-1 has a hardware or firmware modem.**
  NJ3T-4 is `APN382`, a KPC-3 like W3YA-1 itself. The only two transmitters
  that cannot are the two PC sound cards.
- **Ruled out on 2026-11-26, do not re-test:** the iGate's radio (a different
  one behaves the same), the sound card (two different codecs, same result),
  mic-path audio processing (FM and D-FM identical at 89 B), symbol-timing
  jitter from Direwolf's non-integer 36.75 samples per symbol at 44100
  (48000 gives exactly 40 and changed nothing), deviation, transmit power,
  and antenna.
- **Deviation is measured and is not the discriminator.** At the Pi,
  KD3CCO-7 reads 24 and KD3CCO-9 reads 22 against a population median of 38.
  Under a decibel apart, yet 4/7 against 0/24 at 89 B. The iGate was already
  measured at **2.8 kHz** by Carson's rule on 2026-10-03, inside the 2.5 to
  3.0 kHz target. **Do not chase more deviation**: the level-38 population is
  mostly digipeater retransmissions running hot, and pushing toward them
  drives AFSK into the limiter, which is the failure the published article
  already warns about.
- **The FTX-1 was found clipping** at ALSA `Speaker` 10 and above, with no
  gain in deviation past the knee. It now runs at 9. `USB MOD GAIN` 48 to 80
  did not move the ceiling, and the radio is at its design limit for DATA-FM.
- **What is left** is an interaction between Direwolf's AFSK waveform and
  W3YA-1's single hardware DPLL with no error correction. No mechanism has
  been identified. The cheapest remaining instrument is still W3SWL-2's
  Direwolf log, which needs no transmissions.

### KD3CCO-9, the laptop test transmitter (new 2026-11-26)

`w3ya_matrix.py` builds AX.25 UI frames to an exact on-air byte count and
hands them to one or more Direwolf instances over KISS. It replaces
`w3ya_length_sweep.py` for anything needing byte-exact control, because that
one injects into APRS-IS and lets the gateway build the frame. `--score LOG`
reports relayed/sent per station per length, `--dry-run` builds without
transmitting, and on-air length uses the same accounting as
`digi_length_profile.onair()` so numbers stay comparable across the
repository.

`ftx1_test.conf` is the Direwolf config for the FTX-1. It deliberately has no
`IGSERVER`: a second igate would put another copy of every test frame into
the dedupe window. To bring the station back up:

- **Release the codec from PipeWire first**, or Direwolf cannot open it:
  `pactl set-card-profile alsa_card.usb-C-Media_Electronics_Inc._USB_Audio_Device-00 off`
  (restore with `output:analog-stereo+input:analog-stereo`).
- **Run rigctld on the host, not in the container.** The entrypoint's own
  rigctld wedges there, listening on 4532 but never answering, while the
  identical command works on the host. Unexplained, and worth an hour if it
  matters later. Use
  `rigctld -m 1051 -r /dev/ttyUSB0 -s 38400 -p /dev/ttyACM0 -P RIG -t 4532 -T 127.0.0.1`,
  then run the container with `--network host` and `-e CAT=none`.
- Model **1051**, CAT on `/dev/ttyUSB0` at 38400, PTT via `/dev/ttyACM0`.
  The hamlib mode name that selects D-FM is **`PKTFM`**.
- **Do not send raw CAT with `rigctl w`.** `w "MD0A;"` timed out and left the
  VFO on 146.365 MHz. Use hamlib's own `F` and `M` commands.
- `--group-add 18 --group-add 63` for dialout and audio, `--device /dev/snd`.
- Laptop receive is poor and cannot be fixed: the codec is maxed at +23 dB
  with no boost or source control, and `USB OUT LEVEL` moves nothing in
  either the MODE FM or MODE DATA group. The laptop is a weak second witness
  only; it saw 7 relays where the Pi saw 24. **The Pi is the instrument.**

### The population analysis: every station W3YA-1 hears (2026-11-28/29)

Read-only analysis of the whole archive, 2026-10-22 to 2026-11-29 UTC, for
every transmitter W3YA-1 can hear, not only this station. Written up as
`hamradio-source/_articles/w3ya-relay-variables-2026-11.md` (unpublished),
which absorbed the earlier census draft. The data live in
`archive-2026-11-28/` (gitignored): 21 Pi logs plus `frames-2026-11-28-live.log.gz`,
`tocalls.yaml`, and the `report/`, `variables/`, `models/` outputs.

| Script | Does | Env |
|---|---|---|
| `w3ya_modem_population.py` | Shared trial grouping and the per-transmitter table | any python3 |
| `w3ya_length_report.py` | Length histograms, relay-by-length, refusals tables | needs matplotlib |
| `w3ya_variables.py` | 25 variables per trial, rate tables, clustered regressions; writes `trials.csv.gz` | `aprs_analysis` or `repeater_monitoring` |
| `w3ya_models.py` | Seven models over `trials.csv.gz` (`--only 1,3,...`) | `aprs_analysis` only |

**`aprs_analysis` is a conda env created 2026-11-28** from
`environment-analysis.yml` (python 3.12, statsmodels, scikit-learn, PyMC,
Bambi, ArviZ). It is the only env with PyMC and Bambi.

- **A trial is one frame from one transmitter**, measured from that
  transmitter's own copy, counted only when the next hop is `WIDEn-N` (N of 1
  or more) or `W3YA-1` by name, and only for transmitters W3YA-1 relayed at
  least once. 39,672 trials, 32 transmitters.
- **Untimestamped logs (before 2026-11-08) are grouped by frame count**, a
  10-frame window (`FRAME_WINDOW`), validated against 30 s time grouping on
  the timestamped half.
- **W3YA-1 has no duplicate filter.** It relays a frame again when a second
  digipeater hands it back. An early version dropped those as duplicates and
  threw away real refusals.
- **A digipeater never relays itself.** `build_trials` skips trials where the
  transmitter or source is the digipeater, or W3YA-1 is credited with
  refusing its own frames.
- **Mic-E detection must exclude `AP*` tocalls.** A regex on the destination
  alone matched `APDW17`. Use `is_mice()`.
- **Pooled dose-response curves mix stations.** Short `WIDE1-1` frames come
  from well-heard stations and long ones from poorly heard ones; pooled, the
  `WIDE1-1` half-rate point reads 69 B. Fitted with a plateau per transmitter
  and one cliff per hop it is 82.3 B (78.9 to 87.8) against 91.7 B for
  everything else.
- **Cluster on frame content** (source plus information field) for any test:
  W3NEP-2's most frequent frame alone appears 3,028 times.
- **`archive-2026-10/` duplicates Pi data**; do not add it to a pooled run.

Findings worth knowing:

- **0 of 14,578 frames of 97 B or more relayed**, from every station. Longest
  input relayed 95 B, longest emission 102 B.
- **The edge is about 1.5 B wide (10 ms) and sits at 89 to 93 B for stations
  whose short-frame relay rates differ 2.6 times.** That argues against signal
  margin. The closest digipeaters (WO3T-1 32 km, K3DNA 23 km) fail long
  frames as hard as anyone.
- **Collisions, same-station bursts (1 to 2 s gap: OR 0.11) and W3YA-1
  transmitting within 1 s all cut relays at every length.**
- **Messages are relayed at about 0.04 to 0.18 times the odds of other types,
  within each transmitter**, yet this station's own 76 B messages got 21/32
  on 2026-11-26. Unexplained; the leading idea is several iGates gating the
  same message within seconds.
- **Bit pattern, twist, slicer count and stuffed bits predict nothing** once
  length and station are fixed.
- **The methods disagree on the hop alias.** Firth, the shared-cliff fit and
  the GAM give `WIDE1-1` an edge 5 to 9 B earlier; gradient boosting credits
  station and type instead; the matched-frame test has 15 long trials and
  cannot decide. E2 below is the direct test.
- **Relay rates rose from 2026-11-23** (82 B or less: 21 to 36% a day before,
  40 to 46% after) with this station's mast unchanged. Cause unknown, and
  much of it is station mix: other stations' trials at 82 B or less fell from
  1,836 (11-13 to 11-22) to 472 (11-23 to 11-28).
- **W3YA-1's manager, contacted 2026-11-12, replied on 2026-11-13 that they
  would experiment at their end.** Checked 2026-11-29 for a change around
  11-11 to 11-13: W3YA-1's tocall (`APN391`), beacon text and beacon paths are
  identical across the archive; median relay delay is 1 s on every
  timestamped day (the log's resolution); and excluding KE4MHE-10, the 89 to
  96 B band ran 5/1,240 before 11-08, 3/519 for 11-08 to 11-12, 0/863 for
  11-13 to 11-22, 1/227 after. Nothing at 97 B or more in any period. If
  anything changed at the site, it did not move the length limit. No N3LI
  station appears anywhere in the archive. The manager's email is private
  correspondence: keep its contact details and the position it quotes out of
  this repository and out of articles.

Model caveats, so nobody quotes past them: the mixed model's largest R-hat is
1.018 and its posterior was not saved (ArviZ 1.x `ValueError`); GAM penalty
selection fails in statsmodels 0.15 (`AttributeError`) and the weights are
fixed at 1; SHAP contradicted permutation importance and was dropped; Firth
intervals are from 150 bootstrap resamples.

### Archive tests of H3 to H6 (2026-11-29)

`w3ya_arm2.py LOGDIR --trials-dir archive-2026-11-28/arm2 --out archive-2026-11-28/arm2`
(aprs_analysis env). H3 needs comparison tables built first with
`w3ya_variables.py LOGDIR --tocalls ... --digi KE4MHE-10 --out arm2/variables_KE4MHE-10`
(same for WO3T-1, K3DNA); each takes several minutes. Output `arm2/arm2.md`.

- **The 1 to 2 s burst penalty is W3YA-1's alone.** OR 0.12 (0.08 to 0.16) at
  W3YA-1 against 1.70 at KE4MHE-10 and 1.31 at WO3T-1. Collisions within 1 s
  cost relays at W3YA-1 (0.53) and WO3T-1 (0.61), not KE4MHE-10. **The K3DNA
  comparison is unusable**: this receiver rarely hears K3DNA's transmitter,
  so its rates (0 to 1%) measure reception.
- **"Messages" in the trial table are telemetry definitions**: 2,180 of 2,198
  timestamped message trials are `PARM.`/`UNIT.`/`EQNS.`/`BITS.` frames
  addressed to the sender, from five transmitters, 62% sent 1 to 2 s behind
  the station's previous frame. Person-to-person messages: 7 trials. Timing
  moves the message OR from 0.080 to 0.258; isolated definitions still 2/43
  against positions 142/399. The "several iGates gate the same message" idea
  is refuted.
- **Through KE4MHE-10, positions and objects of 91 to 93 B get through 26 to
  42%; messages of 91 B 0 of 482; everything 94 B and up about 1%.** The edge
  for relayed `WIDE2-1` frames is between 93 and 94 B as heard (100/101 B
  emitted). For this station on `W3YA-1` by name it is between 83 and 89 B,
  so emitted length does not explain the difference.
- **Other copies of the same frame within 3 s raise relay odds** (OR 1.29),
  not lower them.
- **The post-2026-11-23 rise holds within transmitter** (OR 1.35, 1.23 to
  1.48) and is not this receiver: W3YA-1's beacon audio level median 19
  before and after; decoding of W3YA-1's copy when a downstream digipeater
  proves the relay, 92% before and 95% after.

### Robustness checks after review (2026-11-29)

`w3ya_robustness.py LOGDIR --trials archive-2026-11-28/variables/trials.csv.gz --out archive-2026-11-28/robustness`
(aprs_analysis env; about ten minutes, mostly the 150-resample two-level
bootstrap). It changed two conclusions above:

- **The burst and collision effects are mostly this receiver.** Among relays
  a later digipeater proves W3YA-1 made, its own copy was decoded 2 of 29
  times when the sending station had transmitted 1 to 3 s earlier (3,101 of
  3,304 otherwise), and 97% / 61% / 5 of 37 with 0 / 1 / 2+ other frames in
  the 4 s after. W3YA-1 is the weakest digipeater into this receiver, which
  is why the "burst penalty" appeared for it and not for KE4MHE-10 or WO3T-1.
  **Any burst or collision finding about W3YA-1 needs detection corrected
  first.** Detection does not fall with length (99% at 93 to 96 B emitted),
  so the length edge is not an artifact.
- **The `WIDE1-1` edge difference does not survive transmitter-level
  resampling**: 9.4 B, 95% interval -7.6 to 14.3 B. Odds ratios for
  messages, the 1-2 s gap and collisions barely move with transmitter
  clustering, but rest on 13 to 19 transmitters.
- **Survivorship is negligible**: the 19 never-relayed transmitters add 73
  trials and move no band by more than 0.1 point.
- **The 97 B zero** is 14 transmitters and 9,114 distinct frames; the
  rule-of-three bound is 0.03% per distinct frame but 21% per transmitter.
- **The old "142 of 143" detection figure came from a one-off probe** that
  no committed script reproduces. Use 5,908 of 6,529 (90.5%).
- **Held-out check planned**: rerun the strong findings on logs from after
  2026-11-29 once a few weeks have accumulated.

### The preamble experiment, E1 and E2 (2026-11-29)

Hypothesis H1: W3YA-1 accepts a transmission only if preamble (`TXDELAY`) plus
frame ends inside about 0.85 s. Direwolf here has **no `TXDELAY` line, so it
runs the 300 ms default**; ranked by preamble plus frame, the 2026-11-26
results line up if the FT5DR runs about 250 ms (unchecked).

**`w3ya_matrix.py` now varies the preamble per frame** with the KISS
`TXDELAY` command (`--txdelay 15,30,45`, 10 ms units), shuffles cells within
each cycle (`--seed` is printed), writes a two-character preamble code into
the frame text so the log alone scores it, and sends `TXDELAY 30` on exit,
Ctrl-C included. Direwolf 1.7 honors the command and logs `KISS protocol set
TXDELAY = N`; the value holds until changed or Direwolf restarts. The log line
is not proof of the keyed time on the air; nothing here measured that.

- **Score the Pi's own frames from its `[0L ...]` transmit lines.** The Pi
  does not decode itself, so there is no direct received copy. `--score`
  treats `[0L]` as sent.
- **Direwolf prints `*` only after the last used address.** A W3YA-1 relay on
  a `WIDE` path reads `W3YA-1,WIDE1*`, not `W3YA-1*`. The scorer checks for
  the call anywhere in a used path; grepping `W3YA-1\*` misses every WIDE
  relay.
- **Run long sweeps on the Pi, not from the workstation.** The script was
  copied to `~/w3ya-runs/` and run with `nohup` against `127.0.0.1:8001`.
  Backgrounding `cd DIR && nohup ... &` over ssh puts the `cd` in the
  background subshell too, so a following `cat` looks in the wrong directory.
- **`~/aprs-igate` on the Pi is a symlink to `/opt/aprs-igate`**, the unit's
  working directory. One config file, not two. Restarting needs
  `sudo systemctl restart aprs-igate.service`, with a password.

**Results, 2026-11-29. H1 is refuted.** Run logs and the Pi log are in
`archive-2026-11-28/experiments-2026-11-29/`.

E1, 120 messages on `W3YA-1` by name, 30 s apart, 11:46 to 12:47 EST, seed 1129:

| Preamble | 76 B | 83 B | 89 B | 95 B | 99 B |
|---|---|---|---|---|---|
| 150 ms | 4/8 | 5/8 | 0/8 | 0/8 | 0/8 |
| 300 ms | 3/8 | 2/8 | 0/8 | 0/8 | 0/8 |
| 450 ms | 3/8 | 3/8 | 0/8 | 0/8 | 0/8 |

- 89 and 95 B at 150 ms (743 to 783 ms keyed) 0/16; 76 and 83 B at 450 ms
  (957 to 1,003 ms keyed) 6/16. **The edge is between 83 and 89 B whatever
  the preamble.** It is a limit on the frame, in bytes or in time from the
  frame's start; at fixed baud those cannot be told apart. **Do not
  re-propose preamble length or total keyed time.**
- 99 B 0/24 at every preamble. The wall above 96 B and the edge near 89 B
  both behave as frame limits; E1 does not say whether they are one
  mechanism.
- The FT5DR's 4/7 at 89 B (2026-11-26) is now unexplained. Re-running the
  handheld at 89 and 95 B is worth more than E3's delay comparison.

E2, 72 status frames, 45 s apart, 12:47 to 13:42 EST, seed 1130: `W3YA-1` by
name 4/8, 6/8, 0/8 at 76, 83, 89 B; `WIDE1-1` 0/24; `WIDE2-1` 1/24. **W3TM-10
takes `WIDE` frames from this station within 2 to 4 s and KE4MHE-10 takes
others, so a `WIDE` path from here almost never reaches W3YA-1** and the alias
question (H7) cannot be tested from this location. Same day, W3YA-1 relayed
4 of the station's 11 own `WIDE1-1` beacons and status frames; against E2's
0/8 at 76 B that is Fisher p about 0.10.

- **W3TM-10 appends `<0x0a>` to frames it relays**, so its copies do not pair
  with the original on the information field. The scorer reports them as
  unmatched; they are not W3YA-1's.
- **The Pi was restored and verified at 13:42 EST:** `igate.conf` back from
  `igate.conf.bak-kissport-2026-11-29` (md5 `d030a5cf...`, `KISS_PORT = 0`),
  service restarted, `run/direwolf.conf` shows `KISSPORT 0`,
  `IGTXVIA 0 WIDE1-1,WIDE2-1`, `ARATE 48000` and no `TXDELAY` line, nothing
  listening on 8001. `~/w3ya-runs/` was removed from the Pi. The backup file
  is left in place, beside the earlier ones.
- **During the runs the station also sent its own beacon, status and
  scheduled selftest**, each 6 to 9 s after a test frame and after W3YA-1's
  relay window. Every test frame's text is unique (sequence number and run
  marker), so no duplicate rule keyed on content could act on them.

### Traps when running a length sweep

- **aprs.fi cannot see digipeater relays of this station, ever.** Measured
  2026-11-26: the iGate pushed **nine** `W3YA-1*` copies into APRS-IS as
  `[rx>ig]` lines, and aprs.fi stored **none** of them. The direct copy
  arrives about a second earlier with an identical source and information
  field, lands inside the APRS-IS dedupe window, and the repeated copy is
  dropped before storage. Counted on one sweep: the Pi logged 38 receive
  events, aprs.fi held exactly 32, missing precisely the 6 relayed copies.
  This is not a rendering question. aprs.fi *does* print asterisks, and the
  API returns them in plain text for other stations
  (`KB3EWY-9 → W3YA-1,WIDE1*`); the hex view shows `0x2c` after `W3YA-1`,
  never `0x2a`. **Score relays from the local Direwolf log and nothing else.**
  The aprs.fi raw page is also behind a Cloudflare browser check, so neither
  curl nor WebFetch can reach it; only a real browser can.
- **`digi_relay_audit.py` silently ignores a plain `.log` file.** Its
  `logfiles()` keeps only names ending `.log.gz`, so a pulled uncompressed
  `direwolf.log` is skipped with no warning. On 2026-11-26 that read 2 of 3
  logs and ended a day and a half early. Gzip anything before putting it in
  an analysis directory. Same family as the `direwolf.log.gz` naming trap
  below.
- **`grep` without `-a` treats `direwolf.log` as binary** and prints
  "binary file matches" instead of the matching lines, which reads as a clean
  negative. The Python tools are safe because they open `latin-1`; any shell
  grep on that log needs `-a`.
- **An addressee on the whitelist creates a transmit loop.** A test frame
  addressed to `KD3CCO-1` was gated to APRS-IS by W3SWL-2, pulled straight
  back by this station's `IGFILTER g/KD3CCO*`, and **retransmitted on
  `WIDE1-1,WIDE2-2` two seconds later** on the wrong path. `w3ya_matrix.py`
  defaults to addressee `TESTLEN` for that reason. Keep test addressees off
  `WHITELIST_CALLS`.
- **`KISS_PORT` must go back to 0 after testing.** It binds 0.0.0.0 with no
  authentication and anything that reaches it can transmit under MYCALL. The
  config comment says so; honor it.

- **`w3ya_length_sweep.py` had `AX25_OVERHEAD = 27` hardcoded**, which is right
  only for a ONE-entry path. With `TX_VIA = WIDE1-1,WIDE2-2` it understates
  every frame by 7 bytes: the first 2026-11-15 run labelled 74/82/90 actually
  transmitted **81/89/97**. Now fixed, `ax25_overhead()` derives it from
  `TX_VIA`, there is a `--tx-via` override for driving the Pi from a
  workstation, and it refuses a length below the real floor.
- **Sweep on `TX_VIA = W3YA-1`, not the default path.** On
  `WIDE1-1,WIDE2-2` the W3YA-1 control rate is only ~20%, so most cycles carry
  no information about it by the script's own rule; the explicit path gives
  ~41%. Changing it means editing `igate.conf`, `deploy_igate.sh config` and a
  restart. **Restore it afterwards** and confirm `IGTXVIA 0 WIDE1-1,WIDE2-1`
  in `run/direwolf.conf` -- that is the restore target since 2026-11-28, and
  the backup below predates the change, so read the value rather than the
  file name. A backup `igate.conf.bak-txvia-2026-11-15` is on the
  Pi.
- **The script's `sent_at` only means APRS-IS accepted the injection.** Confirm
  each frame against a `[0L` line in `run/direwolf.log` before counting it.
- **Other gateways gate the same APRS-IS message to RF.** A single test message
  showed up transmitted by K2ZRO-1, N3DXC-2, N3TJJ-13 and KB2WAC-1 within
  seconds. Filter on `f.src == "KD3CCO-10"` or they read as relays of our own
  frame, which is the same class of error the self-test echo check once made.
- **Logrotate can fire mid-sweep and split the evidence.** It ran at 15:04 on
  2026-11-15, 28 minutes into a 32-minute sweep, leaving 6 minutes in
  `run/direwolf.log` and the rest in `run/direwolf.log.1.gz`. Analysing only
  the current log found 9 of 48 frames and a 0% control, which looked like a
  dead link and was missing data. **Pull both whenever a sweep spans a
  rotation.**
- **Do not name a pulled log `direwolf.log.gz`.** `logfiles()` skips the
  `direwolf.log.` prefix to drop the rotated copies that duplicate two
  archives, so a pull with that name parses to zero frames silently. Name it
  something else, as `pulled-low1-explicit.log.gz`.

- **Decode `<0xNN>` before measuring any frame length.** Dire Wolf prints a
  non-printable byte as those six characters, so `len()` on the log text adds
  five bytes per escaped byte. That hits every MIC-E frame and every Yaesu
  frame with its trailing `<0x0d>`, and corrupt decodes carrying long runs of
  `<0xff>` land at 300-plus bytes and take over the top of a max-length table.
  Found 2026-11-26 after a re-implementation put K3DNA's maximum at 311 B;
  with escapes decoded it is 224 B and the whole table reproduces. **A max
  emitted over about 240 bytes is the bug, not a finding** -- AX.25 on this
  channel does not go there.
- **One station's tocall is not one station's equipment.** N3DXC-2 transmits
  under `APMI06`, `APN001` and `BEACON`, across two vendors' ranges, so a
  first-seen tocall is an arbitrary pick. Count them before labelling a row.
  The matched pair is safe: K3DNA and W3YA-1 each send `APN391` and nothing
  else, 1,120 and 1,111 beacons over the two logs.
- **The gateway's direct path to K3DNA comes and goes.** 403 direct copies in
  2026-10-29 to 2026-11-20, then **zero** in the 2026-11-25/26 window, where
  all 326 of its beacons and all 511 path appearances arrived via WO3T-1,
  KE4MHE-10 or W3YA-1. aprs.fi puts the last direct copy at 2026-11-20. A
  36-hour window is not enough to measure K3DNA, and a zero there is the
  window rather than the station. KE4MHE-10 moves the other way, 105 emitted
  copies in those three weeks against 5,942 in the following 36 hours.
- **K3DNA relayed a 130-byte frame of ours on 2026-11-26**, which raises the
  `K3DNA 91` entry in the max-of-mine list above. Shared `WIDE1-1,WIDE2-1`
  ladder, credited by path: the gateway heard
  `KD3CCO-10>APDW18,K3DNA,WIDE1,WO3T-1,WIDE2*`, so WO3T-1 emitted the copy
  and K3DNA had handled it first. **Credit by path, not by emission, whenever
  the ladder uses a shared path** -- the station that emitted the copy heard
  is usually not the only one that touched the frame.
- **Equipment comes free from the tocall**, and Dire Wolf prints its own decode
  on the line after each frame. `APN3xx` = Kantronics KPC-3, `APNUxx` = UIdigi,
  `APMIxx` = Microsat WX3in1, `APDW` = Dire Wolf, `APY05D` = Yaesu FT5D,
  `APK1xx` = Kenwood. **Corrected 2026-11-26:** this list previously read
  `APNU` as Kantronics and `APMI` as PLXDigi, both wrong, and that produced a
  refuted equipment-gradient theory built on calling N3SNN-3 a PLXDigi and
  WO3T-1 a Kantronics. N3SNN-3 settles its own case by beaconing the string
  `WX3in1Mini` beside its `APMI04` tocall. Prefer a station's own beacon text
  over the tocall family wherever it names the hardware.
- **Pairing caveat in the audit.** A transmission is keyed on (source,
  information field). W3YA-1 pairs at 99% (608/613), but some relayed copies
  carry a trailing newline the TX-side record lacks, which is why W3TM-10 shows
  384 copies and no matched transmissions. Strip trailing whitespace before
  trusting a per-digipeater zero.
- **The handheld's uplink messages are 74 to 80 on-air bytes**, so they clear
  the 82-byte cliff by 2 to 8 bytes. The 2026-11-07 Sheetz message `{16}` is
  **78 bytes**: info `:SMS      :@self sheetz  ht to my phone!{16` plus a
  trailing CR the FT5D appends, 44 bytes, and W3YA-1 relayed it at 85. Its
  four-for-four uplink record is not margin, it is brevity.

### W3YA-1 repeats the beacons and none of the gated traffic (2026-11-07)

Counted over the text log's window, from echoes of this station's own
transmissions. A path containing `WIDE2` is gated traffic, since `TX_VIA` was
`WIDE1-1,WIDE2-2` when this was counted (`WIDE1-1,WIDE2-1` from 2026-11-28,
which does not change the rule); a path with only `WIDE1*` is a beacon, since
`BEACON_VIA = WIDE1-1`.

| Digipeater | Gated, first hop | Beacons |
|---|---|---|
| WO3T-1 | 26 | 21 |
| KE4MHE-10 | 15 | 19 |
| W3VO-1 | 2 | 1 |
| **W3YA-1** | **0** | **18** |

**This matters because W3YA-1 is the handheld's only first hop.** Every
digipeated copy of KD3CCO-7 in the 2026-11-07 window begins `W3YA-1,WIDE1`.
WO3T-1 and KE4MHE-10 heard W3YA-1's repeat, not the handheld. So the one
digipeater the handheld demonstrably reaches is the one that will not repeat
what this station gates down, and the measured downlink that morning was **4 of
10 messages reaching the radio** against **4 of 4** on the uplink.

**The SMS gateway's retry count is not a delivery signal.** It measures the ack
round trip. On 2026-11-07 two messages (luna, nittany) reached the handheld and
were retried the full three times because no ack came back, and neither
`ack2915` nor `ack2919` appears anywhere in this station's logs. Retries give a
lower bound on failure and nothing more. Delivery was established by reading the
handheld's message list, and that step is not optional: skipping it undercounted
the downlink by half. By site: South Atherton corridor 3 of 4, Elixer Cafe
downtown 0 of 6, Fraser garage fifth floor 1 of 1.

**Building penetration is the limit at the handheld** (established
2026-11-28, superseding the 2026-11-07 reading of this split). Stock rubber
duck on every message. In a moving vehicle for the South Atherton sites and
the Fraser garage, **on foot for both Elixer sites** (four from inside the
building, two from the sidewalk). On 2026-11-28 the same radio took 0 of 6
gated messages inside a South Atherton McDonald's and had working
bidirectional messaging within a minute of walking out to the parking lot,
about twenty meters, with nothing else changed: same radio, same rubber duck,
same path, same digipeaters. Indoors is the limit.

The 2026-11-07 wording held that open air was *worse* than a rubber duck
shielded inside a car, so the limitation sat elsewhere in the chain. That
rested on the two Elixer sidewalk samples, which is a thinner sample than the
conclusion drawn from it, at a more obstructed downtown site than South
Atherton. **Do not carry that inference forward.** A mag-mount rerun is still
worth doing, to find out whether it lifts the overall level rather than the
ranking.

The three easy explanations are ruled out: the station copies W3YA-1 direct 90
times in the same log, so it is not a hearing problem; 28 gated transmissions
with zero repeats against a beacon rate matching WO3T-1's is not sample size;
and where two digipeaters repeat the same gated packet the log holds both, so
nothing is being suppressed.

**Confirmed in a second capture.** `archive-2026-10/frames-15ft-2026-10-30.log.gz`
holds 306 echoes of this station's beacons, 113 of them W3YA-1, against 13
echoes of its gated traffic, none W3YA-1. Different mast height, same split.

**Two explanations are ruled out. Do not re-propose either.**

*Not the `TCPIP` in the payload.* On the protocol, `TCPIP` is never in the AX.25
digipeater path of an RF frame; a gated message is third-party wrapped so the
string lives in the information field after `:}`, and the address fields a
digipeater acts on read `WIDE1-1,WIDE2-2`. A KPC-3 cannot filter on payload
content. On the measurement, W3YA-1 repeated **39 third-party frames** in the
October day, including `KC3ZLD-10>APDW17,NJ3T-4,W3YA-1,WIDE2*` and
`N3TJJ-13>APMI06,W3YA-1,WIDE1*`.

*Not a three-hop ceiling.* The same archive has
`KG4DQH>APT311,W3YA-1,WIDE1*,WIDE2-2:!4052.49N/07746.52W>234/052`. W3YA-1 took
the first hop of a three-hop request from a mobile tracker.

**What is left.** No single factor survives: W3YA-1 accepts third-party packets,
accepts three-hop paths, and accepts this station's beacons, while refusing this
station's gated traffic, which is the combination of the first two. The leading
candidate is **frame length against a thin margin**. Gated messages are the
longest frames this station sends, roughly twice a beacon; KG4DQH's accepted
three-hop frame is a bare position report; W3YA-1 is the most distant of the
three digipeaters involved. That is a candidate, not a conclusion.

The reproduction commands are in README.md under "The aprs.fi API"; the
per-digipeater third-party tabulation runs against the archive with awk and
needs no Pi access.

**Two tests, neither yet run. Do the first one first.**

1. *Length, on the beacon.* Pad the beacon comment until the frame matches a
   gated message in length, leave `BEACON_VIA = WIDE1-1` alone, run an hour.
   W3YA-1 repeats those beacons reliably now. If the padded ones stop appearing
   while WO3T-1 and KE4MHE-10 keep repeating them, frame length is the variable
   and the fix is on the transmit side rather than in the path. The beacon fires
   on a timer, so it builds a sample without waiting for message traffic, and the
   other two digipeaters are a built-in control.
2. *Hop count, on the gated path.* `TX_VIA = WIDE1-1,WIDE2-1`, then watch for
   `KD3CCO-10>APDW17,W3YA-1,WIDE1*,WIDE2-1`. The surviving `WIDE2-1` keeps the
   echo distinguishable from a beacon echo, which bare `WIDE1-1` would not.
   KG4DQH's frame rules out a hard ceiling, but a rule treating two hops
   differently from three is still possible. The current two-hop reach carries
   gated traffic to Cortland, NY, which is of no use to a handheld four miles
   away.

**Do not assume the handheld can hear W3YA-1.** Digipeating is one-way
evidence. W3YA-1 hears the handheld; the reverse is untested and the whole
proposed fix depends on it.

### Two complete round trips, and both happened in direct range (2026-11-21)

A two-way SMSGTE session on the morning of 2026-11-21, 09:46 to 10:54 EST.
Evidence: `run/direwolf.log.1.gz` on the Pi, which spans 11-20 06:05 to 11-21
19:01 EST and is byte-identical to
`archive/frames/frames-2026-11-21-8169b789ae.log.gz`, plus eight photographs of
the FT5D's own message list. **Read the photographs, not the retry count** --
the 2026-11-07 lesson held again here.

**It is two independent streams, not one conversation.** The handheld sent
`@self <word>` as its messages 24 through 28; the phone sent
`@self testing igate <word>` back as SMSGTE's 4719, 4720, 4721, 4723 and 4728.
They are paired by word, not by protocol, so the downlink for "third" precedes
the uplink for "third" by two minutes and nothing is wrong. The gaps in
SMSGTE's numbering are its own global counter, not lost traffic: `[ig>tx]` and
`[0L]` match at 21 and 21.

**The gateway transmitted everything it was offered: 21 of 21.** No whitelist
rejection, no modem refusal. Every ack it gated went out 1 to 2 seconds behind
the uplink that caused it.

**Two round trips are attributable to this station alone, which is new.** Every
earlier claim carried the caveat that four or five other gateways transmit the
same message.

- *Uplink.* Handheld keys `@self sheetz{24` at 09:46:33, heard direct. This
  station puts `ack24` on the air at 09:46:34 and is **the only station to
  transmit `ack24` anywhere in 37 hours of log**. The handheld never retries.
- *Downlink.* This station keys `{4719}` at 09:47:01. The handheld's `ack4719`
  arrives at 09:47:06, heard direct. The next gateway to transmit `{4719}` is
  N3TJJ-13 at 09:47:19, **13 seconds after the ack**. Nothing else could have
  delivered it.

**Everything that reached the handheld reached it in direct range, and nothing
reached it afterward.** The handheld was heard direct at 09:41, 09:46, 09:47
and 09:48, at 1.2, 2.2 and 2.9 miles. Its position beacons then stop entirely
-- "garage 3" was a parking garage, so no GPS fix -- and from 09:54 to 10:53 it
is heard only through W3YA-1. The three downlinks confirmed on the radio
(4719, 4720, 4721) were all keyed between 09:47:01 and 09:50:46. The two keyed
after it went indoors (4723 at 10:21, 4728 at 10:48, each transmitted three
times) do not appear in the photographed message list.

**The cause is the old split, measured a third time on fresh data.** Over the
same 37-hour log this station transmitted 611 beacons and 30 gated frames:

| first hop | beacons repeated | gated repeated |
|---|---|---|
| KE4MHE-10 | 376 | 8 |
| WO3T-1 | 254 | 3 |
| **W3YA-1** | **89** | **0** |
| W3TM-10 | 65 | 0 |
| K3DNA | 0 | 1 |

W3YA-1 is hearing this station constantly and repeated none of its gated
traffic. The baseline to compare against is **34.0%**, W3YA-1's repeat rate on
the beacons that went out alone, because a gated frame is always a single
transmission; at that rate the chance of 0 in 30 is **4e-6**. Do not use the
raw 89/611, which mixes in the paired slots the receiver could not hear --
see the echo section above. **So once the
handheld was reachable only through W3YA-1, nothing this gateway gated could
reach it** -- including the acks, which are 75 on-air bytes and clear every
length ceiling ever proposed for W3YA-1. Gated messages run 99 to 101 bytes.

**One uplink reached nobody at all.** Message 26, `@self alpha`, is in the
handheld's outbox in the photographs and has **zero trace in 37 hours of log**:
no RF copy by any path, and no `ack26` ever offered by APRS-IS, which means
SMSGTE never received it. Message 25 was also missed here on its first
transmission at 09:48:37 and only copied on a retry at 09:54:56; another
gateway carried the first one.

**The radio's acks are mostly invisible from here, and aprs.fi is what shows
them.** This station's log holds `ack4719` and nothing after it, which read at
first as the radio having stopped acknowledging. It had not: aprs.fi has
`ack4721` at 09:50:51, gated by W3SWL-2 on an unrepeated path. The radio
acknowledged 4721 five seconds after this station keyed it, and this receiver
missed the acknowledgement entirely. **An absent ack in this log is not an
absent ack.** Pull the aprs.fi raw view for the handheld before concluding
anything from one. No `ack4720` appears anywhere even so, and 4720 is in the
radio's inbox, so that one arrived unacknowledged.

**Delivery, confirmed against the photographed message list: 3 of 5
downlinks.** 4719, 4720 and 4721 arrived; 4723 and 4728 did not. The operator
confirmed on 2026-11-22 that the photographed inbox is complete.

**The position beacons stop dead at 09:48:46, and that is a GPS story, not a
path story.** A beacon was sent at or near each of the five sites. This
station copied three, at 09:41:15, 09:46:55 and 09:48:46, every one of them
direct AND repeated by W3YA-1. **After 09:48:46 there are none at all**, not
here and not through any of the eight gateways that were copying the
handheld's messages. Third Planet Coffee was indoors and the garage was the
third floor of a concrete structure, so the FT5D had no fix and nothing to
beacon. Messages from those same two sites did get out through W3YA-1, which
is how the two are told apart: the radio could transmit, it just had no
position. Alpha was a moving car under open sky and is the one that does not
fit, because its beacon and its message `{26}` both vanished while `ack4721`
from the same minute reached W3SWL-2.

**A fourth beacon at 09:46:46 never reached this receiver**, and K9SDW-1
gated it on an unrepeated path, as it also did `@self luna{25` at 09:48:37
which this station missed. Another gateway hearing the handheld direct while
this one does not is ordinary marginal-copy behavior, worth remembering before
reading a gap here as a gap on the air.

**`message_site_map.py` draws the sites**, a PNG for the article body and a
folium page beside it. Run it with the `repeater_monitoring` conda env and
plain `python`, NOT `python -I`: folium lives in `~/.local`, outside the env,
and isolated mode cannot see it.

### What this station's channel share actually is (2026-11-07)

Measured from `archive-2026-10/frames-15ft-2026-10-30.log.gz`, counting
originals (no `*` in the path) per source over the 8.2-day window:

- **29,800 RF frames heard, only 4,785 of them originals.** 84% of what this
  station hears is digipeater repeats of other people's packets. Local
  congestion is set by infrastructure relaying, not by anyone's originals.
- **3,634 frames a day** heard at this location.
- 22 stations heard directly. Median **1.3 a day**, mean 26.5. The median is
  dominated by mobiles heard once or twice in eight days, so it is not a
  useful yardstick; the resident infrastructure is what to compare against:
  WO3T-1 **356/day**, W3YA-1 84, K3DNA 49, W3TM-10 37, N3DXC-2 19.5.

This station's own share, originals plus the repeats its one-hop beacon and
three-hop gated path provoke (0.78 and 0.26 repeats each, from the same
window):

| beacon interval | own TX/day | with repeats | share of frames heard | local percentile |
|---|---|---|---|---|
| 30:00 (through 2026-11-07) | 54 | ~93 | 2.6% | 91st |
| **120:00 (set 2026-11-07)** | **18** | **~29** | **0.8%** | **77th** |
| 240:00 (considered, rejected) | 12 | ~18 | 0.5% | 77th |

**Going to 4 hours was rejected because it changes nothing measurable.** There
is a gap in the local distribution between 10.4 and 19.5 packets a day, so 18
and 12 land on the same percentile. It would cost 0.3 points of channel
occupancy and halve the `reach` sample and the W3YA-1 beacon reference again.
Do not revisit this without new data.

**Caveats on the numbers.** "Originals heard directly" misses the 448 stations
heard only via digipeaters, so the population is stations in direct range,
which is the right one for local courtesy but is not "the region." The window
is also the 15-foot/indoor era; the mast hears more now, which grows the
denominator and makes this station's share smaller than the table says. The
estimate is conservative in the safe direction.

### W3YA-1 has a frame length cliff between 75 and 83 bytes (2026-11-07, cause corrected 2026-11-08)

**Measured, and it answers the question this session opened with.** 30 cycles
of `linktest_sweep.py`, stopped early for channel courtesy, with every frame
identical but for padding length:

| on-air bytes | KE4MHE-10 | W3YA-1 | WO3T-1 |
|---|---|---|---|
| 75 (test) | 2 | **2** | 2 |
| 83 | 1 | **0** | 3 |
| 91 | 2 | **0** | 0 |
| 99 | 2 | **0** | 1 |
| 107 | 1 | **0** | 1 |
| 115 | 4 | **0** | 1 |
| 123 | 2 | **0** | 1 |
| 131 | 1 | **0** | 0 |
| 75 (control) | 19 | **17** | 13 |

Pooled: at 75 bytes W3YA-1 repeated **19 of 34**, 56%. At 83 bytes and above,
**0 of 26**. The probability of 26 straight misses at the 56% control rate is
about 3e-10.

**It does not kill the transmit-chain hypothesis, which the 2026-11-07 version
of this entry claimed.** KE4MHE-10 and WO3T-1 repeated frames at every length
up to 131, which shows the audio, deviation and power are good enough for
those two paths. It does not show the signal is clean, and a length-dependent
transmit defect would surface first at the thinnest-margin digipeater. The behavior is
specific to W3YA-1.

**It is not this station's receiver failing on long echoes either.** A W3YA-1
repeat of an 83-byte frame is 90 bytes, because the digipeater inserts its own
callsign. W3YA-1's own beacons are about 86 bytes bare, 93 with one unused
`WIDE2-2` and 100 after a hop, and this station decodes all three shapes dozens
of times in the same window. The receive path handles 90 to 100 byte frames
from W3YA-1 fine.

**Why the original mystery existed.** The beacon is 75 bytes, just under the
cliff, so W3YA-1 repeats it. A gated message is about 120 bytes, far over, so
W3YA-1 never does. That is the whole of it: not `TCPIP`, not hop count, not
power.

**A configured length limit is ruled out (2026-11-08), and that is now only
half true: see the 97-byte emission ceiling below (2026-11-14).** What the
paragraph that follows establishes is that W3YA-1 has no cap at 82 to 90 bytes
decoded, which stands. It does have one at 97 bytes emitted. In
`archive-2026-10/frames-15ft-2026-10-30.log.gz`,
counting only frames where W3YA-1 was the first hop, so it heard them off air
directly, it repeated **2,269 frames with a median decoded length of 84 bytes,
1,139 of them over 82 bytes and 600 over 90**. Decoded length is the
retransmitted length less 7 bytes where W3YA-1 inserted its own callsign, since
that address was not in the frame it had to decode.

| station | longest frame repeated | frames over 82 bytes |
|---|---|---|
| NJ3T-4 | **97** | 622 |
| WV8MT-4 | 94 | 22 |
| K3DNA | 91 | 188 |
| K3ARL-6 | 91 | 1 |
| WO3T-1 | 88 | 50 |
| N3KTX-1 | 88 | 14 |
| W3VLG-14 | 87 | 2 |
| N3DXC-2 | 85 | 57 |
| N3SNN-3 | 84 | 396 |
| **KD3CCO-10** | **75** | **0 of 113** |

**The station's own traffic measures the cliff, and the sweep was not needed.**
Same tool, `--mine` block, over the Pi's `archive/frames/frames-2026-11-*.log.gz`:

| on-air bytes | sent | repeated by W3YA-1 | rate |
|---|---|---|---|
| 75 | 493 | 160 | 32% |
| 79 | 10 | 0 | 0% |
| 83 | 4 | 0 | 0% |
| 91 | 63 | 0 | 0% |
| 99 to 150 | 61 | 0 | 0% |

0 of 128 over 82 bytes at the 32% beacon rate is 1e-22, but 105 of the 128 are
the sweep's own frames. **Dropping every sweep length and adding October's 50
gated frames at 91 bytes leaves 0 of 73 ordinary transmissions over 82 bytes at
a pooled 31% beacon rate, 2e-12.** The archive alone settles it, which is the
case for never running the sweep again.

**The matched-length comparison, which is the whole argument in one line.** On
October 30, at exactly 91 bytes on the air, W3YA-1 repeated **96 frames from
K3DNA and 1 from K3ARL-6, and 0 of the 50 KD3CCO-10 sent**. Same digipeater,
same day, same length.

**Height is not the knob.** October ran on the 15 ft mount, November with the
mast up. W3YA-1's own behavior is identical, median 84 bytes and max 97 in both,
and so is the outcome: 178 frames over 82 bytes from this station across the two
captures, 0 repeated.

**The 79-byte row is the open edge.** 0 of 10 is p = 0.02, which puts the cliff
below 83 rather than at it. Do not write that down as established; 10 frames do
not settle a rate.

**The gated length is 91 to 150 bytes, not "about 120".** It varies with the
message text. The selftest frame is 91 bytes, which is why 91 carries the most
ordinary-traffic evidence.

`digi_length_profile.py` recomputes all of this from any Direwolf text log, with
`--digi` naming the digipeater and `--mine` the own callsign that is always
reported. It reads `archive/frames/frames-*.log.gz` or `run/direwolf.log`, not
`LOG_DIR`, whose dated CSV carries no digipeater path.

So the cliff **below 90 bytes** is a property of this station's signal at
W3YA-1 rather than of its configuration. The 9 stations that get long frames
through are fixed digipeater sites, which is what a margin explanation
predicts. Above 90 bytes sent there is a separate and absolute limit in W3YA-1
itself, measured 2026-11-14 and recorded below.

**W3YA-1 is a Kantronics KPC-3, and K3DNA is the matched control (2026-11-08).**
Both send with tocall `APN391`; the aprs.org tocall registry maps `APN3xx` to
Kantronics KPC-3 ROM versions, and aprs.fi lists W3YA-1's device as a KPC-3. An
identical tocall means the same model and ROM. **K3DNA repeated 12 of the same
50 gated 91-byte frames that W3YA-1 took 0 of**, so identical hardware gave the
opposite result on the same day from the same transmitter. A device explanation
is therefore dead along with a configuration one.

**The KPC-3 cannot do what a per-type or per-length rule would need.** Its UI
digipeat parameters are `DIGIPEAT`, `MYCALL`, `MYALIAS`, `UIDIGI`, `UIFLOOD`,
`UITRACE` and `UIDWAIT`, all matching on a call sign or alias in the AX.25
address field. `PACLEN` (0 to 255) cuts data arriving from the serial port and
does not touch repeated frames. `BUDLIST`/`SUPLIST` select terminal monitoring
only. Nothing reads the information field, so the TNC cannot know a frame's APRS
data type, and nothing rejects a frame by length. Confirmed in the KPC-3 Plus
v8.2 user guide. The data agree: on 2026-10-30 W3YA-1 repeated frames over 82
bytes in **11 APRS data types**, including 320 status reports to 96 bytes (the
sweep's type) and 24 third-party frames to 90 bytes (a gated message's type).

**Three surviving explanations, all of them unreachable from this end:** receive
audio level into that TNC; site noise and co-channel traffic at a 2065 ft ridge;
and a marginal signal from this station at that receiver, since 29% of 75-byte
beacons in October and 32% in November is poor in absolute terms for 5.4 miles
to a mountaintop.

**Corrected 2026-11-14: the third one cannot be the explanation for the
cliff.** Margin is graded and the cliff is a step. AX.25 has no error
correction, so frame survival is `(1 - BER)` to the bit count, and the rate
fitting 44% at 82 bytes predicts about 40% at 86 rather than 0. No single bit
error rate fits both cells. Margin explains the 29%, not the zero. A step needs
a deterministic cause: a cap in that receiver, or something in this station's
signal that worsens with frame duration until it crosses that receiver's decode
threshold. Do not re-list margin as a candidate for the cliff.

**And the long frames are decodable, which rules out gross corruption.** On
2026-10-30 this station sent 50 frames at 91 bytes. W3YA-1 repeated 0, **K3DNA
repeated 3 and WO3T-1 repeated 1**. Per-digipeater, by the length this station
sent: W3TM-10 only ever 76, W3YA-1 max 75, WO3T-1 75 and 91, K3DNA 75, 91 and
98.

**Confound to respect in any beacon-against-message comparison.** Beacons go out
on `BEACON_VIA = WIDE1-1` and gated messages on `TX_VIA`, which was
`WIDE1-1,WIDE2-2` for every measurement in this section and is
`WIDE1-1,WIDE2-1` from 2026-11-28. Either way the two offer different aliases
and draw different responders. K3DNA repeats 6%
of the long frames and 0.8% of the short ones, which is an alias effect and not
a length effect. The 2026-11-14 sweep held the path fixed and is the cleaner
evidence.

**A transmit fault is not a candidate, structurally.** Anything wrong at this
end reaches every receiver identically, so it cannot single out one digipeater.
A corruption-type fault would also cost every receiver the same frames, and it
does not: in the sweep KE4MHE-10 went 21 of 34 at 75 bytes to 13 of 26 at 83
through 131 (62% to 50%, not a real difference at that sample), WO3T-1 15 of 34
to 7 of 26 (44% to 27%, in the range frame duration predicts from collisions).
**Deviation was already measured at 2.8 kHz on 2026-10-03** (see the Carson's
rule entry above); do not write that it is unmeasured. Raising power remains
worth doing as a margin test, not as a fault test.

**Height insensitivity is geometry, not evidence about margin (2026-11-08).**
This was got wrong once in the same session and then corrected, so do not
re-derive it. W3YA-1's pickup barely moves with this station's antenna height:
29% at 15 ft, 32% at 27 ft, and 11 to 7 across the mast fall while WO3T-1 and
KE4MHE-10 both went to zero. The tempting reading is "the link is not
margin-limited". **It does not follow.** Height buys clearance, the path to a
mountaintop is already clear line of sight, and a ridge station can still see
an antenna lying on the ground where valley stations cannot. The observation
says W3YA-1 has the most robust geometry of any digipeater here, and nothing
about its margin.

**The handheld is the matched transmitter, and it gets through (2026-11-08).**
W3YA-1 repeats KD3CCO-7 at 68 and 77 bytes on air, from downtown, on a rubber
duck, and the Nov 7 run found every digipeated copy of the handheld beginning
`W3YA-1,WIDE1`. So W3YA-1 is not failing on frames of that length, only on
frames from the igate above it. **The handheld never transmits above 79 bytes
on air**, its longest being "angelos 2", so it has never been tested above the
cliff and cannot locate it.

**What the two transmitters differ in is the modulation chain.** The handheld
modulates from the FT5D's own modem; the igate modulates from Direwolf through
the Digirig into the radio's audio input. If a level-independent defect exists,
frequency offset, deviation asymmetry, clipping or sound-card bit timing, that
chain is the only place left for it. An occupied-bandwidth deviation check
cannot see any of those, which is why the 2.8 kHz measurement does not close
it.

**The selftest ack loop already measures the 91-byte path, and it works.**
aprs.fi's 2-day raw window held 8 selftests and 4 acks from KD3CCO-7, which is
4 of 5 in daylight hours with the overnight ones unanswered. The handheld
decodes the igate's 91-byte gated frames at the house. That rules out frame
corruption and nothing else: at that range it has enormous margin.

**W3SWL-2 is the best unused instrument.** A Direwolf igate at FN10BS, online
since 2026-10-31, which heard KD3CCO-10 242 times in 2026-11, more than it
heard any other station. Direwolf logs which slicer decoded each frame and
whether bit-error correction was needed. **Asking its operator for that is the
cheapest remaining test of this station's signal quality**, and it needs no
transmissions. For scale on the decoder asymmetry: this station's own receiver
runs at least six slicers, visible as `[0.4]` and `[0.5]` in the log, against
W3YA-1's single hardware DPLL with no error correction.

**Per-digipeater beacon rates are not clean margin proxies.** W3TM-10 takes 46%
of this station's beacons and W3YA-1 29%, which looks like a ranking and is
not one. A one-hop beacon echo is only logged if this station hears that
digipeater directly, while a two-hop gated frame gets a second chance to be
seen through the next hop, so the denominators differ per digipeater. Use them
for existence, not for ordering.

**Published distances come from the beaconed position, not the antenna.** The
beacon reports the center of its grid square by design, so every distance in
the articles is measured from there and is deliberately coarse. If one looks
slightly off against a map, that is the rounding and not an error. **Do not
recompute these from the true antenna location, and do not put that location,
or any distance or bearing derived from it, into this repository or an
article.** Two precise distances to known stations locate a house.

**The sharpness needs no separate explanation now.** Fitting an independent
per-bit error rate to 56% at 75 bytes predicts 53% at 83 bytes, so 0 of 26 is
not a simple bit-error-rate effect (p ~ 3e-9). Independent bit errors are the
wrong model for a hardware modem that recovers its bit clock in a DPLL and
corrects nothing.

**Practical consequence: W3YA-1 is unavailable for message downlink at the
power and antenna of that run.** "No setting on this end changes that" was the
2026-11-07 wording and does not survive the archive check above: if the cause
is margin, power, antenna and transmit audio are all in play, and the HIGH
power arm is still unmeasured. A third-party wrapper alone is about 41
bytes, so even a one-character gated message runs about 75 bytes with a one-hop
path and 82 with two. Shortening `TX_VIA` buys 7 bytes, nowhere near enough for
real message text. The downlink has to rely on WO3T-1, KE4MHE-10 and direct
copy, none of which the handheld reached from downtown.

**The free confirmation, if ever wanted:** grep the text log for
`[ig>tx] KD3CCO-10>APDW17,W3YA-1` with an `LT ` marker. If some other gateway
had heard W3YA-1 repeating a long test frame, it would have come back from
APRS-IS. That check does not depend on this station's receiver at all.

**The per-length verdict in both scripts is too conservative for a short run.**
It needs 6 informative cycles per length and got 1 to 4, so it reported
"undecided" everywhere while the pooled numbers were already decisive. Both
scripts now print a pooled block; read that first.

### The HIGH arm is measured and the 79-byte edge is closed (2026-11-14)

**The HIGH power arm the 2026-11-08 entry asked for is done, and it is a null.**
The radio is an FT-2900R and the two settings are Low3 and High, **30 W and
75 W, a 4.0 dB step**, not 5 W and 75 W. Above the cliff, meaning 86 on-air bytes and up:
0 of 24 at 30 W and 0 of 18 at 75 W. Below it: 15 of 29 at 30 W against 3 of 12
at 75 W, one-tailed
Fisher p = 0.11, which is no change in either direction. High is the radio's
maximum, so no larger power step exists at this station. This sits beside the
8 dB step in 2026-09 that also bought nothing measurable.

**The 79-byte edge is closed, and it went the other way.** The old reading was
0 of 10 at 79 bytes, flagged here as not established. New numbers, all on-air:
**81 bytes 4 of 9, 82 bytes 6 of 15, 86 bytes 0 of 12.** 81 and 82 are
repeated, so the cliff sits **between 82 and 86 on-air bytes**, not below 83.
The old 0 of 10 at 79 was a fluke and the warning against writing it down was
right.

**New control: W3YA-1 answers its own callsign.** Every earlier run used
`WIDE1-1`. With `TX_VIA = W3YA-1`, frames below the threshold were repeated
16 of 35. That removes an alias-only digipeat configuration, which nothing had
tested.

**New control: the information field is not what is counted.** Holding the
information field at exactly 55 bytes and changing only the digipeater count,
which costs 7 bytes of address field and nothing in the field itself:

| Information field | Digipeaters | On-air bytes | Repeated |
|---|---|---|---|
| 55 | 1 | 82 | 4 of 9 |
| 55 | 2 | 89 | 0 of 10 |

Same message, same message length, 7 more header bytes, and it stops. So the
whole frame is the variable. At 1200 baud that is also airtime, and the two
cannot be separated from this end.

**Every figure in this entry is an on-air length**, the arithmetic
`digi_length_profile.py` and `linktest_sweep.py` already use: 7 per address,
control, PID, information, flag, FCS, flag. `w3ya_length_sweep.py` counted
2 bytes less until 2026-11-14, so any figure taken off that tool before then is
low by 2 and does not line up with the tables above.

**Do not ask W3YA-1's manager about `PACLEN`.** This session drafted that email
before reading this file, and it is wrong twice over for reasons already
recorded above: `PACLEN` cuts data arriving from the serial port and does not
touch repeated frames, and W3YA-1 demonstrably repeats 84 to 97 byte frames
from nine other stations, including K3DNA which is another KPC-3 on the same
`APN391` tocall and took 12 of the same 50 frames W3YA-1 took 0 of. A
configuration or device cause is dead. The three surviving explanations are the
ones listed above: receive audio into that TNC, site noise at the ridge, and
this station's margin at that receiver.

**The sweep was re-run against the instruction below, and cost about 141 frames
over three hours.** It produced the three controls above, which the archive
cannot produce because the archive holds no callsign-path frames and no
matched-information-field pairs. It produced nothing about the cause. The
instruction stands: read this file before transmitting.

### Direwolf's -T timestamp broke twelve log-parsing sites (regression 2026-11-08, found 2026-11-14)

Commit `6073541` added `-T "%Y-%m-%dT%H:%M:%S%z"`, which puts the timestamp
**inside the existing bracket**: `[0L]` became `[0L 2026-11-14T04:31:52-0500]`.
Everything anchored on `^\[0L\]` or `^\[0\.[0-9]+\]` stopped matching that
day, and so did every `sed 's/:.*//'`, which then truncated at the timestamp's
own colon and left no path to parse.

What was silently dead for six days:

- `cmd_selftest` step 3 reported `FAIL at step 3: the gateway had the message
  and did not transmit it` every four hours, while the log showed the `[0L]`
  transmission one second after each report.
- `cmd_selftest` step 4 never fired, so the echo proof was unavailable.
- `_selftest_repeats` returned no repeater attribution at all.
- `cmd_monitor` printed no `IS GATED`, `TX LOCAL` or `RF RX` lines, which is
  the tool the step 3 failure message tells the operator to use.
- `cmd_reach`'s floor was zero.
- `heard_spatial.py` parsed zero RX frames from any console log after 11-08.

Fixed in `deploy_igate.sh` (patterns given `[^]]*`; the three attribution
`sed`s given a leading-bracket strip; monitor's `[0L]` branch given a
`sub()`-based body extraction in place of `substr($0, 6)`) and in
`heard_spatial.py`'s `RX_FRAME`.

**A thirteenth site turned up once the fixtures were fixed: `igate-archive.sh`.**
Its four transmit counters, for beacons sent, gated frames sent, beacon repeats
and gated repeats, had all been reading zero since 2026-11-08, so every archive
summary written in that window understates them. The daily TSVs from
2026-11-08 to 2026-11-14 are wrong in those four columns and nothing else.

**The fixtures are now deliberately mixed.** `test_archive.sh` emits both
bracket shapes and `test_heard_spatial.py` asserts that a line parses
identically with and without a `-T` timestamp. Every fixture used the old shape
before, which is the whole reason six days of broken parsing passed its own
tests. Keep both shapes in any new fixture: the archive holds logs from either
side of the change.

Two more faults surfaced once steps 3 and 4 fired again:

- **Step 5's ack match had no boundary.** `ack${msgid}` with msgid 36 matched a
  genuine `ack3686` from twelve minutes earlier and reported a delivery that
  never happened. Now `ack${msgid}([^0-9]|$)`.
- **Step 4 printed the starred path entry**, which is usually a routing alias
  after callsign substitution, so it credited `WIDE1` and `WIDE2` with repeats
  that KE4MHE-10 and WO3T-1 made. Now skips aliases the way
  `_selftest_repeats` and `cmd_reach` do.

**None of it is deployed or verified.** The fixes are in the working tree with
`bash -n` clean and nothing more. Deploying `deploy_igate.sh` to the Pi and
running one `selftest` is the verification, and it has not been done.

### The downlink has at least five transmitting gateways, not one (2026-11-14)

The README's downlink section says "there is no redundancy here" and "only this
one has these callsigns whitelisted". Both are wrong. Frames addressed to
KD3CCO-7 were observed being gated to RF independently by **KB2WAC-1, N3TJJ-7,
N3DXC-2 and N3TJJ-13**, each identifiable by its own callsign before the `*`
inside the third-party header. Whitelisting is not what another igate needs:
having heard the addressee is enough.

Also wrong in that section: condition 1, that the gateway "must have heard the
addressed station on RF recently". This station gated messages to KD3CCO-7
through six days of that radio being switched off, and gated test frames to
KD3CCO-9, an SSID it has never heard at all.

### W3YA-1 emits nothing above 97 on-air bytes, which caps every sender at 90 (2026-11-14)

**This is the fact that closes the downlink question, and it is a limit in the
digipeater.** Measured from `archive-2026-10/frames-15ft-2026-10-30.log.gz`,
reconstructing what W3YA-1 emitted by removing 7 bytes for each digipeater that
acted after it:

| population | n | min | median | max |
|---|---|---|---|---|
| frames W3YA-1 originated | 931 | 86 | 93 | **107** |
| frames W3YA-1 relayed | 8,218 | 42 | 79 | **97** |

The tail of the relayed set is 93 (887 frames), 94 (49), 95 (2), 96 (22),
97 (90), **and zero at 98 and above.** Restricting to frames where W3YA-1 was
the last used hop gives the same 97, so the filter did not manufacture it.

**It is not a supply artifact.** The same log holds 9,519 received frames of
98 bytes or more, to a maximum of 231. **It is not the transmitter either**: its
own beacons reach 107.

**The 7-byte insertion converts the ceiling into a limit on senders.** W3YA-1
inserts its callsign ahead of the alias it consumed, so
`KD3CCO-10>APDW17,WIDE1-1` comes back as `KD3CCO-10>APDW17,W3YA-1,WIDE1*`. A
frame of 90 bytes as sent is relayed as 97; 91 becomes 98 and has never been
observed. **So 90 bytes sent is the hard limit for any station, and a gated
message on this station is 91 to 150.** No `TX_VIA`, power or antenna change
reaches it. Stop treating the downlink through W3YA-1 as a margin problem.

**The station-selective effect is real and separate, and sits below the
ceiling.** At 92 to 94 bytes emitted, under the 97 limit, W3YA-1 relayed for
NJ3T-4 885 times, WV8MT-4 45, W3VLG-14 4, WD4ITN-4 3, WW0N-7 2, KA2NDW-1 once,
and for KD3CCO-10 not once. The 2026-11-14 sweep sent 12 frames at 86 on-air,
which would be relayed as 93, and got 0 against a 44% baseline, p = 0.001.
W3YA-1 emitted 887 frames at exactly 93 bytes in the archive. So two distinct
things are going on and only the ceiling is explained.

**What the ceiling is remains open.** A configured or firmware cap on relayed
length fits, and so does a site condition that spoils transmissions past about
0.65 seconds of airtime, since length and airtime are the same variable at 1200
baud. No documented KPC-3 parameter caps relayed frame length, so if it is
configuration it is not a setting in the manual. The useful thing to send the
manager is the measurement, not a guess at a parameter.

**Reproduce it with `digi_emission_ceiling.py --digi W3YA-1 <log>`**, added
2026-11-14 because the figures above came from a throwaway script and nothing
in the repo could re-derive them. It reports both cuts, the supply column that
makes the ceiling meaningful, and refuses to call a ceiling a ceiling when no
longer frames existed to relay.

**`digi_length_profile.py` used to fail silently on a compressed log**, reading
the gzip stream as text, matching nothing and printing "none" as though that
were an answer. That nearly inverted the conclusion above. Fixed 2026-11-14 by
sniffing the gzip magic, so a `.log.gz` path now works directly as well as
through `zcat`.

### The length sweep exists, was paused for channel courtesy (2026-11-07)

`linktest_sweep.py` and `linktest_report.py` are built, self-tested and proven
to transmit (`[0L] KD3CCO-10>APDW17,WIDE1-1:>LT C001 b075` confirmed in the
log). The full sweep was **stopped early on purpose**: at 4 frames a minute it
adds real congestion to 144.390, and that cost is not worth paying for a
question the station's own traffic answers outright. **Do not run it again for
this question.** `digi_length_profile.py` over the archive gives a larger sample
at zero channel cost, which is recorded above. If some later question does need
it, prefer `--cycle-seconds 300` and two or three lengths over the defaults.

**The smoke test's one data point:** a 75-byte control frame was repeated by
W3YA-1, WO3T-1 **and** KE4MHE-10; the 131-byte test frame by none of them. One
sample each, so it is a hint, not a result. The archive has since confirmed the
shape it suggested: every digipeater has its own length cliff set by its own
margin to this station, W3YA-1's falling below the gated length and the other
two above it, and the cause is on this station's side rather than in W3YA-1's
configuration.

**The LOW3 arm is already measured, for free.** The November archive holds 128
transmissions over 82 bytes with zero W3YA-1 echoes against 160 of 493 beacons
repeated, all at the power the radio was already set to. So only the HIGH arm is missing, and
`./deploy_igate.sh selftest` produces exactly one gated RF frame at the real
length per invocation. Ten or fifteen of those at HIGH is the whole remaining
experiment, against 28 already banked at LOW3, and it adds about a dozen frames
rather than hundreds. Raising power costs no extra airtime: a 120-byte frame
occupies the same time slot at 5 W or 75 W.

**Confirm the power setting did not change during the November window** before
treating those 28 as a clean arm. There is no CAT port, so nothing in the
software can read or log it, which is the whole weakness of the method.

**`radios/digirig.conf` carries an older power note that is stale context, not
a current finding.** It recorded W3YA-1 repeating 2 of 8 beacons and concluded
"power is not the knob; antenna height is." That was measured on an **indoor
antenna**, and W3YA-1 repeated 18 beacons in the November window on the mast,
so the relationship changed. The note's metric was also insensitive: success
rate at one frame length cannot see a cliff move. Do not cite it as settling
the power question.

### Elevation is not why the downlink failed (2026-11-07)

Checked because it is the obvious next idea, and it does not hold. Every test
site that morning sits inside a 93 ft band of ground elevation and the station
is above all of them. The **highest** site delivered, the second highest failed
all six times, and the lowest failed too. Distance does not separate them
either: the farthest site delivered and nearer ones both delivered and failed. The table is in the blog article; it is not repeated here
because it would put the station's position back into this repository by
arithmetic.

**The argument that settles it:** the handheld's own message from inside that
cafe was copied **direct** by this station at 09:54:35, street level, no
digipeater. A path blocked by terrain is blocked both ways. The path exists, so
elevation is not the variable.

**Mobility is ruled out too.** The tempting explanation was that a moving car
samples new ground between retries while a stationary operator retries the same
spot. The Fraser garage message was sent to a **parked** car on the fifth floor,
went out once, and was acknowledged in 7 seconds. A stationary receiver did
fine.

**What is still open.** All six failures came from one address, so they are six
samples of one place, not six samples of a condition. Elixer differs from the
working sites in two surviving ways: on foot rather than in a vehicle, and
ground level in a downtown block. **Only one of those points the right way.** A
rubber duck in a car body sitting in the car's noise is a worse receive setup
than the same antenna in open air, so if being out of the vehicle were the cause
the on-foot site should have done better, not gone 0 of 6. Height is the
survivor that explains the direction.

The separating test: three messages from the Fraser garage ground floor against
three from its fifth floor, **parked in the car both times**, which holds
location, posture, mobility and the antenna's surroundings fixed and moves only
height. Note the condition to match is in-vehicle, not on-foot, because
in-vehicle is the one already known to work.

### Another gateway carried a message this station never heard (2026-11-07)

The SMS gateway acknowledged handheld message `{17}`, which appears nowhere in
this station's logs in any form. Positive proof that the local logs are a
partial view, alongside the Cortland echo in the next section, which arrived
only because APRS-IS handed it back.

### A corrupted echo defeated third-party loop detection (2026-11-07)

One gated message came back around. KD3CCO-10's own RF transmission was
digipeated by KE4MHE-10, then N3TJJ-7 and KC2ANT-1, gated back to APRS-IS by
KB2LUV-1, and arrived at this station as `[ig>tx]`, which re-transmitted it
wrapped in a second layer of third-party encapsulation:

```
[ig>tx] KD3CCO-10>APDW17,KE4MHE-10,WIDE1,N3TJJ-7,KC2ANT-1,WIDE2*,qAR,KB2LUV-1:}SMS>APOSMS,TCPYP,KD3CCO-1p*::KD3CCO-7 :...
[0L] KD3CCO-10>APDW17,WIDE1-1,WIDE2-2:}KD3CCO-10>APDW17,TCPIP,KD3CCO-10*:}SMS>APOSMS,TCPYP,KD3CCO-1p*::KD3CCO-7 :...
```

Note `TCPYP` for `TCPIP` and `KD3CCO-1p*` for `KD3CCO-10*`. Loop detection
drops a third-party packet whose inner path carries this station's own
callsign, and RF bit errors corrupted that callsign past recognition, so the
check passed it. The `g/KD3CCO*` whitelist term then matched the outer source,
which is KD3CCO-10 itself.

**Observed once**, so this is a recorded mechanism rather than a measured rate.
It self-limited here. Each pass adds an encapsulation layer, so a sustained
loop would be visible as growing `}` nesting in `[0L]` lines:

```
grep -c '}.*}.*}' /opt/aprs-igate/run/direwolf.log
```


**Retry count reads as an ack signal.** The SMS gateway resends until acked, so
a message appearing once in `what=msg` was acknowledged and one appearing six
times was not. Note that SMS-gateway message bodies carry phone numbers;
redact before writing output anywhere.

### Frames in the archive are chunks, not days (2026-11-08)

**`archive/frames/frames-YYYY-MM-DD-<hash>.log.gz` is named for the day the
archiver first saw the chunk, not the day it covers.** `igate-archive.sh`
copies logrotate generations deduplicated by content; its own comment says
"whatever day it was first seen on". A chunk is 8 MB of text log, which at this
station takes about a day and a half to fill, so five files named 11-01 to
11-08 covered roughly 10-30 to 11-08. **A day with no file is a day no chunk
finished, not a day with no data.** 11-03 and 11-07 have no file and are
ordinary days of 9,420 and 9,047 packets.

**For anything per-day, use `logs/YYYY-MM-DD.log`**, Direwolf's dated CSV,
named with `gmtime_r` and therefore genuinely one UTC day. It has no
digipeater path column, so it cannot do length work, but it is the right
record for outages and daily counts:

```
cd ~/aprs-igate && for f in logs/*.log; do printf '%s  %6d rows\n' \
  "$(basename "$f" .log)" "$(( $(wc -l < "$f") - 1 ))"; done
```

**Transmit lines are logged whether or not RF left the antenna.** Direwolf
prints `[0L]` for a queued frame with the radio off or the antenna down, so
frames from an outage inflate the denominator of any rate computed over that
window. **2026-11-06 is the known outage**, 1,913 packets against a 9,047
median. Exclude it with `digi_length_profile.py --since/--until` rather than
leaving it in: it moves W3YA-1's beacon rate from 32% to about 36%.

**The clean rate is 55%, not 32%, and the 32% is not simply the 55% with the
outages left in (2026-11-13).** W3YA-1 repeats **55%** of this station's 75-byte
beacons over the clean stretch, which agrees with the **56%** the sweep's own
controls measured in a 15-minute window with the mast up. Two independent
measurements in the same era landing within a point of each other is what makes
55% the figure to quote. **29%, 32% and 36% are superseded and should not be
used**, including where they still appear in the entries above and in
`aprs-downlink-paths-2026-11.md`, which has 29% and 32% in its "what is left"
section. The direction matters: a higher control rate makes the long-frame
absence *more* improbable, not less. Against 55%, the 23 consecutive misses on
ordinary (non-sweep) frames over 82 bytes come out at about 8.5e-9, roughly one
in a hundred million.

**Do not describe the correction as "the month minus the radio-off windows." The
arithmetic rules that out.** The recorded base is 160 repeats of 493 beacons,
32.5%. November's four no-RF windows total about 23 h, which is roughly 47
queued `[0L]` beacons at one beacon per 30 minutes, and removing only those
gives 160/446 = **35.9%**. Reaching 55% with the numerator fixed needs the
denominator down to 291, so about **202 beacons excluded, 41% of the month**.
That can only come from also dropping the 2026-10-30 to 11-05 stretch, where the
mast was slipping and then on the ground and beacons went out from a degraded
antenna. **So 55% is the rate over the post-rebuild era, not the whole month with
holes punched out**, which is also why it matches a sweep control taken in that
same era.

**This composition is inferred from the counts, not read off the run that
produced 55%.** That run came from a pasted Pi session and its exact `--since`
bounds are not recorded here. **Re-derive it from
`archive/frames/frames-2026-11-*.log.gz` before quoting 55% in anything new**,
and write the bounds down when doing so.

**The four windows with no RF path** are 2026-11-01 14:30-14:45 UTC (15 m),
2026-11-05 19:46-22:12 UTC (mast on the ground, 2 h 26 m), 2026-11-05 22:12 to
2026-11-06 18:00 UTC (19 h 48 m), and 2026-11-13 17:31-18:23 UTC (52 m, the
stop-collar fitting). The full table with the reasons is `docs/station/OPERATIONS.md`,
"Data-quality windows at a glance". **Size the correction to the hole**: the
19 h 48 m one is worth excising and the 52 m one puts about 2 phantom beacons in
and is not.

**Two traps in the exclusion itself.** `--since/--until` *selects* a window
rather than excluding one, so passing an outage's own edges keeps the outage and
discards the month; a hole in the middle of a UTC day therefore needs two runs
pooled by hand, or the whole UTC day dropped. And `parse_bound` accepts only
`%Y-%m-%d`, `%Y-%m-%dT%H:%M:%S` and `%Y-%m-%dT%H:%M:%S%z`, so a bound written
without seconds is rejected rather than rounded.

**Since 2026-11-08 the text log is timestamped.** Both direwolf invocations,
`deploy_igate.sh` bare-metal and `entrypoint.sh` container, pass
`-T "%Y-%m-%dT%H:%M:%S%z"`. Direwolf puts the stamp **inside** the existing
bracket, on received and transmitted frames alike: `[0.3 2026-11-08T21:56:02-0500]`
and `[0L 2026-11-08T21:56:02-0500]`. It uses `localtime_r` while the daily CSV
uses `gmtime_r`, which is why `%z` is not optional. **Any new parser of this
log must accept the timestamp**; `digi_length_profile.py` and
`linktest_report.py` were updated in the same commit and still read older
undated logs, reporting how many lines were undated.

**`rotate 2` plus a once-daily archiver tolerates at most two new chunks per
day.** Safe at current traffic, where a chunk takes a day and a half. If
traffic triples, chunks will age out before the archiver sees them.

### The log's reach is set by traffic, not by the uptime

`uptime -s` was 2026-10-12 and the log reached back only to 10-22. `run/` is a
32 MB tmpfs rotated hourly at 8 MB with two generations, so **the readable
history is however many days of this station's traffic fit in 8 MB**, not
however long the station has been up. That was about eight days at 48 beacons
a day and a measured **3.2 days at 720** (2026-11-18). `reach` and any
retrospective question are bounded by that, not by the uptime.

  **This makes the November comparison easy rather than hard, with one
  caveat added 2026-11-07.** Run `reach`, `config` and the frame-log archive
  again on 2026-11-30 and compare against the table above: Nov 22-30 against
  Oct 22-30 is the same days of the month, the same ~8-day length and the same
  one-hop `BEACON_VIA`. **The mast is no longer the only difference:**
  `BEACON_EVERY` went from `30:00` to `120:00` on 2026-11-07 to cut this
  station's channel footprint, so an 8-day November window holds roughly 98
  beacons where October held 394. **Only true for 11-07 to 11-14.** Commit
  `205f646` rewrote the value to `2:00:00` on 2026-11-14, which direwolf reads
  as 2 minutes, and the station has beaconed 720 a day since -- see "The
  station is beaconing every 2 minutes" above. An 8-day window after that date
  holds about 5,760 beacons, and the log no longer reaches 8 days anyway.

  **Compare the rates, never the counts.** The table above is already in rates for exactly this reason, and quartering n
  widens the 95% interval on the 77% figure from about +/-4 to +/-8 points. The
  gated-message row is unaffected, because it comes from the four-hourly
  selftest timer and gated traffic, not the beacon timer.

  **Transmit-fault detection does not depend on the beacon.**
  `igate-selftest.timer` fires every 4 hours and is the thing that catches a
  dead transmitter, so a longer beacon interval costs measurement precision
  rather than safety. Commands are in "Commands";
  the archive one-liner is in the 10-30 session.

  **The Oct 13-18 two-hop experiment is NOT in this window** -- zero two-hop
  beacons in the archived log -- so none of the figures above need correcting
  for it. The caveat still applies to **aprs.fi's monthly page**, which covers
  all of October and cannot be sliced by date; its October TX-side figures are
  inflated by five days of two-hop beacons. Prefer the table above to the
  monthly page for anything about reach.

**The whitelist, over eight days: APRS-IS offered 73,066 packets. 95 messages
reached the air and every one was addressed to a whitelisted call** — 85 to
KD3CCO-7, 7 to KD3CCO-10, 3 to KD3CCO-1. Plus 392 beacons, which is 47.8 a day
and confirms the 30-minute interval. Nothing else was transmitted.

  **95 is not operator traffic and should not be quoted as though it were.**
  Roughly 49 of it is the self-test, which fired 49 times in that window and
  transmits one message per run; 3 are acknowledgements that went up to APRS-IS
  and came back down addressed to the self-test's own sender, which matches
  `KD3CCO*` and so was legitimately re-transmitted; 7 are the same round trip
  aimed at the gateway. The balance is hand-sent phone-to-radio testing. What
  the figure measures is the *gate*, not demand on it.

  Measure it on the addressee, never on the whole line. Dire Wolf gates IS→RF
  in APRS third-party format, re-originated under this station's own callsign,
  so `KD3CCO-10` appears in every transmitted line by construction and
  `grep -v` against the whitelist can never match. A leak shows up only in the
  `::ADDRESSEE` field:

      grep -E '^\[0L\] ' "$log" | grep -oE '::[A-Z0-9-]{1,9}' | sort | uniq -c

**Reach: 483 transmissions, 194 repeats heard.** Between 141 and 194 of those
transmissions came back off a digipeater — **29% to 40%**. It is a range and not
a figure because repeats are counted as log lines: one frame repeated by two
digipeaters is two lines. Any single path element appears at most once per
frame, so the busiest one is a floor and the total is a ceiling; the beacons are
byte-identical and APRS carries no sequence number, so the log cannot narrow it.
`reach` prints both bounds. **Do not quote the ratio alone as "the fraction of
transmissions repeated"** — that is the ceiling.

  W3YA-1 123, W3TM-10 53, N3SNN-3 10, K3DNA 8 heard this station directly, and
  WO3T-1 relayed 7 on a second hop via K3DNA.

**`TX_VIA`'s documented rationale is now backwards.** It says the near
digipeater W3TM-10 hears this station far more often than the mountain-top
W3YA-1, so a second slot is what reaches the mountain. On this antenna and
position it is the reverse — W3YA-1 123 against W3TM-10 53. `WIDE1-1,WIDE2-2`
may still be the right setting, but not for that reason, and the reason has not
been re-established.

**The self-test's witness is other people's digipeaters, not a radio of ours
(2026-10-12).** The addressee here is a mobile radio, on only when the car is,
and with it off every run failed at the final step: 46 of 49 unattended runs
over the eight days, each accurate and none useful. A test that cries wolf five
times a day is how a real alarm gets missed.

Steps 1-3 were never the problem — they passed 49 times out of 49. Step 4 now
takes evidence in three tiers: an acknowledgement from `SELFTEST_TO` if one
comes, else a digipeated copy of the test frame itself, else any repeat of this
station within the last `SELFTEST_REPEAT_FRAMES` **beacons**. The fallback is
what makes it work unattended: at a 29-40% repeat rate a single test frame goes
unrepeated most of the time, so a bare "was this frame repeated" check would
fail more often than the acknowledgement test it replaced.

  **Beacons, not transmissions, and the difference is a false-alarm mode.**
  Beacons are the instrument -- fixed interval, short, repeated about a quarter
  of the time. Gated messages are what is being measured and come back far less
  often (below). Counting them as evidence dilutes it: twenty self-tests in
  forty minutes on 2026-10-13 pushed the beacons out of a
  sixteen-TRANSMISSION window and walked the repeat count down 3, 3, 2, 1. It
  bottomed out at 1, so nothing failed; at 0 the self-test would have reported
  "nothing is repeating this station" during a run where the transmitter was
  demonstrably fine.

  Beacons, not hours, because the log has no per-line timestamps and a time
  window holds a different number of beacons depending on traffic. At p = 0.40,
  P(none of 16 came back) = 0.028%, about one false alarm every three years at
  six checks a day. Verified on the Pi: PASS in 43 s with the addressee off
  (2026-10-12), and after the beacon-window fix `5 repeats heard over the last
  16 beacons / by W3YA-1(4) W3TM-10(1)` (2026-10-13).

  **A used hop is an asterisk in the PATH, which is everything before the first
  **The whitelist matches a message's addressee, not its source (2026-11-08).**
  `build_filter()` renders `WHITELIST_CALLS` as the APRS-IS `g/`
  group-message filter, and `g/` is addressee-matched. The 2026-10 loop packet
  was addressed to `KD3CCO-7`, which is on the whitelist and has to be, so
  **narrowing the whitelist to explicit SSIDs would not have stopped it** and
  the whitelist is not the control that failed. The loop check is. Two guards
  would close it, neither implemented: the returning packet's outer source was
  `KD3CCO-10` and uncorrupted, and this station never needs to retransmit a
  frame it sourced, so `FILTER IG 0 ! b/KD3CCO-10` rejects it on a field the
  bit errors did not touch; and a gated message carries one layer of
  encapsulation, so refusing two is a depth check no corrupted callsign
  defeats.

  colon.** A third-party frame's payload contains `TCPIP,KD3CCO-10*`, which a
  whole-line search cannot tell from a used hop — so the gateway's own callsign
  appeared in a list of digipeaters that had repeated it. The patterns are
  `^\[0\.N\] MYCALL>[^:]*\*[^:]*:` and extraction strips at the first colon.
  `reach` and the self-test both shipped the whole-line version; it never showed
  until gated frames were counted separately, because beacons have no decoy in
  their payload.

  Attribution must also skip routing aliases. A digipeater consuming a WIDE1-1
  hop may insert its own callsign and mark the ALIAS used, so the asterisk sits
  on `WIDE1` and the station is elsewhere in the path. Both `reach` and the
  self-test have shipped a version that printed `WIDE1` as though it were a
  station. The `floor` in `reach` is the deliberate exception: it counts every
  used path element, aliases included, because any one element appears at most
  once per frame and that makes a tighter bound.

**Gated messages are repeated far less often than beacons, and PATH LENGTH IS
NOT THE CAUSE (settled 2026-10-18).** Measured on this station over 22,587
frames of log, with beacons and messages requesting the SAME two-hop path:

| frame type | sent | repeats heard | rate |
|---|---|---|---|
| beacons (`!`) | 278 | 163 | 58% |
| gated messages (`}`) | 78 | 8 | 10% |

A 48-point gap at 10.8 standard errors. The experiment below matched the
paths so the two differ in nothing but frame type and length; the beacon
rate did not fall toward the gated rate, so **the hop count is eliminated**
and third-party format is not innocent.

  **The experiment is CLOSED and `BEACON_VIA` is back to `WIDE1-1`
  (2026-10-18).** It ran 2026-10-13 22:00 to 2026-10-18, and separately
  answered its own secondary question: two-hop beacons were repeated 131 of
  223 (58.7%) against one-hop 32 of 53 (60.4%) -- a difference of 1.6 points
  with a standard error of 7.5, which is nothing. **The second hop does not
  help beacons**, and at ~1,400 beacons a month it is a real cost to a
  shared channel.

  **But the second hop IS what delivers messages, and `TX_VIA` must stay at
  two hops.** Of the 8 gated messages repeated, 5 were carried by `WO3T-1` --
  which never hears this station directly. `reach` places it only under
  "relayed onward on a second hop", 40 times, dominated by the chain
  `K3DNA then WO3T-1` (25). The downlink that works is a second-hop
  delivery. This asymmetry -- the second hop useless for beacons and load
  bearing for messages -- is the most useful thing the experiment produced.

  **Two explanations remain and the data cannot separate them**: third-party
  filtering (digipeaters dropping `}` frames, which is a reasonable thing for
  an operator to configure, since internet-sourced frames put back on RF are
  how APRS loops form) and frame length (a gated frame is ~30% longer, and at
  1200 baud longer frames fail more). Do not write up either as the cause.

  **`W3TM-10` is not the lever it looks like.** It is this station's best
  direct listener by a distance -- 114 direct receptions -- and it repeated 0
  of 78 gated messages, which reads as filtering. **It runs about 1 watt.**
  At that power it would not deliver a message to a mobile HT several miles
  out whether it repeated one or not, so persuading its operator to carry
  third-party frames would raise the repeat count and might not move
  delivery at all. Its zero is also equally consistent with failing to
  decode the longer frames, which its power says nothing about either way.

  **What the downlink actually rests on is the direct path.** On 2026-10-17 a
  message reached `KD3CCO-7` at Rural King on Benner Pike and was
  acknowledged -- `KD3CCO-7>APY05D,WIDE1-1,WIDE2-1::SMS :ack20550`, the path
  unused, so the gateway heard the HT direct with no digipeater involved.

  **The next experiment is designed and NOT running: a long beacon on a short
  path.** Pad the `PBEACON` comment until the frame matches a gated frame's
  length, leave `BEACON_VIA = WIDE1-1`, and read it after a few days. A long
  beacon still near 58% means length is innocent and it is filtering; a long
  beacon falling toward 10% means it is length and nobody is filtering. It
  carries the same cost to the channel as the last one, so it wants the same
  `TEMPORARY, set <date>` comment and revert instruction. **Let the reverted
  one-hop beacon build a better baseline first** -- the one-hop sample is
  only 53 beacons.

  **Reading it: `reach` is fine now, per type.** The warning that applied
  while the experiment ran -- that `reach` blends one-hop and two-hop beacons
  from either side of the change into a meaningless rate -- expires once the
  log no longer spans the switch. Its per-type rows are plain ratios; the
  floor/ceiling range it prints applies to the AGGREGATE line only, and
  quoting that ratio alone as "the fraction of transmissions repeated" is
  still wrong.

      cd ~/aprs-igate
      ALL=$( { [ -f run/direwolf.log.2.gz ] && zcat run/direwolf.log.2.gz
               [ -f run/direwolf.log.1.gz ] && zcat run/direwolf.log.1.gz
               [ -f run/direwolf.log.1 ] && cat run/direwolf.log.1
               cat run/direwolf.log; } 2>/dev/null )
      R='^\[0\.[0-9]+\] KD3CCO-10>[^:]*\*[^:]*:!'
      echo "ONE-HOP beacons (before the change)"
      echo "  sent:    $(grep -cE '^\[0L\] KD3CCO-10>APDW17,WIDE1-1:!' <<<"$ALL")"
      echo "  repeats: $(grep -E "$R" <<<"$ALL" | sed 's/:.*//' | grep -vc WIDE2)"
      echo "TWO-HOP beacons (the experiment)"
      echo "  sent:    $(grep -cE '^\[0L\] KD3CCO-10>APDW17,WIDE1-1,WIDE2-2:!' <<<"$ALL")"
      echo "  repeats: $(grep -E "$R" <<<"$ALL" | sed 's/:.*//' | grep -c WIDE2)"
      echo "GATED messages (unchanged, the comparison)"
      echo "  sent:    $(grep -cE '^\[0L\] KD3CCO-10>[^:]*:\}' <<<"$ALL")"
      echo "  repeats: $(grep -cE '^\[0\.[0-9]+\] KD3CCO-10>[^:]*\*[^:]*:\}' <<<"$ALL")"

  Needs ~50 two-hop beacons to be worth computing, which is about a day; two is
  better. Reading it: the two-hop beacon rate **falling toward the gated 2%**
  means the hop count explains the gap and third-party format is innocent;
  **staying near the one-hop 23%** means filtering or frame length, and the next
  test is a long beacon on a short path to isolate length.

  Record the outcome here and revert `BEACON_VIA` either way. A negative result
  is as worth writing down as a positive one.

**Wanted later: a blacklist, starting with CX2JO-10** (noted 2026-10-14).
Nothing is to be built or configured for this yet — it is recorded so the next
session does not have to rediscover the idea, and **no setting was changed when
it was written down.** The gateway today has only a whitelist, `WHITELIST_CALLS`,
which decides what may be transmitted from APRS-IS to RF. A blacklist is the
other direction and a different mechanism: suppressing a station that is noisy
on the *receive* side, which the whitelist cannot express because it is not
about transmitting.

CX2JO-10 is the station that prompted it. It appears in third-party messages
relayed through other digipeaters — `CX2JO-10>APV209,TCPIP,N3DXC*::KC3ZLD-10:`
and the like — which arrive repeatedly and fill the monitor. Worth knowing
before designing anything: those are already dropped rather than transmitted
(Direwolf logs `Rx IGate: Do not relay with TCPIP in path`), so this is about
noise in what gets *shown and gated up*, not about a transmit hazard. Decide
deliberately whether the blacklist applies to what is gated up to APRS-IS, what
the monitor displays, or both — they are three different features and only one
of them touches the air.

**The web monitor's long-standing stall is solved** (2026-09-30). A Latin-1
degree sign in another station's APRS comment raised `UnicodeDecodeError` in a
strictly-decoded pipeline; that is a `ValueError`, so the read loop caught it
and exited *without killing the pipeline*, orphaning a `tail -f | gawk` each
time until the Pi ran out of threads. Fixed by `errors="replace"` and by
killing the process group whenever the reader stops. If something like this
recurs, note that `rc=None` means the pipeline is still running, and that
`stderr` was being discarded — which is why it took four days.

**Power and time — state as of 2026-10-12.** There is still no working UPS on
the running station. The HAT is physically on the header with its **cell
disconnected**, and `dmesg` confirms the consequence: `rtc-ds1307 1-0068: SET
TIME!` at every boot is the oscillator-stopped flag, so the clock holds nothing
across a power cut and NTP sets it on the way up. Mains loss is an instant cut;
mains return is an unattended boot.

**The power cut works, confirmed on hardware 2026-10-12 after five failures.**
The answer is the kernel's `gpio-poweroff` driver rather than anything in
userspace:

    dtoverlay=gpio-poweroff,gpiopin=18,timeout_ms=60000

in `/boot/firmware/config.txt` — not `/boot/config.txt`, which on this install
is a stub saying so. After a reboot the pin reads

    gpio-18  (GPIO18   |power_ctrl   ) out lo

and that `out lo` is the HAT armed. Check it with `sudo grep -E "gpio-18 "
/sys/kernel/debug/gpio`; the driver logs nothing to `dmesg`, so the debugfs
claim is the evidence. **An unclaimed `gpio-18` means the overlay did not
probe** and there is no point pulling the mains.

Measured: mains unplugged, the cell carried the Pi; `sudo poweroff` on battery,
and the red PWR LED went dark in **about fifteen seconds**.

**`timeout_ms` is 60000 and not 15000 for that reason.** It is how long the
driver holds GPIO18 high waiting for the cut, and the observed delay was at the
15 s ceiling. If the HAT ever takes longer — a colder or flatter cell — the
driver gives up, the kernel halts, the pin stops being driven, and BCM18's
pull-DOWN takes it low again: the HAT re-arms and never cuts, which is the
stranded-halted-on-battery failure that cost three recoveries in one afternoon.
The timeout costs nothing when power is cut before it expires, so there is no
reason to run without margin.

**`PI_UPS` is `auto | yes | no`, default `auto` (2026-12-17).** `auto` and
`yes` write the overlay and enable `igate-ups.service` together on every card;
`no` writes neither. Never one without the other: a clean shutdown with no
power cut leaves the station dark until somebody presses the HAT's button,
which is strictly worse than no UPS at all. `ups-shutdown.sh` checks for the
`gpio-poweroff` node at start and warns if it is missing.

**The HAT is detected at boot, and detection only reports.**
`igate-hardware.service` runs `ups-detect.sh` (generated by
`emit_ups_file detect`), which looks for the heartbeat on GPIO27 for 2 s and
for `/dev/rtc0`, and logs the result; `yes` warns when nothing is found, `no`
warns when a HAT is. It never turns the monitor off: the monitor already
refuses to act without the heartbeat, so it is idle on a bare Pi, and a missed
boot-time sample must not take a real HAT's clean shutdown away. Tested
against a fake `/sys` in `test_ups_detect.py`. The same detection is in
`aprs-pi-digipeter` (`digi-hardware`, where `UPS_HAT` lives on the boot
partition and is changeable without a rebuild); keep the two in step.

**The build wrote `timeout_ms=15000` until 2026-12-17**, though this file and
docs/build/pi-gate-setup.md said 60000. Fixed in `build_pi_image.sh` and `pi.conf`. The
running station's hand-added `config.txt` line is not affected by a build;
it was checked on 2026-12-17 and reads 60000.

**The running station is on `PI_UPS = yes` (2026-12-17)**, as is this
repository's `pi.conf`. `ups-detect.sh` and `igate-hardware.service` were
installed on it that day with the docs/build/pi-gate-setup.md block, and after a reboot it
logged `UPS HAT detected (heartbeat on GPIO27, DS3231 at /dev/rtc0)`, GPIO18
read `power_ctrl out lo`, and Direwolf was decoding and connected to
APRS-IS. Its runtime files (`deploy_igate.sh`, `igate.conf` and the rest)
were identical to the repository's and were not touched.

**A reboot used to empty the web page's gated-to-RF table.** `GatedToday`
reads the console log, and `run/` is a tmpfs. Since 2026-12-17 it also reads
`ARCHIVE_DIR/frames` chunks written since the start of yesterday (UTC), so
after a reboot the table is back to what the archiver saved. Frames logged
between the last archive run (19:22 local) and the reboot exist nowhere and
stay missing. Tested in `test_web_logging.py`; deployed the same day, with
the previous file kept as `igate_web.py.bak-2026-12-17` on the Pi.

**Santa trackers (updated 2026-12-22).** `santa_maps.py LOGS OUTDIR` draws
every run of SANTAE (circles), SANTAW (squares) and SANTAA (diamonds) from
the Pi's dated CSVs (`/opt/aprs-igate/logs/YYYY-MM-DD.log`; scp the days
needed, they are under 1 MB each). Add a new tracker to `TRACKERS` and
`SHAPE`. `santa_stops.py LOGS` lists parked stops: speed 0, within 50 m,
at least 30 transmissions, "sent" = 1 + sum of each gap rounded to the run's
modal interval (SANTAW 15 s, SANTAE 17 s, SANTAA 11 s). It reproduces four
of the six stops in the 12-19 update exactly and the other two within a few
transmissions at the same percentages. Both need folium; they were run in
the `mesh_geo_analysis` env. SANTAA on 12-22: 627 copies, 390 transmissions,
47% copied directly, farthest direct 17.0 km at 294 degrees.

**The four returning digipeaters (2026-12-17).** N3DXC-2, N3SNN-3, W3VO-1
and K3DNA relayed ~1,500 packets a day to this station in early November,
dropped out between 11-19 and 11-29, and came back 12-15 to 12-17 (13:26Z
12-17 for N3SNN-3 and K3DNA). KE4MHE-10 is still out. `returning_digis.py`
(numbers, three figures) and `returning_digis_maps.py` (two folium maps) feed
the blog draft `aprs-returning-digipeaters-2026-12`. Things that cost time:

- **Strip the trailing `?` from `heard`** before counting by path. Dire Wolf
  marks guessed paths that way, and without it KE4MHE-10's 12-05 count is 685
  instead of 4,007.
- **Take a station's position from its own beacon, not from objects (`;`)
  or items (`)`)**, which carry the object's position. KC3DES-10 read 110 km
  instead of 104 until that was filtered.
- **Weather is in `archive/frames/*.log.gz`, not the dated CSV**, which drops
  the weather fields. N3DXC sends `_ddd/sssgGGGtTTT...hHHbBBBBB` about every
  5 minutes; the archive is continuous from 11-09.
- **Upper-air data**: Iowa Environmental Mesonet RAOB CSV for KPIT and KIAD
  (`--fetch`). Inversion strength = warmest temperature in the lowest 2 km
  minus surface.
- **Findings**: the November path was nighttime (68% of relays 21:00 to
  06:00 EST); the return on 12-17 was daytime. Morning inversions of 5 C or
  more brought 300+ relays on 9 of 9 nights before 11-22 and 0 of 6 after
  (Fisher p = 0.0002), so inversions stopped being sufficient; surface
  weather shows no pattern; the four stayed on the air throughout (their own
  beacons arrived through other digipeaters every day). Cause unexplained.
- **Map positions**: this station at its grid-square center in this
  study's figures (the beacon used FN10cs until 2026-12-23; since then it
  beacons, and new work should use, the exact position in `igate.conf`);
  W3TM-10 to 3
  decimals, at the operator's word that he does not hide his location.

**Key login works on the running station (2026-12-17):**
`~/.ssh/id_github_20260322.pub` is in `igate`'s `authorized_keys`, and
`PI_SSH_PUBKEY` names it so a new card carries it too. sudo still asks for
the password.

**The overlay line in the running Pi's `config.txt` was added by hand and must
stay there.** `build_pi_image.sh` writes it only when building a card, into the
mounted image — it does not touch a live `/boot/firmware/config.txt`. Deleting
the hand-added line on the running station would disarm the HAT and take the
power cut away. A rebuilt card gets the line from the script, on a fresh
`config.txt`, so there is no duplicate to avoid.

**Full unattended run, 2026-10-12:** mains unplugged with nobody typing, and
the station powered itself down and the LED went dark in **1 min 14 s** — the
HAT asserting GPIO17, the 60 s ride-through, the shutdown, and the HAT's own
cut delay. Mains return boots it.

**Pending:** an **Adafruit PiRTC** (product 4282) with an **Energizer CR1220**
has been ordered to replace it. The swap is physical only — same DS3231, same
I2C address `0x68`, same `i2c-rtc` overlay — so `PI_RTC = ds3231` and everything
`build_pi_image.sh` writes stay exactly as they are. Afterwards, confirm with
`i2cdetect -y 1` showing `68` and `sudo hwclock -r` returning a sane time.

The card protections are what do the real work and are independent of all this:
`run/` on tmpfs, journal in RAM and capped, zram with no writeback file, root
mounted `data=journal`.

**The UPS service needs the `gpio-poweroff` overlay, and is safe with it
(settled 2026-10-12).** The monitor script was always correct — it detects
mains loss and shuts down cleanly, verified against real plug-pulls. What was
missing was the power cut at the end.

Without the overlay, a Pi halted by `poweroff` keeps its 5 V rail up, the HAT
goes on supplying it, and mains returning makes the HAT *charge* rather than let
the cell flatten — so the station stays halted until somebody intervenes. That
happened three times in one afternoon. **That is the failure mode to avoid, and
the overlay is what avoids it:** see "Power and time" above for the line, the
`out lo` check, and the measured timings.

Driving GPIO18 **high** does start the HAT's disconnect timer; confirmed by
doing it on battery with the Pi left running, which went dark within the minute.
But the pin must stay high and only a running Pi can hold it there. Four ways of
combining it with a shutdown failed: letting the pin go Hi-Z at power-off (what
the vendor's own script relies on), driving it high then leaving an internal
pull-up (~50k is too weak), driving it high as a real output then halting — from
the monitor loop and from a `/usr/lib/systemd/system-shutdown` hook running after
every filesystem was unmounted — and **the vendor's own `ups-gpiod.sh` run
unmodified**, which uses libgpiod rather than sysfs and failed identically.

That last one rules out this project's implementation. sysfs looked like the
culprit, because an exported pin survives process exit by design where libgpiod
releases a line when its holder dies — so their method should have handed the
line over early in shutdown while ours never let go. It does not. Do not
re-derive that theory; it was tested and it is wrong.

The reason all five failed is the polarity, not the method: see the PiShop reply
below. Every one of them tried to hold GPIO18 high through shutdown, when what
the HAT needs is to have been armed low beforehand and then released. The momentary button was
also ruled out — their script was run again with the button toggled and failed
identically, and the HAT has been fully de-powered, cell disconnected, several
times between attempts with no change in behavior. Five attempts in total.

**PiShop support replied on 2026-10-06 (Martin), and the mechanism is the
opposite way round from what all five attempts assumed.** His words: *"check
that GPIO pin goes LOW once the Pi/script starts — the hat needs this to get in
the proper mode"*, and *"once GPIO18 goes back high, the UPS hat waits a moment
before cutting out power to the Pi's GPIO power pins. The delay is normal."*

So the HAT **arms while GPIO18 is held LOW** and cuts power a short delay after
the pin goes **HIGH** — measured here at about fourteen seconds, and **the pin
must still be high when that delay expires.**

**The arming was never what failed.** This project's sysfs monitor held GPIO18
low throughout normal running, which is the state the board waits for. What none
of the five attempts could do is hold the pin high for those fourteen seconds,
because each depended on something in userspace that the halt had already
killed. The pad is released, BCM18's default pull-DOWN takes the line low, the
board reads a live Pi and cancels — which is also why letting it go Hi-Z failed,
including in the vendor's own script.

Do not record this as a polarity mistake. It is a **duration** mistake: the
signal is a state that has to be sustained across the halt, not an edge to hit
at the right moment, and no userspace holder can sustain it by construction.

That is what `gpio-poweroff` fixes: a kernel driver holds GPIO18 low from boot,
arming the HAT, asserts it high as the final act of the power-off path after
every filesystem is unmounted, and **keeps driving it** for `timeout_ms`.
Nothing in userspace has to survive. Martin also noted the RTC half of the vendor guide is
out of date and pointed at Adafruit's DS3231 instructions instead.

He assumed Trixie and Step 1 option A of the newer guide
(pishop.us/raspberry-pi-ups-hat-guide/); this Pi runs Bullseye and used the
GitHub `ups-gpiod.sh`, which may matter.

**Untested.** Nothing above has been on hardware. The cell is disconnected and
has to be reconnected before any of it can be tried.

**If a Pi is ever stranded halted-on-battery, press the HAT's momentary button.**
It cuts the output immediately; plug mains back in and the Pi boots. Far easier
than unplugging the cell, which is how the first several recoveries were done.

Also note mains reaches the Pi's own micro-USB jack and only gets to the HAT
through the GPIO header, so the HAT never had to "restore" anything; and the
pull registers are write-only on a BCM2837, so none of these pin states can be
verified by reading them back. The only instrument is the red PWR LED.

**Mobile delivery, tested 2026-10-12 — in the footprint, not beyond it.** Phone
to radio and radio to phone, from a vehicle, at the corner of Atherton and
College Ave, the South Atherton Sheetz, and South Hills Business School. Four
messages acknowledged, both directions confirmed.

Every frame the gateway heard from KD3CCO-7 arrived **three times** by three
routes — direct, via W3YA-1, and via W3YA-1 then WO3T-1 — and **the direct copy
carried no asterisk in its path**, which is what settles it: the gateway and the
mobile hear each other without help at those distances (3-4 mi, the same range
as W3TM-10 and W3SWL-2). So this does not test the one thing still untested.

**Still untested:** delivery to a handheld genuinely outside the gateway's own
footprint — somewhere it cannot hear the radio directly. The same logs show a
two-hop return path exists (W3YA-1 then WO3T-1), so there is a plausible route
for it when it is tried.

**One message failed, and not for the reason it looked like.** Message 19905 was
transmitted three times — the SMS gateway retried, and this station relayed each
retry, all three confirmed on the air with `[0L]`. No acknowledgement came. It
is tempting to read that as a coverage hole, and the log says otherwise: the
gateway heard **nothing at all** from KD3CCO-7 between the frame before those
attempts and the frame after. Radio off, indoors, or in a dead spot. The
transmissions were fine.

  The check that distinguishes the two is whether `KD3CCO-7>` frames appear in
  the log either side of the failure or only outside it. A delivery failure with
  the radio demonstrably on the air is a coverage finding; one with silence
  around it is not evidence about the gateway at all. Evidence preserved at
  `~/evidence/mobile-2026-10-12.txt` on the Pi, because `run/` is tmpfs.

## What to do next (written 2026-10-15)

In rough order of what is blocking what.

**1. ~~Read the `BEACON_VIA` experiment and revert it.~~ DONE 2026-10-18.**
The experiment ran 2026-10-13 22:22 to 2026-10-18 15:56, `BEACON_VIA` is back
to `WIDE1-1`, and the result is written up under "Where it stands": the hop
count is eliminated, the second hop does not help beacons, and `TX_VIA` must
stay at two hops because the second hop is what delivers messages. The
original text follows for the reasoning only.

**1a. (closed) Read the `BEACON_VIA` experiment and revert it.** Written
2026-10-15 while it was still running; kept for the reasoning. It was the only
thing on the station deliberately not in its normal configuration, and it had
been that way since 2026-10-13 22:00 EDT — long enough. `BEACON_VIA` is
`WIDE1-1,WIDE2-2` in `igate.conf`; the question is whether the two-hop beacon
repeat rate falls toward the gated 2% (so hop count explains the gap and
third-party format is innocent) or stays near the one-hop 23% (so it is
filtering or frame length, and the next test is a long beacon on a short path).

  **Do not read it with plain `reach`.** It counts all beacons together and the
  window now holds both one-hop and two-hop ones, so the blended figure answers
  nothing. The split readout is recorded under "Commands" above.

  **Put `BEACON_VIA` back to `WIDE1-1` either way**, and write the outcome into
  "Where it stands" — a negative result is worth as much as a positive one and
  costs the same to record. At ~1,400 beacons a month this is not a setting to
  leave on an experiment.

**1b. DONE 2026-11-15: the erected mast height is twenty-seven feet**, by tape
measure on the pole. This was the longest-standing open item in this file,
raised 2026-11-01 and carried through two joint failures and a rebuild. The
figure it replaces is "about twenty-eight", a segment-count assumption from
10-30. Consequences: the two-ray gain over the fifteen-foot baseline is
**+5.1 dB**, not +5.4, and the radio horizon runs 5.5 to about 7.4 miles. No
conclusion changes direction. Every article and note written before 2026-11-15
says 28; the five published iGate articles were corrected in place.

  **The takedown happened on 2026-11-13 and this did not get done.** The pole
  came down, the collars were fitted and the mast went back up
  (`docs/station/OPERATIONS.md`), but the segments were not counted, the erected height was
  not written down and no witness marks were painted. So the erected height is
  still an estimate and still load-bearing, and all of this needs another
  takedown. When that happens: count the segments, write the erected height
  down, and put a paint or tape **witness mark** on each section at the
  rim of the one below it. **Not joint diameters.** The per-joint diameter table
  was deleted on 2026-11-13 because the pads are wrapped on the mast rather than
  cut to a measurement; do not reinstate measuring the joints as a task.
  **The segment count is counted, not derived.** The pole ships with seventeen
  segments, the three thinnest are not in it, fourteen go up, and fourteen
  segments meet at thirteen joints, which is why there are thirteen collars.
  Drafts that described the thin top segments as "left unclamped" were wrong:
  they are out of the pole. Nothing here was interpolated from the taper. The witness mark is the cheapest item on that list
  and the one that would have caught both failures days early, by turning "has
  a joint crept?" into a question answerable from the ground. **Also check the 2026-11-01 journal for a failed `igate-selftest` between
14:30 and 14:45 UTC** -- the journal is persistent, and a failure in that
window is the radio-off period, not a fault.

**2. The open coverage question, unchanged.** Whether a message gated by this
station reaches a handheld genuinely outside its own footprint is still
untested. The four mobile locations on 2026-10-12 were all 3–4 mi out with
direct copies in the log, so they measured the radio and not the digipeaters.
What is needed is a location where `KD3CCO-7>` frames do NOT appear direct in
the gateway's log, with a message sent to it and the result noted. Until then
the honest claim is the 29–40% repeat rate, which is about beacons.

**3. A blacklist, if it still seems worth it.** Recorded above under "Wanted
later" with the three different features it could mean. Nothing to build yet.

**4. Rebuild `slides/igate-talk.pdf`.** The markdown is one edit ahead of the
PDF — the whitelist statistics slide was updated and the PDF was not. Build
instructions are in `slides/README.md`.

**5. A UPS cell, when one is ordered.** The power-cut path is confirmed working
on hardware (2026-10-12) with the `gpio-poweroff` overlay, but the HAT's cell
is still disconnected, so the running station has no UPS and no clock across a
power cut. Nothing to debug — the fix is a battery.

**Not a bug, and do not go looking for one:** "the web monitor is down" on
2026-10-14 was Android withholding the browser's local-network permission. The
service, the port, the page, the status endpoint and the event stream were all
healthy. The gotcha and the one-command server-side check are above.

## How I work — standing preferences

These are the same in every repository of mine. They are restated in each one
so that any assistant reads them, not only the one configured on my machine.

**Git is mine.** Never run `git commit` or `git push`, in any repository, for
any reason. Reading history is encouraged — `log`, `diff`, `status`, `show` —
and so is telling me when a good commit point has been reached, or drafting a
commit message for me to use. Finish the work, leave it uncommitted, and say
what changed and where.

**Hardware is mine.** Do not build SD-card images, `rsync` to a device, open an
`ssh` session to one, or run anything on a Raspberry Pi or the cyberdeck unless
I ask in that message. Hand me the exact commands to copy and paste — one block
per step, in order — say what each should print, and stop. I will run them and
paste the output back. Local work in the repository needs no such restraint.

**Writing.** No British spellings; US throughout. Design documents are
declarative: no hero's-journey narrative, no second-person "you", and never
state something as fact and then refute it a few lines later. For an article
already published, ask whether I want a dated update section or an in-place
rewrite. A dated update is the better default, because the wrong turns are part
of why a piece is worth reading, but it is my call rather than a rule. Do not repeat
a warning I have already acknowledged.

**Images.** Look at any photograph or screenshot before adding it to an
article, a slide deck, or a repository. Phone numbers show up in radio screens
and log captures, coordinates show up in beacon lines and station pages, and
backgrounds show rooms. Say what you found and redact it rather than guess.

**Destructive commands.** `/dev/sdX` stays a placeholder in any flashing or
disk-writing instructions. Never substitute a real device node.

**Amateur radio.** Test traffic uses my own callsign and its SSIDs — never
another operator's call, unless I explicitly ask for one.

**Working style.** I start fresh sessions often rather than carrying one for
weeks, so assume no memory of previous conversations. Everything you need
should be in this file or in the documents it points at.

**Keeping this file true is part of the work.** Anything dated here records
what was true on that date, not what is true now — check it against the
repository before relying on it, and correct it when it is wrong. When a
session has changed how the project works, turned up a gotcha worth the next
session not rediscovering, or outdated something in a "where it stands"
section, propose the edit to this file before the session ends. Do not wait to
be asked, and do not save it for a tidy-up later: the next session starts cold,
and this file is most of what it gets.
