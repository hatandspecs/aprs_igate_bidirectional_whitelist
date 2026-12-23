# Monitoring and the web monitor

The JSON status, annotated live output, and the read-only web page on the LAN.

## Monitoring

### The web monitor's JSON, without the browser

The web monitor serves two endpoints besides the page, and both are read-only
GETs that answer from off the machine. `/api/status` is the useful one for
scripting and for a cold session:

```
curl -s http://aprs-igate.local:8080/api/status | python3 -m json.tool
```

It returns `running`, a `detail` line carrying the Direwolf pid, the resolved
IS-side `filter`, the whole effective `settings` block with every "not used
because" spelled out, a `logging` block, a `today` block, and a `live` block.

`logging` holds today's and yesterday's file state, the archive chunk state,
the timer's state and last and next fire, a `window` aggregate over the last
seven days, and the last eight rows of the daily summary CSV **with its
header**, which is the authoritative definition of those columns:

| Column | Meaning |
|---|---|
| `rx_packets` | Frames received on RF that UTC day |
| `rx_direct` | Of those, copied with no digipeater hop |
| `rx_stations` | Distinct source callsigns heard, any path, **including MYCALL** |
| `rx_stations_direct` | Distinct source callsigns copied directly |
| `day_frames` | `^[0` frames that UTC day: the same definition `reach` uses |
| `day_rx_frames` / `day_tx_frames` | That day's receive / transmit split |
| `day_beacons` / `day_beacon_repeats` | Own beacons sent / heard back after a digipeater, that day |
| `day_gated_up` | Frames gated TO APRS-IS that day, keepalives excluded |
| `day_gated_down` | Frames gated FROM APRS-IS to RF that day |
| `day_is_offered` | Frames APRS-IS sent this gateway that day, before filtering |
| `day_undated` | Log lines with no timestamp to place them. Not zero traffic: traffic that could not be dated |
| `day_partial` | 1 when the console log did not span the whole UTC day. The `day_*` counts are then an undercount and the `rx_*` ones are not |
| `rx_own` | Own call as a source: beacons returning off the air |
| `rx_stations_win` | Distinct stations over the seven-day window, a **union**, excluding MYCALL |
| `rx_stations_new` | Stations on that day absent from the rest of the window |
| `win_*` | Counted over the Direwolf text log's rolling window, **not** the UTC day, and that window is not a fixed span: 8 days at 48 beacons a day, 3.2 days at 720. Superseded by the `day_*` columns, still written so the historical series does not break, and rendered nowhere since 2026-11-18 |
| `chunks_saved` | Archive chunks written that day |

**An empty field means not measured and must never be read as a zero.** Rows
written before a column existed are short — the file went from 11 columns to
25 on 2026-11-17 — and the archiver leaves the missing fields empty rather
than padding them with zeros, which would claim the traffic was counted and
was nil. Read this file by column NAME, never by index.

`rx_stations` is the count inflated by third-party traffic arriving on RF --
see AGENTS.md -- and it also counts this station itself, because its own
beacons come back off the air after a digipeater repeats them. The
`rx_stations_win` and `rx_stations_new` columns exclude MYCALL; `rx_stations`
was left alone because months of history sit behind it.

`today` is an incremental read of today's dated CSV: `packets`, `direct`,
`own`, `stations` and `stations_direct` so far this UTC day. `live` is the
monitor feed's own counters since the service started, with `since` as a Unix
time — not a day, and reset by a restart. `/events` is the live
server-sent-event feed the page consumes.

`http://aprs-igate.local:8080/` is the stable name. The Pi answered at
`http://192.168.68.66:8080/` on 2026-11-06, but that is DHCP and will move.

### Annotated live output

`./deploy_igate.sh monitor` is the one to use. It annotates Direwolf's output
into plain language, and shows Direwolf's decode of each frame indented beneath:

```
17:23:49  RF RX      AA3BR>SYRV6V,N3KTX-1,WIDE1,W3YA-1,WIDE2*:`h@dl#GYY`"5+}_0
17:23:49  RF->IS UP  AA3BR>SYRV6V,...,qAR,KD3CCO-10:`h@dl#GYY`"5+}_0
                       MIC-E, Yaesu/Standard*, Yaesu FT3D, Off Duty
                       N 39 26.6600, W 076 36.7200, 0 km/h, course 343, alt 111 m
17:24:02  IS GATED   SMS>APOSMS,TCPIP*,qAC,WA7BF::KD3CCO-7 :@4848324995 hello{99
17:24:11  IS DROP    QRX>APQRX,TCPIP*,qAC::KC3WRY-14:not whitelisted{1
```

| Label | Meaning |
|---|---|
| `RF RX` | Heard on the air and decoded |
| `RF->IS UP` | Heard on RF and gated **up** to APRS-IS by this station |
| `IS GATED` | Came from APRS-IS, matched the whitelist, **was transmitted** |
| `IS DROP` | Came from APRS-IS, did **not** match the whitelist, dropped |
| `TX LOCAL` | Transmitted by this station (beacon or injected packet) |
| `IS SERVER` | APRS-IS server chatter |
| `WARN` / `INFO` | Problems and connection state |

Indented gray lines are Direwolf's decode — packet type, position, radio model,
comment text. `./deploy_igate.sh monitor raw` hides them if you want it terse.

**Why this exists:** Direwolf's raw log prints `[ig>tx]` when a packet *arrives
from APRS-IS* — before the whitelist runs — not when it transmits. The line that
means *actually transmitted* is `[0L]`. Reading `[ig>tx]` as "transmitted" makes
a correctly-working whitelist look broken. `monitor` pairs the two and reports
the real outcome. If you use raw `logs` instead, remember: **an `[ig>tx]` with
no following `[0L]` was dropped, not sent.**

`RF->IS UP` only appears because `entrypoint.sh` runs Direwolf with `-d i`.
Without that flag the entire uplink direction is invisible in the log — note it
is `-d i`, not `-d g`, which is the unrelated GPS debug option.

`IS GATED` and `IS DROP` are decided by pairing each `[ig>tx]` with the `[0L]`
that transmits it. Direwolf accepts packets from APRS-IS as they arrive but
transmits under `IGTXLIMIT`, so those lines interleave rather than alternate —
`monitor` matches them on the packet payload, not on position. A drop is only
knowable by the *absence* of a transmission, so `IS DROP` is reported about 15
seconds after the packet arrived. That delay is deliberate: report it sooner and
a packet merely waiting in the transmit queue gets labeled as dropped.

`monitor` requires **gawk** — it uses `strftime()`, which mawk (the default
`awk` on Debian-family systems) does not have. Bare-metal installs pull it in;
if it is missing, `monitor` says so rather than showing an empty screen.

`./deploy_igate.sh status` also writes `run/status.html` — a static page showing
state, whitelist, and resolved filter. Open with `xdg-open run/status.html`.

## Web monitor (LAN)

`igate_web.py` serves one page on the local network showing live packet flow,
the resolved whitelist, and the state of the dated log and the daily archive.
Python standard library only — nothing to install.

```
http://aprs-igate.local:8080/        # or http://<pi-ip>:8080/
```

Use the IP address from Android — its browsers have no mDNS resolver, so
`.local` does not resolve there. macOS, iOS and most Linux desktops are fine.

It works in **both deployment modes**, because it asks `deploy_igate.sh` rather
than inspecting the gateway itself: `monitor` for the packet stream and
`is-running` for liveness, each of which already knows whether it is looking at a
container or at pidfiles.

### The traffic panel

The panel that is open by default, **Traffic**, answers how much the station
is doing. It has four parts, and they come from three different sources with
three different guarantees, which the panel states rather than blends.

**Live counters**, the chip row at the top. These increment off the same
annotated event feed the packet log below shows: `heard`, `gated to APRS-IS`,
`gated to RF`, `not whitelisted` and `own tx`. **The labels match the tile
labels below them on purpose**, because the live chip and the tile read the
same metric over different spans, and until 2026-11-18 the two wore different
words and were reported as the monitor miscounting.

  The row leads with its own span as a duration, `24.7 h since the monitor
  restarted`, and the chip's tooltip names the restart time and the tiles'
  window. It used to end with a trailing `live since 20:32`, a wall clock that
  gave no duration and did not look like it governed the five counters to its
  left. These counters reset when the service restarts and begin wherever
  `tail -F` was when the feed attached. **They are not a day.** The per-day
  numbers come from the archive.

  A restart used to be worse than a reset. `tail -F` with no `-n` starts at
  the last ten lines and `docker logs -f --tail 30` at the last thirty, so
  every pipeline restart replays frames that have already been counted and
  shown. The first forty lines after a restart are checked against recently
  published events and dropped if they match. Measured against five forced
  restarts replaying six frames each, the counters stay at six rather than
  reaching thirty.

**Four stat tiles** with a seven-day sparkline each: packets heard, stations
heard, packets gated to APRS-IS, packets gated to RF. The bars are one day
each, oldest at the left, the newest at full strength. Under each tile is the
window it covers and, in amber when it matters, how much of that window was
actually measured.

  **Stations heard is a union, not a sum.** Seven days of about 300 stations
  is not 2,100 distinct stations, because most of them are heard on more than
  one day, and the sum cannot be corrected afterwards without the callsigns.
  `igate-archive.sh` computes the union over the window from the dated logs
  and writes it as `rx_stations_win`; the panel reads that number and adds
  nothing up. The bars below it are per-day counts, so the headline figure is
  deliberately smaller than the bars appear to total.

  **A day that was not measured is never drawn as a bar.** `run/` is a tmpfs,
  so a reboot erases the console log and that day's gated counts are an
  undercount — while the heard counts, which come from the card, are intact
  for the same day. Those days are flagged `day_partial` by the archiver,
  drawn as a hairline stub at the baseline, and counted in the tile's "6 of 7
  days measured". Drawn to scale a reboot would read as a quiet day, which is
  the most misleading thing this panel could do.

**A gated-to-RF table** lists what was sent from APRS-IS onto the air today
and yesterday (UTC), by addressee and source, with a count and the last time
each was sent. It is built from the console log in `run/`, and since
2026-12-17 also from the archived chunks in `ARCHIVE_DIR/frames`, so it comes
back after a reboot. Anything gated between the last archive run and the
reboot is missing from it, for the same reason the tiles mark that day
partial.

**A per-day table** of the columns that are exact for the day they sit beside.
A day in the window with no summary row at all is printed with its date and
`no summary row`, rather than left out of a date sequence nobody reads
closely.

**Today so far**, and the caveats, as text under the tiles. Today's packet and
station counts come from an incremental read of the dated CSV: the panel
remembers a byte offset and reads only what has been appended since the last
poll, so a day costs one pass however often the page is refreshed, and distinct
stations become possible at all. That also retires the old 2 MB row-count
cliff, which used to make the count vanish partway through the busiest days.

### The logging panel

**Logging and archive** is now health only: whether today's dated log is
filling, when the archive timer last fired and when it fires next, how many
chunks are held, how many chunks were captured on the newest day, and the
rolling-window snapshot. The line beside the title carries the headline
unopened — `· 14 kB today`, or `· no log today`, or `· stale 3 h ago`.

**The `win_*` columns are not rendered at all, since 2026-11-18.** They count
the whole console log rather than the day in the row, and how long that is
depends on how fast the log fills: 8 days at 48 beacons a day, and a measured
3.2 days at 720. `win_gated` read 316 on the 2026-11-17 row and 28 on
2026-11-18 while the underlying rate held steady at 6 a day, which is what a
rolling count over a window that moves on its own looks like. Until 2026-11-17
they were rendered in the dated table with the prefix stripped, so
`win_beacons` sat under a column headed `beacons` beside a date; from
2026-11-17 to 11-18 they had their own heading; now the exact per-day
equivalents in the `day_*` columns are the only traffic figures the panel
shows.

**The archive timer tells "not installed" from "inactive".** `systemctl show`
on a unit that does not exist prints `ActiveState=inactive` and exits 0, so
without `LoadState` a timer that was never installed — every Docker
deployment — reported as installed and stopped. Those want opposite actions.

**It is bounded on purpose.** This page has been brought down before by work
that was cheap when it was written and grew with the data, so: the dated CSV is
line-counted only below 2 MB and reported by size above that, today's traffic
is read incrementally from a remembered offset, the summary is read from the
end of the file in a fixed 16 KB, the archive directory is walked with
`scandir` and a hard stop, and each collection is cached on its own TTL.
Against a deliberately oversized station — a 40 MB daily log, three years of
summary rows, four thousand chunks — it collects in 0.03 s and produces about
3 KB of JSON. `test_web_logging.py` asserts all of that.

The one highlighted field is `chunks captured` when it exceeds one:
one captured chunk a day is routine, two means the log rotated twice between
runs, and at two generations kept a third rotation inside a day loses one. That
is the number to raise the timer frequency on. The rotated-generation count is
shown but **not** highlighted — `logrotate` keeps two permanently, so a warning
there would be lit every day and read by nobody.

**On the Pi (bare-metal)** it runs as `igate-web.service`, enabled by
`PI_WEB_MONITOR` in `pi.conf`. That unit restarts it on failure and caps its
memory. The Pi's `igate.local.conf` sets `WEB_MONITOR = no`, so `deploy_igate.sh`
never starts a second copy on the same port.

**On a laptop in Docker mode** (or any bare-metal host without that unit),
`./deploy_igate.sh up` starts it and `down` stops it. `WEB_MONITOR = yes` in
`igate.conf` turns this on. `up` prints both addresses:

```
Web monitor: http://localhost:8080/ on this machine, http://192.168.68.67:8080/ from the LAN
```

It runs on the **host**, not in the container. It shells out to `deploy_igate.sh`,
which shells out to `docker`, and the only way to let a container do that is to
hand it the Docker socket — root on the host, given to the one process that
listens on the network. It is excluded from the image by `.dockerignore` for the
same reason. Its output goes to `run/igate-web.log`, and `status` reports whether
it is up.

**After a reboot, run `up` again.** Docker restarts the container by itself, but
nothing restarts a process on the host. With the gateway already running, `up`
starts only the monitor and leaves the radio alone.

| Setting | Default | Where | Does |
|---|---|---|---|
| `WEB_MONITOR` | `yes` in `igate.conf` (`no` if unset) | `igate.conf`, or `igate.local.conf` for one machine | Whether `up` starts it |
| `WEB_PORT` | `8080` | either | Its port |
| `WEB_BIND` | `0.0.0.0` | `igate.local.conf` | `127.0.0.1` keeps it on this machine only — worth it on a laptop that joins other networks |

If `up` reports the port is taken, something else holds it — often an
`igate_web.py` started by hand. Stop that, or set `WEB_PORT` in
`igate.local.conf`. The gateway is unaffected either way; a monitor that fails to
start is reported, not fatal.

If a phone can't reach it, the host firewall may be blocking the port. Fedora
Workstation's default zone allows ports 1025–65535. On other setups, check
with `sudo firewall-cmd --list-all` or `sudo ufw status`.

It shows the same annotated `RF RX` / `RF->IS UP` / `IS GATED` / `IS DROP` flow as
`monitor`, color-coded, with Direwolf's decode indented beneath each frame, plus
a panel with the callsign, whitelist, resolved filter, beacon and transmit path.
Responsive — it is meant to be usable on a phone.

**It is read-only by construction, not by permission check.** There is no POST
handler and no code path that can edit the whitelist, restart the gateway, or
serve the raw log. Three specific decisions:

- **It streams `deploy_igate.sh monitor` as a subprocess** rather than
  reimplementing the annotation. The `[ig>tx]`/`[0L]` pairing that distinguishes
  gated from dropped has been wrong twice; one implementation is enough.
- **That also inherits the passcode redaction.** Serving `run/direwolf.log`
  directly would publish your APRS-IS passcode to everyone on the network.
  `IGLOGIN_PASSCODE` is dropped from the status endpoint entirely.
- **One subprocess, fanned out.** Five open browsers do not mean five
  `tail -f | gawk` pipelines on a single-board computer. Viewers are capped at 8.

**It is unauthenticated, so it is for a trusted LAN only.** Editing the whitelist
stays on SSH deliberately: the whitelist is the only thing between APRS-IS and
your transmitter, and an unauthenticated page that could change it is the same
exposure as the KISS port this project closes by default. If you want it reachable
away from home, a VPN (WireGuard or Tailscale) makes a remote device look local
and needs no change to the page — that is much safer than forwarding a port to a
hand-written HTTP server.

### When the page will not load at all

The monitor serves **plain HTTP on a private address**, because it is an
unauthenticated read-only page for a LAN. Several things on the client break
that, and every one of them looks exactly like a dead service.

**The browser needs permission to reach the local network.** This is the one
that actually happened here, on an Android phone, and it is the first thing to
check on any phone. Recent Android gates an app's access to local network
devices behind its own permission, separate from internet access — so the
browser loads anything on the public internet while every request to a LAN
address fails. Granting the browser that permission is the whole fix; the
gateway and the monitor are untouched and were never at fault. It lives under
Settings → Apps → the browser → Permissions, and the browser may also prompt
for it in the page.

Three more, in the order worth trying:

- **`.local` may not resolve on a phone.** Android has no general-purpose mDNS
  resolver, so `aprs-igate.local` can fail there while resolving perfectly from
  a Linux or macOS browser on the same network. Use the Pi's IP address from a
  phone — `http://<pi-address>:8080/` — and reserve that address in the router's
  DHCP so it does not move. Android's *Private DNS* setting breaks local names
  the same way when it is on.
- **Automatic HTTPS upgrade.** Firefox's *HTTPS-Only Mode* and Chrome's *Always
  use secure connections* rewrite `http://` to `https://`. There is no TLS
  listener and no certificate, so the request fails with no clue why. Turn the
  setting off, or add an exception for the host.
- **A URL with no scheme.** `aprs-igate.local:8080` typed into an address bar is
  treated as a search query by both browsers. Type `http://aprs-igate.local:8080/`
  in full.

Localize it before chasing it, because the failure is almost never the gateway.
On the Pi:

```
curl -sS -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:8080/
```

Then the same from the machine with the browser, substituting the Pi's address or
`<host>.local`. `HTTP 200` from both means the server, the network path and name
resolution are all fine and the problem is in the browser. Test from the device
that is actually failing: a laptop answering 200 by name proves nothing about a
phone, which resolves `.local` differently or not at all. A 500 from the Pi
names its own fault — `web/index.html is missing` is the only one `/` can report.
Nothing on `/`, `/api/status` or `/events` is logged per request, so a journal
with nothing but the startup lines in it is not evidence that requests are
arriving.

### When the page stops updating

The feed can stall while the gateway is perfectly healthy: `monitor` is a
`tail -F | gawk` pipeline, and the server's reader blocks on it with no timeout,
so a pipeline that stays alive while producing nothing freezes the page. The
monitor watches for exactly that — the packet log still growing while the pipeline
says nothing for ten minutes — and restarts the feed, announcing it in the page.
Silence on its own is never the trigger, because a quiet band looks identical from
the browser and the log stops growing too. `IGATE_STALL_SECONDS` changes the ten
minutes; `sudo systemctl restart igate-web` on the Pi restarts the feed by hand
without touching the gateway.
