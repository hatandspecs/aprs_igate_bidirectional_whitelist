# Quickstarts: four ways to run it

One quickstart per combination of host (laptop with Docker, or Raspberry Pi) and radio (Yaesu FTX-1 over USB, or any radio on a Digirig Lite). For the pi-gate the full walkthrough is [pi-gate-setup.md](pi-gate-setup.md).

## Quickstarts

Pick the one that matches your hardware. Each is complete on its own.

| Quickstart | Computer | Mode | Radio |
|---|---|---|---|
| [A](#quickstart-a--laptop--docker--yaesu-ftx-1) | Linux laptop or desktop | `docker` | Yaesu FTX-1 |
| [B](#quickstart-b--raspberry-pi-pi-gate--bare-metal--yaesu-ftx-1) | Raspberry Pi 3B+ (the pi-gate) | `bare-metal` | Yaesu FTX-1 |
| [C](#quickstart-c--laptop--docker--yaesu-vx-6r-on-a-digirig-lite) | Linux laptop or desktop | `docker` | Yaesu VX-6R on a Digirig Lite |
| [D](#quickstart-d--raspberry-pi-pi-gate--bare-metal--yaesu-vx-6r-on-a-digirig-lite) | Raspberry Pi 3B+ (the pi-gate) | `bare-metal` | Yaesu VX-6R on a Digirig Lite |

| Radio | Profile | Frequency and mode | PTT | State |
|---|---|---|---|---|
| Yaesu FTX-1 | `radios/ftx1.conf` | set and checked by `up` over CAT | CAT command, through `rigctld` | has carried traffic in both modes |
| Anything on a Digirig Lite | `radios/digirig.conf` | set by hand; nothing can check it | the Digirig's CM108 GPIO3 | **the profile in service.** VX-6R and Radtel 880G have both carried traffic on it; the FT-2900R is the current radio |

**There is one profile for every radio on the Digirig, and it is named for the
interface rather than the radio.** Nothing in it describes a radio: the
C-Media codec is the sound card, CM108 GPIO3 is the PTT line, and the mixer
controls have fixed names. What a radio contributes is a speaker jack, a
microphone jack and a volume knob.

*Why one profile rather than several.* Separate `vx6r.conf` and
`radtel880g.conf` were written first. Once both existed they differed in
exactly one line — the description — because no setting in either of them was
about the radio.

What the radio contributes is a speaker jack, a microphone jack and a volume
knob. Swapping radios means changing the cable and the front-panel setup, not
the configuration. So `RADIO = digirig` covers the VX-6R, the Radtel 880G and
the FT-2900R alike, and Quickstarts C and D read the same whichever is
connected.

The catch is that none of them can be checked over CAT. Frequency, volume,
battery saver and transmit time-out are set by hand on the radio and nothing in
software can confirm them — see the list in `radios/digirig.conf` of what that
profile deliberately cannot set.

**All four start with the station settings,** which are the same on every machine:

```bash
cd aprs_igate_bidirectional_whitelist
cp igate.secrets.example igate.secrets
$EDITOR igate.secrets        # IGLOGIN_PASSCODE — your APRS-IS passcode
$EDITOR igate.conf           # MYCALL, IGLOGIN_CALL, WHITELIST_CALLS, BEACON_*
```

`igate.conf` says `RADIO = ftx1`, the station's usual radio. A machine with the
VX-6R selects it for itself, as Quickstarts C and D show, so `igate.conf` stays the
same everywhere. Leave `DEPLOY_MODE` out of it too: the mode belongs to the machine.

**Then prepare the radio** from its front panel.

*FTX-1 (A, B).* `up` sets 144.390 MHz and **D-FM** over CAT on every start. D-FM
matters: in plain FM the radio transmits from the microphone, not USB, and nothing
can decode it. The rest `up` cannot set:

- **Time-out timer** set to 3 minutes. It is the only thing that unkeys the
  radio if USB drops mid-transmission. See [Safety notes](../use/safety.md#safety-notes).
- **USB MOD GAIN** (under data-mode settings) at a sane level, and power and
  antenna as you want them.

*VX-6R (C, D).* It has no CAT, so everything is by hand and nothing checks it.
Set Mode item numbers are from Yaesu's manual (press **F/W**, then **0(SET)**,
turn the DIAL to the item). Details are in
[Radio setup](radio-setup.md#yaesu-vx-6r-on-a-digirig-lite).

- **144.390 MHz, FM.**
- **53 `RXSAVE` = OFF.** The manual's own packet advice: the battery saver's sleep
  cycle cuts off the start of incoming packets.
- **67 `TOT` on** (factory 3 minutes), and **1 `APO` = OFF** (factory default).
- **Squelch low, volume low.** The VOL knob is the receive level into the Digirig.
- **DC power** for anything longer than a test (Yaesu E-DC-5B or E-DC-6). An
  unattended gateway outlasts the battery. Use a supply of its own, not a USB
  port with a boost cable: a transmitting radio drawing from the same USB supply
  as the Digirig can knock the Digirig off USB.

### Quickstart A — laptop · docker · Yaesu FTX-1

The gateway runs in a locked-down container. The web monitor runs beside it on
the laptop.

**You need:** Docker, usable without `sudo` (`docker ps` works). On the laptop
itself: `alsa-utils` (for `amixer`), `gawk` (for `monitor`), and `python3` (for the
web monitor). The FTX-1 connected by USB.

**1. Check the laptop sees the radio the way the profile expects.**

```bash
arecord -l                         # the FTX-1's codec — note its card number
ls -l /dev/ttyUSB* /dev/ttyACM*    # CAT is a ttyUSB, PTT is a ttyACM
```

`radios/ftx1.conf` expects `ADEVICE = plughw:1,0`, `CAT_DEVICE = /dev/ttyUSB0` and
`PTT_DEVICE = /dev/ttyACM0`. **If they match, this laptop needs no
`igate.local.conf` at all** — `docker` is the default mode, which is why the file
does not exist in a fresh clone. If they differ, override only the differing
values, for this laptop only:

```bash
cp igate.local.conf.example igate.local.conf
$EDITOR igate.local.conf           # uncomment ADEVICE / CAT_DEVICE / PTT_DEVICE
```

**2. Validate, then start.**

```bash
./deploy_igate.sh config           # every resolved setting, and which file set it
sudo -v                            # optional: lets `up` restrict the container's egress
./deploy_igate.sh up               # builds the image on first run, then starts
```

`up` sets the audio levels, starts the container, puts the radio on 144.390 in
FM-D, and starts the web monitor. The last lines look like:

```
iGate up (docker). container=aprs-igate
Radio: 144390000 Hz, mode FM-D
Web monitor: http://localhost:8080/ on this machine, http://192.168.68.67:8080/ from the LAN
```

**3. Watch it.** In the terminal:

```bash
./deploy_igate.sh monitor          # Ctrl+C to leave; the gateway keeps running
```

Or open the web monitor in a browser:

| From | Address |
|---|---|
| The laptop itself | **`http://localhost:8080/`** |
| A phone or another computer on the same WiFi | `http://<laptop-ip>:8080/` — the second address `up` printed, or run `./deploy_igate.sh status` |

`http://aprs-igate.local:8080/` is the **Pi's** address and never reaches the
laptop. From a phone, use the IP address, since Android does not resolve `.local`
names. Then follow [Testing it](../use/testing.md#testing-it).

**4. Stop it.**

```bash
./deploy_igate.sh down             # stops the container and the web monitor
```

**After a laptop reboot**, Docker restarts the container by itself, so **the
gateway is back on the air without you doing anything**. The web monitor is not;
it is a plain process on the laptop. Run `./deploy_igate.sh up`: with the gateway
already running, it starts only the monitor.

### Quickstart B — Raspberry Pi (pi-gate) · bare-metal · Yaesu FTX-1

The gateway runs directly on the Pi under systemd, with no container, starting at
power-on. This is the short version; **[PI-SETUP.md](pi-gate-setup.md) is the full
walkthrough**, and it explains every step for someone new to the Pi.

**You need:** a Raspberry Pi 3B+, a name-brand microSD card (8 GB or more),
a 5 V 2.5 A supply, and the FTX-1. A Linux laptop with `sudo` builds the card.

**1. On the laptop, configure the image.** The station settings above come along.

```bash
cp pi.secrets.example pi.secrets
$EDITOR pi.secrets                 # PI_USER_PASSWORD, WIFI_1_SSID, WIFI_1_PSK
$EDITOR pi.conf                    # PI_WIFI_COUNTRY (required), PI_SSH_PUBKEY (optional)
./build_pi_image.sh check
```

**Do not create an `igate.local.conf` on the laptop for the Pi.** The build
leaves out the laptop's own copy, if there is one, and writes the Pi its own
containing `DEPLOY_MODE = bare-metal` and `WEB_MONITOR = no`. The second setting
exists because the Pi runs the web monitor as its own systemd service.

**2. Build and write the card.**

```bash
./build_pi_image.sh build          # asks for sudo; about 500 MB download the first time
lsblk                              # find the card by its size
udisksctl unmount -b /dev/sdX1     # if it auto-mounted; repeat per partition
./build_pi_image.sh flash /dev/sdX # sdX is a placeholder — use the name lsblk showed
```

**3. Boot it.** Card into the Pi, then the FTX-1's USB cable into the Pi, then
power last. The first boot installs packages over WiFi and takes **5–10 minutes**.

**4. Log in and check the hardware.**

```bash
ssh-keygen -R aprs-igate.local     # a new card has new host keys
ssh igate@aprs-igate.local
cd aprs-igate
arecord -l                         # the FTX-1's codec — note its card number
ls -l /dev/ttyUSB* /dev/ttyACM*
```

The profile expects card 1 (`plughw:1,0`), `/dev/ttyUSB0` and `/dev/ttyACM0`. If
the Pi differs, set only the differing values in the Pi's `igate.local.conf`:
`nano igate.local.conf`, uncomment and edit.

```bash
./deploy_igate.sh config           # DEPLOY_MODE should be credited to igate.local.conf
sudo systemctl restart aprs-igate  # only needed if you edited igate.local.conf
./deploy_igate.sh status
./deploy_igate.sh monitor
```

**5. The web monitor** is at `http://aprs-igate.local:8080/`, or
`http://<pi-ip>:8080/` from Android. Get the Pi's IP with `hostname -I` on the Pi.

**6. Powering it off:** the image is built to be unplugged. See
[Built to be unplugged](pi-gate-design.md#built-to-be-unplugged) and PI-SETUP.md's shutdown
section.

### Quickstart C — laptop · docker · Yaesu VX-6R on a Digirig Lite

The same container as Quickstart A, with no `rigctld` in it: the VX-6R has no CAT,
and the Digirig keys it from a GPIO pin on its sound chip.

> **On the air.** This setup has carried a full SMS round trip, in both directions,
> with the profile's levels unchanged. Deviation also depends on the cable and the
> radio's `MCGAIN`, so confirm transmit on your own setup (step 5).

**You need:** everything Quickstart A needs, plus a Digirig Lite and Digirig's
VX-6R audio/PTT cable, and `sudo` once for step 2. The VX-6R prepared as above.

**1. Select the VX-6R for this laptop only.**

```bash
cp igate.local.conf.example igate.local.conf    # skip if you already have one
$EDITOR igate.local.conf                        # uncomment: RADIO = digirig
```

To make the VX-6R the station's radio on every machine instead, change `RADIO` in
`igate.conf`.

**2. Let the `audio` group key the Digirig (once per machine).** Its PTT is a
`/dev/hidraw` node, which only root can open by default:

```bash
sudo cp udev/99-igate-cm108.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Then unplug the Digirig and plug it back in. Check:

```bash
arecord -l                 # the Digirig is a C-Media USB audio device — note its card number
ls -l /dev/hidraw*         # one node now shows group audio: crw-rw----
```

`radios/digirig.conf` sets `ADEVICE = auto`, so the card number here does not matter:
the Digirig is found by its USB id (`USB_ID = 0d8c:0012`) at every start, in
whatever port it is in. The hidraw node needs no setting either — it is found on
the same USB device as that card. Two C-Media interfaces on one machine are the
one case auto refuses: it will not guess which is the radio, and says so. Name the
card with `ADEVICE = plughw:N,0` in `igate.local.conf` then.

**3. Validate.**

```bash
./deploy_igate.sh config
```

Look for `RADIO = digirig (… selected in igate.local.conf)`, `CAT = none`,
`ADEVICE = plughw:N,0 (found by USB_ID 0d8c:0012 on ALSA card N)` and
`CM108_DEVICE = /dev/hidrawN (found on the USB device of ALSA card N)`. An
`ADEVICE` still showing `auto` means no C-Media device is present: the Digirig is
unplugged, or its USB-C plug is the wrong way round.

**4. Start.** Tune the VX-6R to 144.390 MHz FM first; nothing else will.

```bash
sudo -v                            # optional: lets `up` restrict the container's egress
./deploy_igate.sh up
```

The image rebuilds itself the first time after this update. The last lines look
like:

```
iGate up (docker). container=aprs-igate
Radio: no CAT control (CAT = none). Frequency is whatever the radio is set to — it must be 144.390 MHz FM.
Web monitor: http://localhost:8080/ on this machine, http://192.168.68.67:8080/ from the LAN
```

If `up` refuses with an error about `/dev/hidraw`, it prints the fix: usually
step 2 was skipped, or the Digirig was not replugged after it.

**5. Confirm transmit decodes.** The quickest proof is the SMS round trip in
[Testing it](../use/testing.md#testing-it), step 4: a handheld that displays the gated message
decoded this station. The digipeat test in step 2 works too. If nothing decodes,
lower `TX_AUDIO_LEVEL` in `igate.local.conf` (over-deviation is the usual fault),
then `./deploy_igate.sh restart`. `./deploy_igate.sh audio` shows the mixer controls and
the received level. See [Audio levels](../use/configuration.md#audio-levels--important).

**6. Watch, stop, reboot:** exactly as Quickstart A, steps 3 and 4. The web monitor
is at **`http://localhost:8080/`** on the laptop.

### Quickstart D — Raspberry Pi (pi-gate) · bare-metal · Yaesu VX-6R on a Digirig Lite

Quickstart B's pi-gate, driving the VX-6R. The image selects the radio and
installs the Digirig's udev rule, so nothing radio-related is done by hand on the
Pi.

> **On the air.** This setup has carried full SMS round trips on a pi-gate, with
> the Digirig plugged straight into a **Pi 3B+**.

**You need:** Quickstart B's hardware, with the VX-6R, a Digirig Lite and
Digirig's VX-6R cable in place of the FTX-1.

- The Digirig goes straight into one of the Pi's USB ports. No hub is needed.

The VX-6R prepared as above, on its battery or its own DC supply — **never**
powered from a USB port or the hub.

**1. On the laptop, configure the image for the VX-6R.**

```bash
cp pi.secrets.example pi.secrets
$EDITOR pi.secrets                 # PI_USER_PASSWORD, WIFI_1_SSID, WIFI_1_PSK
$EDITOR pi.conf                    # PI_RADIO = digirig, PI_WIFI_COUNTRY (required)
./build_pi_image.sh check          # should list: radio  digirig (PI_RADIO in pi.conf)
```

`PI_RADIO` writes `RADIO = digirig` into the Pi's own `igate.local.conf`, so
`igate.conf` is unchanged. As in B, do not create an `igate.local.conf` on the
laptop for the Pi.

**2. Build and write the card:** exactly as Quickstart B, step 2.

**3. Boot it.** Card into the Pi, then the Digirig straight into a USB port.
Digirig's cable to the VX-6R, VX-6R on 144.390 MHz FM. Power the Pi last, and allow **5–10
minutes** for first boot.

**4. Log in and check.**

```bash
ssh-keygen -R aprs-igate.local
ssh igate@aprs-igate.local
cd aprs-igate
lsusb                              # must list: C-Media Electronics, Inc. USB Audio Device
./deploy_igate.sh config           # RADIO = digirig, credited to igate.local.conf
arecord -l                         # the Digirig's card number: 1
ls -l /dev/hidraw*                 # its node: group audio, crw-rw----
./deploy_igate.sh status           # iGate running (bare-metal): direwolf pid N, no rigctld (CAT = none)
./deploy_igate.sh monitor
```

If `lsusb` does not list the C-Media device, the Pi is not seeing the Digirig at
all. Turn the Digirig's USB-C plug over, since it works only one way round. The
card number itself needs no
attention: `radios/digirig.conf` sets `ADEVICE = auto`, which finds the Digirig by
USB id whatever number it lands on and whichever port it is in.

**5. Confirm receive and transmit.** If the radio plainly hears packets but the
monitor stays empty, turn the VX-6R's **VOL knob up**: it sets the receive level
into the Digirig, and too quiet decodes nothing. Then confirm transmit as in
Quickstart C, step 5, using `sudo systemctl restart aprs-igate` after any change.

**6. Web monitor and power:** exactly as Quickstart B, steps 5 and 6. Remember
that the VX-6R's frequency is front-panel state: a knocked dial takes the gateway
off 144.390 with nothing on the Pi to notice.

When finished with any of these: `./deploy_igate.sh down` stops the gateway,
and `./deploy_igate.sh uninstall` returns the checkout to a freshly-cloned
state. See [Tearing it down](deployment-modes.md#tearing-it-down).
