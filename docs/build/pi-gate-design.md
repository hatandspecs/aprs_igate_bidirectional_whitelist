# The pi-gate: what the image does, and why

Background on the Raspberry Pi build: what ends up on the card, how it survives power loss, and cautions for the Digirig. The step-by-step build is [pi-gate-setup.md](pi-gate-setup.md).

## Running it on a Raspberry Pi (the pi-gate)

Full step-by-step instructions are in [PI-SETUP.md](pi-gate-setup.md); this section is
the summary. `build_pi_image.sh` produces a Raspberry Pi OS SD card image that
boots straight into this gateway: joins WiFi, enables SSH, installs Direwolf and
hamlib, and starts the iGate — no keyboard or monitor needed at any point.

The image is customized offline, on this machine, by loop-mounting the
downloaded Raspberry Pi OS image and writing into its two partitions. No Pi is
involved in the build.

```bash
cp pi.secrets.example pi.secrets
$EDITOR pi.secrets            # Pi login password + WiFi SSIDs and PSKs
$EDITOR pi.conf               # hostname, user, country, SSH key, PI_RADIO

./build_pi_image.sh check     # validate before downloading ~500 MB
./build_pi_image.sh build     # download, customize, write pi-build/aprs-igate-pi.img
./build_pi_image.sh flash /dev/sdX
```

`build` needs `sudo` for the loop mount. `flash` refuses anything that is not a
whole removable/hotplug disk or that has mounted partitions, and asks you to
type the device name a second time. Raspberry Pi Imager works too — choose
"Use custom" and pick `pi-build/aprs-igate-pi.img`.

Then, after a few minutes on first boot:

```bash
ssh igate@aprs-igate.local
cd aprs-igate && ./deploy_igate.sh monitor
```

Why a Pi runs bare-metal rather than in the container, how the image is
customized offline, and what the first-boot units do is in §16 of the
[design document](../design/design-and-prototype.md).

### What ends up on the card

| Written | Purpose |
|---|---|
| `ssh`, `userconf.txt` on the boot partition | Enables sshd and creates `PI_USER` with a SHA-512 password hash |
| `/etc/igate/authorized_keys` | Key-based login, if `PI_SSH_PUBKEY` is set; moved into the home directory on first boot |
| One `.nmconnection` per WiFi network, mode 600 | NetworkManager profiles; network 1 has the highest autoconnect priority |
| `/etc/modprobe.d/cfg80211-regdom.conf`, `/etc/default/crda`, `igate-wifi-country.service` | WiFi regulatory domain, three ways (see below) |
| The whole project in `/opt/aprs-igate` | `igate.conf` installed unchanged; symlinked to `~/aprs-igate` on first boot. The build host's own `igate.local.conf`, if any, is excluded |
| `/opt/aprs-igate/igate.local.conf` | Written fresh for the Pi: `DEPLOY_MODE = bare-metal`, `WEB_MONITOR = no` (`igate-web.service` runs it instead), `RADIO` if `PI_RADIO` is set, plus commented examples for device overrides |
| `/etc/udev/rules.d/99-igate-cm108.rules` | Lets the `audio` group key a CM108 interface such as the Digirig Lite. Installed whatever the radio, so switching to one later needs no root access |
| `dtoverlay=vc4-kms-v3d,noaudio` in `config.txt` | No HDMI audio, so the radio's USB sound card is ALSA card 1 whether it is attached at boot or plugged in later |
| `/etc/rpi/swap.conf.d/50-igate.conf` | `Mechanism=zram`: swap stays in compressed RAM, with no `/var/swap` writeback file on the card |
| `igate-firstboot.service` | Installs `direwolf libhamlib-utils alsa-utils avahi-daemon`, adds the user to `dialout` and `audio` |
| `igate-archive.timer` / `.service` | Runs `./igate-archive.sh` daily at 00:20 UTC, `Persistent=true` so a run missed to a power cut is caught at the next boot. Archives rotated packet-log generations by content hash and appends a summary row |
| `aprs-igate.service` | `deploy_igate.sh up` at boot, if `PI_AUTOSTART = yes`. `up` waits up to 60 s for the radio (`DEVICE_WAIT = 60` in the Pi's `igate.local.conf`), and the unit retries every 30 s after a failed start, so a radio that appears late still brings the gateway up |

### Built to be unplugged

A pi-gate gets pulled from the wall, not shut down, so the image removes the
things that write to the SD card *continuously*: `run/` is a 32 MB tmpfs (all of
it is regenerated on each start), the packet log is rotated hourly so it cannot
fill that tmpfs, and the systemd journal is volatile. Swap stays in RAM: any
`dphys-swapfile` swap file is removed at first boot, and Raspberry Pi OS Trixie's
zram swap is set to `Mechanism=zram`, because its default (`zram+file`) also
writes idle pages out to a `/var/swap` file on the card. zram itself stays; on
512 MB it is worth having.

**One deliberate exception, added 2026-10-30.** `LOG_DIR` puts Dire Wolf's
dated packet log on the card — one CSV per UTC day, roughly a megabyte a day —
and `igate-archive.sh` adds a daily archive of a few hundred KB. Both are
appends rather than the continuous small random writes the measures above
remove, and both are pruned to `ARCHIVE_KEEP_DAYS`. Set `LOG_DIR` empty to get
the original behavior back. Note that a UPS does not bear on this: it removes
the risk of an unclean shutdown, not the question of write endurance.

The trade is that nothing in `run/` survives a reboot — the console packet log
starts empty and `journalctl` cannot show a previous boot. That log also holds
only a few days at a busy station's traffic whatever `uptime` says: **8 days at
48 beacons a day, and a measured 3.2 days at 720**. That is the real limit on
any question asked of it later and the reason the daily archive exists. The remaining risk is the
radio rather than the card: with the FTX-1, PTT is a CAT command over USB, so
power lost mid-transmission leaves the radio keyed with only its time-out timer to
end it.
See §16.8 of the design document, and §15 for the read-only-root and battery-HAT
options that would close the rest.

`pi.secrets` is **not** copied to the card — the WiFi keys it holds are already
in the NetworkManager profiles. `igate.secrets` **is** copied, mode 600: the Pi
cannot log in to APRS-IS without the passcode. `build` refuses to run if
`igate.secrets` is missing, since a headless Pi gives no easy way to notice.

### Why the WiFi country is set three ways

Raspberry Pi OS keeps the WiFi radio rfkill-blocked until a regulatory domain
is set — but first boot needs the network to install Direwolf. So the country
has to be in place *before* NetworkManager starts, and the mechanism that does
that has moved between OS releases. The builder sets the `cfg80211` kernel
module parameter (applied as the driver loads), the legacy `REGDOMAIN` default,
and an early oneshot ordered `Before=NetworkManager.service` that runs `rfkill
unblock wifi` and `raspi-config nonint do_wifi_country`. Any one of them
suffices; together they survive an OS release changing its mind.

### Before trusting it on the air

Device names come from the radio profile, and the Pi numbers its own hardware.
The Pi's `igate.local.conf` carries a comment saying so. Check on the Pi with
`./deploy_igate.sh config`, `arecord -l`, and `ls -l /dev/ttyUSB* /dev/ttyACM*`
for the FTX-1 or `ls -l /dev/hidraw*` for a Digirig. If anything differs, override
it in that `igate.local.conf`, then `sudo systemctl restart aprs-igate`.

The 3B+ has four USB ports and 512 MB of RAM. That memory is why `pi.conf`
defaults to the 32-bit (`armhf`) Lite image, and why the Pi runs bare-metal
rather than under Docker: a container runtime is a poor use of half a gigabyte on
an appliance with nothing to isolate itself from.

### Digirig cautions

Two hardware behaviors cost real time to find. Both still apply on a 3B+.

**The Digirig's USB-C plug works only one way round.** Inserted the other way it
is electrically invisible — no `lsusb` entry, nothing in `dmesg`, no attach event
at all — on a Pi and on a laptop alike. Every reinsertion is therefore a coin
toss, which makes a wrongly seated plug look like an intermittent fault rather
than a seating problem. **Mark the orientation that works.**

**Never power the radio from anything shared with the interface.** A transmitting
radio draws its peak current at exactly the moment the interface must stay up, and
a USB boost converter draws more than twice its output current from the 5 V side.
Sharing a supply pulls the interface off the bus on the first transmission, and
the Pi regulates its own rail so it reports nothing wrong. Give the radio its own
battery or DC supply, kept entirely off the USB side.

To check the Pi's own supply, run `vcgencmd get_throttled`. `throttled=0x0` means
no under-voltage since boot; `0x10000` or `0x50000` means it has occurred, and the
Pi deserves a better supply regardless of anything else.

Both findings, the measurements behind them, and the Pi 3A+'s powered-hub
requirement are in §15 and §16.6 of the
[design document](../design/design-and-prototype.md).

### Settings

`pi.conf` (committed) holds hostname, user, image variant, locale, install
directory, autostart, and `PI_RADIO`, the radio profile the Pi drives (blank uses
`RADIO` from `igate.conf`; `check` rejects a name with no profile). `pi.secrets` (gitignored) holds `PI_USER_PASSWORD` and
`WIFI_<n>_SSID` / `WIFI_<n>_PSK` / `WIFI_<n>_HIDDEN`, numbered from 1 — the
builder reads until a number is missing. `PI_IMAGE_PATH` points at an image
already on disk to skip the download.

---
