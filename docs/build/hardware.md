# Hardware: what this station uses, and why

The parts fitted to KD3CCO-10, with the reason for each. The short list is in the [README](../../README.md#what-you-need).

## What it takes to build one

Everything below is what is actually fitted to this station, with the reason it
is that part rather than another. Prices are approximate and from 2026.

### The gateway itself

| Part | Notes |
|---|---|
| **Raspberry Pi 3B+** | Four USB ports, each behind a hub chip. A 3A+ also runs this and was the original target, but its single port has no hub behind it and will not detect a Digirig Lite without a powered hub — see §16.6 of the design document |
| **microSD card, 32 GB** | Size is irrelevant; endurance is not. The card is written very little by design (`run/` and the journal are in RAM), but power-loss behavior is a property of the card's own controller that no amount of software fixes |
| **5 V supply, 2.5 A or better** | The Pi's own draw is modest; the margin is for the USB sound card and any hub |
| **A case** | Anything. The Pi is never touched once it is on the air |

### Radio interface

| Part | Notes |
|---|---|
| **Digirig Lite** | ~\$35. USB sound card plus PTT on a CM108 GPIO pin. No CAT — this gateway does not need it, because the radio sits on one frequency forever |
| **Digirig cable for your radio** | Radio-specific and the single most error-prone item in this build. A 3-conductor TRS plug in a 4-conductor TRRS socket bridges the PTT ring to sleeve and keys the transmitter permanently; see §16 of the design document for the four hours that cost |
| **A 2 m radio** | An FT-2900R here. A VX-6R and a Radtel 880G are both proven on the same Digirig profile. Anything that will sit on 144.390 FM and accept external PTT works |

### Antenna, and the part that actually mattered

| Part | Notes |
|---|---|
| **N9TAX slim jim, 2 m** | A self-contained end-fed half-wave. The matching stub does the job a missing ground plane would, so it does not need the feedline as a counterpoise — which is exactly why a mobile whip on an indoor tripod failed. This change mattered more than any software in this repository |
| **Coax, as short as reaches** | RG-58 is fine at these lengths and this power |
| **Common-mode choke at the feedpoint** | ~\$15 |
| **Ferrite clamps for the USB and power leads** | A handful. RF getting into the USB link reset the sound card roughly every other transmission at full power until the choke, the ferrites and the outdoor antenna were all in place together |

### Power and time (optional, and worth it)

| Part | Notes |
|---|---|
| **A DS3231 real-time clock** | An **Adafruit PiRTC** (product 4282) here, about \$12. It presses onto header pins 1-9 (odd row) with no wiring and no soldering. Without a clock this station came up with the wrong time after every outage and timestamped every packet it gated until NTP corrected it. Set `PI_RTC = ds3231` |
| **A CR1220 cell** | Not included with the Adafruit board. An **Energizer CR1220** here. Non-rechargeable is correct — that board has no charging circuit, and the DS3231 draws microamps, so a cell lasts five years or more. Avoid the cheap `DS3231 For Pi` modules unless you check what sits next to the holder: some carry a charge path meant for a rechargeable LIR cell, which will slowly cook a CR |

**Optionally a UPS HAT instead of the bare clock.** A
[PiShop UPS HAT](https://www.pishop.us/product/raspberry-pi-ups-hat/) carries
the same DS3231 and adds a clean shutdown on mains loss with an unattended boot
on mains return. It needs one line of `config.txt` to cut power at the end of
the shutdown — `dtoverlay=gpio-poweroff,gpiopin=18,timeout_ms=60000` — because
the board arms while GPIO18 is held low and cuts shortly after the pin goes
high, and only the kernel can assert a pin that late in a shutdown. The
default `PI_UPS = auto` writes that line and enables the monitor on every
card, so the same card runs on a Pi with or without the HAT: the monitor acts
only while it sees the HAT's heartbeat, and `igate-hardware.service` logs at
boot which Pi it is on. Follow "The UPS HAT" in `PI-SETUP.md` for the checks
that confirm it before you pull the plug. Without that overlay the Pi halts
with its rail still up and stays dark until somebody intervenes, which is why
the build writes the overlay and the service together or not at all.

**A UPS cannot keep the station on the air anyway.** A cell that size runs a Pi
for half an hour and cannot touch a mobile radio, which is where nearly all the
power goes. The radio has its own supply, so an outage takes the gateway off
the air from the first second whether the Pi is alive or not.

### What you do not need

No CAT cable, no sound card beyond the Digirig, no GPS, no display, no keyboard
and no monitor at any point — the card is configured on your laptop before it is
ever powered on. A laptop running Docker is enough to try the whole thing before
buying a Pi; see Quickstart A.
