# Configuration

The configuration layers, the whitelist, radio profiles, the beacon, the passcode and audio levels.

## Configuration

Every configuration file is plain `key = value`, with `#` comments. There are
several, layered, because they describe different things: the **station** is the
same wherever it runs, a **radio** is the same whichever machine drives it, and a
**machine** is only ever itself.

### Configuration layers

Settings are resolved from these layers, lowest priority first. Each layer
overrides only the keys it actually sets and leaves everything else alone:

| # | File | Describes | Committed | May set |
|---|---|---|---|---|
| 1 | `radios/<RADIO>.conf` | how to drive one radio | yes | hardware keys only |
| 2 | `igate.conf` | the station | yes | any key |
| 3 | `igate.local.conf` | this machine | **no** — gitignored | `DEPLOY_MODE`, `RADIO`, `WEB_MONITOR`, `WEB_PORT`, `WEB_BIND`, `DEVICE_WAIT`, hardware keys only |
| 4 | `igate.secrets` | the APRS-IS passcode | **no** — gitignored | `IGLOGIN_PASSCODE` only |
| 5 | environment | one invocation | — | `IGATE_MODE`, `IGATE_PASSCODE` |

**Hardware keys** are the ones a radio profile may set: `CAT`, `PTT_METHOD`,
`RIG_MODEL`, `CAT_DEVICE`, `CAT_BAUD`, `PTT_DEVICE`, `PTT_TYPE`, `CM108_DEVICE`,
`CM108_GPIO`, `ACHANNELS`,
`ADEVICE`, `MIXER_TX_CONTROL`, `MIXER_RX_CONTROL`, `MIXER_AGC_CONTROL`,
`TX_AUDIO_LEVEL`, `RX_AUDIO_LEVEL`, `DISABLE_AGC`, `RADIO_SET_ON_UP`,
`RADIO_FREQ`, `RADIO_MODE`, `RADIO_PASSBAND`.

**Transmit policy can only come from `igate.conf`.** The whitelist, beacon,
callsign, APRS-IS login and transmit path are on neither restricted list. A radio
profile or `igate.local.conf` that sets one is refused by `config` and `up`, with
the offending keys named — so which radio or which machine runs the gateway can
never change what it transmits. The lists are allowlists, not denylists, so a
setting added to the project later is protected by default. `igate.secrets` is
held to its one key for the same reason: it is gitignored, and anything else in
it would be an override nobody reviewing the repository could see. Stray keys
there are ignored and reported.

#### Which layer for which change

| Situation | Put it in |
|---|---|
| Whitelist, beacon, callsign, APRS-IS login, transmit path | `igate.conf` |
| The station's radio, on every machine | `igate.conf`: `RADIO` |
| One machine has a different radio attached | that machine's `igate.local.conf`: `RADIO` |
| A value true of a radio wherever it's used — a calibrated audio level | `radios/<name>.conf` |
| A value that differs on one machine — a device path | that machine's `igate.local.conf` |
| A workstation running the container | nothing — `docker` is the default |
| A Raspberry Pi | `igate.local.conf`: `DEPLOY_MODE = bare-metal` and `WEB_MONITOR = no` (the image builder writes both) |
| Web monitor on another port, or kept off the network, on one machine | that machine's `igate.local.conf`: `WEB_PORT`, `WEB_BIND = 127.0.0.1` |
| A single run in the other mode | `IGATE_MODE=bare-metal ./deploy_igate.sh up` |
| The APRS-IS passcode | `igate.secrets`, or `IGATE_PASSCODE` |

A config file named on the command line — `./deploy_igate.sh up igate.test.conf` —
**replaces layer 2 only**. The radio profile beneath it and this machine's
`igate.local.conf` above it still apply, which is why the test config says nothing
about mode yet runs bare-metal on the Pi.

A hardware key *can* also be set in `igate.conf`, where it overrides the profile on
every machine. That is how a config written before profiles existed still works:
with no `RADIO` line, every hardware key is read from `igate.conf` itself, and it
renders and starts exactly as it always did.

#### Seeing what came from where

`./deploy_igate.sh config` ends by listing every layer, the keys each one supplied,
and the full chain for any key more than one layer set — for instance
`ADEVICE  radios/ftx1.conf -> igate.local.conf`. Run it after changing anything.

#### When a layer is wrong

A missing profile, a mistyped `RADIO`, or a forbidden key makes `config` and `up`
refuse, naming the file and the keys. Commands that don't need the radio carry on
working, and **`down` always works**: it stops a running bare-metal gateway even
when the mode resolves to `docker`, as it would on a Pi whose `igate.local.conf`
had gone missing. A misconfiguration can stop the gateway starting; it cannot leave
a transmitter running that the script can't stop.

### Station settings

In `igate.conf`:

```
MYCALL = KD3CCO-10                 # this station's callsign
WHITELIST_CALLS = KD3CCO*          # comma-separated; * covers all SSIDs
RADIO = ftx1                       # the profile in radios/
IGLOGIN_CALL = KD3CCO              # APRS-IS login (base call, no SSID)
```

### Editing the whitelist

`WHITELIST_CALLS` in `igate.conf`, comma-separated. A trailing `*` covers every
SSID of a call; without one, only that exact station matches:

```
WHITELIST_CALLS = KD3CCO*, W3XYZ*, N0CALL-9
```

Only APRS *messages* addressed to these are ever transmitted — never their
positions or anything else. A `*` anywhere but the end makes Direwolf reject the
filter, which fails closed: the gateway then transmits nothing rather than too
much.

Check what it compiles to before applying it:

```bash
./deploy_igate.sh config           # look at the "Resolved Direwolf FILTER:" line
```

Then apply it where the gateway runs. The configuration is re-read on every
start, so a restart is all it takes, and a restart re-sends the beacon about a
minute later.

| Gateway | Apply the change |
|---|---|
| This laptop (docker) | `./deploy_igate.sh restart` — recreates the container and restarts the web monitor |
| A pi-gate | Edit it on the Pi over SSH, or edit here and push the file to the Pi — below |

**On a pi-gate** there are two ways, both in PI-SETUP.md,
"[Editing the whitelist](../build/pi-gate-setup.md#editing-the-whitelist)":

- **Edit the Pi's own copy over SSH.** The whitelist is then that Pi's alone and
  the repository is untouched:

  ```bash
  ssh igate@aprs-igate.local
  cd aprs-igate && nano igate.conf
  ./deploy_igate.sh config | grep -E 'WHITELIST_CALLS|FILTER'
  sudo systemctl restart aprs-igate
  ```

  A card built later installs the repository's `igate.conf`, so re-apply the
  change after rebuilding.

- **Edit here and push the file**, so the repository and the Pi stay identical and
  future cards carry the same list:

  ```bash
  scp igate.conf igate@aprs-igate.local:aprs-igate/igate.conf
  ssh -t igate@aprs-igate.local 'cd aprs-igate && ./deploy_igate.sh config | grep -E "WHITELIST_CALLS|FILTER" && sudo systemctl restart aprs-igate && ./deploy_igate.sh status'
  ```

  Nothing specific to the Pi is overwritten: its mode, radio and device settings
  live in its own `igate.local.conf`.

Watch `monitor` afterwards: a message to a newly added call shows as `IS GATED`,
anything else as `IS DROP`. Add only operators who want messages delivered through
your station — it keys up carrying traffic addressed to them.

**The recipient's radio or app must understand third-party packets.** The gateway
cannot transmit a message as though it came from the sender. `SMS` is not this
station, and transmitting under another station's callsign is exactly what
third-party format prevents. So Direwolf wraps every message it gates in it:

```
KD3CCO-10>APDW18:}SMS>APOSMS,TCPIP,KD3CCO-10*::KD3CCO-7 :@4848324995 hello{16565
```

A Yaesu FT5D unwraps that, recognizes the message as its own and acknowledges it.
An app that ignores packets beginning `}` sees only a packet from `KD3CCO-10`
addressed to nobody it knows, so it shows nothing and sends no acknowledgement.
The monitor then shows `IS GATED` for every retry, and the sender's gateway keeps
retrying. This has been seen with a whitelisted station: its own Direwolf decoded
the gateway's transmission, so the RF path was sound, but the app on top of that
Direwolf never registered the message. Decoding a packet is the TNC's job;
unwrapping, displaying and acknowledging a message is the client's. Before
relying on a new recipient, send it a test message: an acknowledgement coming back
(`RF RX … :ackNN`) proves its software handles third-party messages.

### Radio profiles

`radios/ftx1.conf` describes the Yaesu FTX-1:

```
CAT = hamlib                       # frequency and mode over CAT, via rigctld
PTT_METHOD = rig                   # transmit keyed by a CAT command
ADEVICE = plughw:1,0               # from `arecord -l`
RIG_MODEL = 1035                   # hamlib model (1035 = FT-991, works for FTX-1)
CAT_DEVICE = /dev/ttyUSB0          # CAT control port
CAT_BAUD = 38400                   # CAT serial speed
PTT_DEVICE = /dev/ttyACM0          # PTT port (same as CAT on single-port radios)
PTT_TYPE = RIG                     # RIG = PTT via CAT command; also RTS, DTR
```

`radios/digirig.conf` describes any radio on a Digirig Lite:

```
CAT = none                         # no CAT: no rigctld, frequency set by hand
PTT_METHOD = cm108                 # PTT on a GPIO pin of the USB sound card
ADEVICE = auto                     # the card is found by USB_ID, in any port
USB_ID = 0d8c:0012                 # C-Media CM108, as lsusb prints it
CM108_DEVICE =                     # blank: found on ADEVICE's USB device
CM108_GPIO = 3                     # the Digirig Lite keys on GPIO3
TX_AUDIO_LEVEL = 50%               # Digirig's starting point; decodes
RX_AUDIO_LEVEL = 50%
```

`CAT` and `PTT_METHOD` declare what the radio can do, and the code branches on
those rather than on the profile's name — so another radio is another profile, not
more code:

| `CAT` | `PTT_METHOD` | What runs | Used by |
|---|---|---|---|
| `hamlib` | `rig` | `rigctld` for CAT and PTT; Direwolf `PTT RIG` through it | FTX-1 — on the air |
| `none` | `cm108` | Direwolf alone, `PTT CM108` | VX-6R + Digirig Lite — on the air (laptop and pi-gate) |
| `hamlib` | `cm108` | `rigctld` for frequency and mode only; Direwolf `PTT CM108` | accepted; no profile uses it yet |
| `none` | `rig` | — | refused: no CAT link to key the radio over |
| any | `rts`, `dtr` | — | recognized, refused until a start path exists |

**How the radio's sound card is found.** `ADEVICE = auto` together with
`USB_ID = vvvv:pppp` makes the card number a result rather than a setting. Every
time the gateway starts — and again on each poll while `up` is waiting for the
radio, and on each watchdog check — sysfs is searched for a sound card whose USB
device carries that vendor and product id, and `ADEVICE` becomes that card. So the
interface can be moved between USB ports, unplugged and replugged, or turn up
after boot, with nothing to edit. `config` shows where the number came from:

```
ADEVICE          = plughw:1,0 (found by USB_ID 0d8c:0012 on ALSA card 1)
USB_ID           = 0d8c:0012
```

Two cards matching the same id is the one case it refuses: it says which cards
matched and starts nothing, because guessing between two radios means keying the
wrong one. Name the right card with `ADEVICE = plughw:N,0` in that machine's
`igate.local.conf`, which overrides `auto` and ignores `USB_ID`. A profile with a
fixed `ADEVICE` — `radios/ftx1.conf` — behaves exactly as it always did.

**How CM108 PTT finds its device.** A CM108 chip's GPIO pins appear as a
`/dev/hidrawN` node on the same USB device as its sound card. With `CM108_DEVICE`
blank, `deploy_igate.sh` takes `ADEVICE`'s card number and, through sysfs, finds
the hidraw node belonging to that card's own USB device. It does not take the
first C-Media device present: the FTX-1's built-in codec is also a C-Media chip,
and a machine with both radios plugged in must key the right one. The path is
written into `direwolf.conf` explicitly, because Direwolf's own search relies on
the udev database, which the container does not have. `config` shows the node it
found. Set `CM108_DEVICE` only to override that; `up` warns if the override is not
the audio card's own node.

`up` refuses to start when the node is missing, when only root can open it, or, in
bare-metal mode, when this user is not in its group, and prints the fix each time.
In docker mode the node alone is passed to the container, with its group.

The FTX-1 exposes CAT and PTT as **two separate serial ports**, which Direwolf's
single-port `PTT RIG` directive can't drive — so `rigctld` bridges them and
Direwolf talks to it over loopback. Single-port radios: set `PTT_DEVICE` the
same as `CAT_DEVICE`.

### Device names: use `by-id` for serial, numbers for audio

For an unattended station, prefer stable serial paths over enumeration order:

```bash
ls -l /dev/serial/by-id/
```

`CAT_DEVICE` and `PTT_DEVICE` are passed straight to `rigctld` and only ever
tested for existence, so a `/dev/serial/by-id/usb-...` symlink works identically
and survives re-enumeration. That matters when one chip presents two ports — the
FTX-1's CP2105 gives `ttyUSB0` and `ttyUSB1`, and nothing guarantees which is
which across boots.

These are exactly the values that differ between machines, so set them in that
machine's `igate.local.conf` rather than in the shared radio profile.

**`ADEVICE` is the opposite: `auto`, or numeric.** ALSA accepts
`plughw:CARD=Device`, but `deploy_igate.sh` parses a card *number* out of
`ADEVICE` for two jobs — `amixer -c N` when applying your audio levels, and the
preflight check that `/dev/snd/controlCN` exists. A name-based value makes both
degrade silently, including the guard that refuses to start when the codec is
absent. That guard is what stops the radio being keyed into an unmodulated
carrier, so it is worth keeping index-based and letting `up` fail loudly if the
card ever renumbers. `ADEVICE = auto` resolves to a number before any of that
runs, so it keeps both properties and adds tolerance of renumbering.

### Forcing a digipeat path

`TX_VIA` sets the AX.25 digipeat path on traffic gated from APRS-IS to RF —
the messages this station exists to deliver. `BEACON_VIA` sets it for the RF
beacon. Blank `TX_VIA` means direct, with no digipeater; blank `BEACON_VIA`
inherits `TX_VIA`, which is what a config file without the setting has always
done.

```
TX_VIA =                     # direct
TX_VIA = W3YA-1              # force every message through that digipeater
TX_VIA = WIDE2-1             # generic single hop via whatever answers WIDE2
TX_VIA = WIDE1-1,WIDE2-2     # any digipeater, then two wide-area hops onward

BEACON_VIA =                 # inherit TX_VIA
BEACON_VIA = WIDE1-1         # one hop for the beacon, whatever messages use
BEACON_VIA = direct          # no path on the beacon at all
```

Several hops are written comma-separated and rendered that way. Direwolf splits
a config line on whitespace, so a path written with spaces is one hop followed
by tokens nothing reads — a message would go out a hop short with no error
anywhere. After changing a path, read it back out of the rendered file:

```
./deploy_igate.sh restart && grep -E '^IGTXVIA|^PBEACON' run/direwolf.conf
```

Naming a digipeater explicitly is the deterministic choice: a digipeater repeats
any packet carrying its own callsign in the path, regardless of which `WIDEn-N`
aliases it answers to. The generic form depends on that digi's configuration —
W3YA-1 answers `WIDE2`, not `WIDE1`, so `WIDE1-1` would never reach it.

`RX_VIA` is the mirror image, and it is a **test knob**. There is no way to
force how other stations route *to* you — that's their path setting — but you
can restrict what you gate up:

```
RX_VIA =                  # gate everything heard (normal operation)
RX_VIA = W3YA-1           # gate ONLY packets W3YA-1 actually repeated
RX_VIA = W3YA-1,N3KTX-4   # either of them
```

This renders `FILTER 0 IG d/W3YA-1` — the RF→APRS-IS direction, the reverse of
the whitelist's `FILTER IG 0`. Direwolf's `d/` checks the AX.25 has-been-used
bit, so it matches packets genuinely relayed by that station rather than ones
merely listing it in the path.

It also makes your station less useful to the network, since everything else you
hear stops being gated — and it costs you gating races, because discarding the
direct copy means waiting about a second for the digipeated one, which is long
enough for a neighboring iGate to get there first. Set it back to blank when the
test is done.

`igate.test.conf` is a ready-made version of exactly this test, differing from
`igate.conf` in four settings and leaving the production file untouched:

```bash
sudo systemctl stop aprs-igate
./deploy_igate.sh config igate.test.conf
./deploy_igate.sh up     igate.test.conf
# ... test ...
./deploy_igate.sh down   igate.test.conf
sudo systemctl restart aprs-igate
./deploy_igate.sh status
```

`restart`, not `start`, and the status check is not decoration. The unit is
`Type=oneshot` with `RemainAfterExit`: it runs `up`, which leaves direwolf
running as a detached child, and exits. Stopping the gateway with this script
instead of with `systemctl` leaves systemd believing the unit is still active,
and `systemctl start` on an active unit does nothing. `systemctl is-active` then
reports `active` with no direwolf behind it; `./deploy_igate.sh status` reports
what is actually running.

The `down` is not optional: without it, `systemctl start` finds the test
instance's pidfiles, reports "already running", and leaves systemd showing
`active` while the test config is still in force.

Both settings are reported by `./deploy_igate.sh config`:

```
TX_VIA = via W3YA-1
RX_VIA = ONLY gate packets digipeated by W3YA-1
```

### Station beacon

Off by default — a beacon is the only thing besides a whitelisted message this
station ever transmits, so it's a deliberate choice.

```
BEACON_TO      = off        # off | IG | RF | BOTH
BEACON_EVERY   = 30:00
BEACON_GRID    = FN10cs     # Maidenhead locator, 4 or 6 characters
BEACON_LAT     =            # decimal degrees, used only if GRID is blank
BEACON_LON     =
BEACON_OVERLAY = R
BEACON_COMMENT = RX iGate | TX whitelist only
```

`IG` sends the beacon to APRS-IS over the internet and **never keys the radio** —
the station appears on aprs.fi with a position at no cost in airtime. `RF`
transmits it on 144.390, which is what local operators see on their own radios;
it only reaches aprs.fi if a neighboring iGate hears and gates it. `BOTH` does
each, which is the combination to use if you want local visibility *and*
guaranteed presence on the map.

**`BEACON_EVERY` is `MM:SS`, and has no hours field.** It becomes Direwolf's
`every=` verbatim, so `120:00` is 120 minutes and `2:00:00` is **two minutes,
not two hours**. The wrong spelling is accepted silently and beacons 60 times
too often: it ran here from 2026-11-14 to 2026-11-20, and what caught it was
aprs.fi reporting 45 packets an hour. `STATUS_EVERY` is the same. After
changing either, check what was rendered rather than what was written:

```
grep -E '^[CP]BEACON' run/direwolf.conf
```

**Give the position as a grid square.** A 6-character Maidenhead locator is
2.5′ of latitude by 5′ of longitude — about 4.6 km north-south, and 7 km
east-west at 40° N (the east-west width narrows toward the poles). It is
rounded by construction rather than by remembering to round.

`deploy_igate.sh` converts the locator to the **center** of the square, so
expect the beacon to plot up to ~2.3 km north or south and ~3.5 km east or west
of where you actually are. That displacement is the privacy, not a defect: what
an observer learns is "somewhere in this box", and where the marker sits inside
it is incidental. Four
characters (`FN10`) is coarser still, roughly 111 km by 156 km. `BEACON_LAT` and
`BEACON_LON` remain available for a precise position and are used only when
`BEACON_GRID` is blank — round them yourself if you use them, because the
position goes into a permanent, public, worldwide database with no delete
button.

`BEACON_OVERLAY` is the character APRS puts on the `&` gateway symbol to say
what kind of gate this is: `R` receive-only, `I` generic, `T` transmitting with
a 1-hop path, `2` with a 2-hop path. **`R` is the honest default for this
project.** The transmit path is whitelist-only, so from any other operator's
point of view this gate receives and never relays to them; advertising `T` or
`2` invites someone to rely on delivery that will not happen.

`./deploy_igate.sh config` reports the resolved setting, including the
coordinates a grid square resolved to, and says plainly when a beacon will be
transmitted on RF:

```
BEACON = every 30:00 TRANSMITTED ON RF and to APRS-IS at FN10CS (40.7708, -77.7917), overlay R
```

### The passcode

`igate.conf` is meant to be committed, so the passcode goes elsewhere. Resolved
in priority order: `IGATE_PASSCODE` env var → `igate.secrets` (gitignored) →
`IGLOGIN_PASSCODE` in the config. The APRS-IS passcode is a checksum of your
callsign, not a chosen password — but keep it out of version control anyway.
`config` prints it masked.

### Audio levels — important

These live in the radio profile, because they are calibrated per radio:

```
TX_AUDIO_LEVEL = 10     # raw; too high over-deviates: audible but decodes NOWHERE
RX_AUDIO_LEVEL = 100%   # this codec's maximum — see below
DISABLE_AGC = yes
```

**Prefer percentages.** A bare number is a raw mixer value on a scale that
differs between devices, and `amixer` clamps a too-large value **silently** — on
one real control (`Mic Boost Volume`, `min=0,max=3`) a configured `35` becomes
`3` with no warning. `./deploy_igate.sh audio` prints every control with its
range and current value, so you can tell the difference between "35% of the way
up" and "pinned at maximum".

`TX_AUDIO_LEVEL` stays a raw `10` because that was calibrated empirically against
this radio at 1 W, where 23 (the device default) and 33 both over-deviated and
decoded nowhere. Don't convert it without recalibrating.

**Calibrating RX — measure, don't chase the number.** Direwolf advises a level
around 50 and warns below it. Treat that as advisory: this station decodes many
distinct stations cleanly at 4–9, and the figure moves with how strong recently
heard stations were. `./deploy_igate.sh audio` reports what Direwolf is actually
seeing:

```
What Direwolf actually reports for received audio:
  last 20 readings: mean 7.4, peak 8
```

Change it only if decodes are actually being missed — compare against a
neighboring iGate, or count decodes before and after a single change. If the
capture control is already at maximum, the only knob left is **the radio's own USB
audio output level**, and raising that with capture gain maxed can only move toward
clipping.

These reset to (wrong) device defaults whenever the radio's USB re-enumerates,
and both failure modes are **silent**. `up` re-applies them every start. If you
change radios, recalibrate: raise TX until the digipeat test above stops
working, then back off.

**The VX-6R profile's levels are Digirig's documented 50% starting point,** and
at those levels it carried a full SMS round trip with a Yaesu FT5D. On the Digirig
Lite, 50% is 18 of 0–37 on `Speaker Playback Volume` (TX) and 18 of 0–35 on
`Mic Capture Volume` (RX). Received levels read 57–86, above Direwolf's suggested
50, with no clipping. This is a working start rather than a fine calibration:
deviation also depends on the cable and the radio's `MCGAIN`, so confirm transmit
on a new setup. The VX-6R adds two knobs the FTX-1 does not
have: its **VOL** knob sets the receive level into the Digirig, and Set Mode 37
`MCGAIN` sets how strongly it responds to the Digirig's transmit audio. Change one
knob at a time.
