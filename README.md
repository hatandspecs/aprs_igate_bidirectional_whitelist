# Bidirectional APRS iGate

An APRS iGate with a strict transmit whitelist, built on
[Dire Wolf](https://github.com/wb2osz/direwolf).

- **Receive:** every packet heard on 144.390 MHz is gated up to APRS-IS.
- **Transmit:** only APRS *messages* addressed to callsigns on your whitelist
  are sent back out on RF. Positions, telemetry and everyone else's traffic
  are dropped.

It runs on a Raspberry Pi 3B+, a "pi-gate" you plug in and leave alone, or on
a Linux computer under Docker. Both paths use the same configuration files.

## What you need

- **An amateur radio license.** The gateway transmits under your callsign, and
  you are its control operator.
- **An APRS-IS passcode** for your callsign.
- **A 2 m FM radio** that can sit on 144.390 MHz and take external PTT, and a
  **[Digirig Lite](https://digirig.net/)** with the cable for that radio. A
  Yaesu FTX-1 works over its own USB cable instead.
- **An antenna outside**, with a common-mode choke at the feedpoint. That
  mattered more on this station than any of the software.
- **For a pi-gate:** a Raspberry Pi 3B+, a microSD card of 8 GB or more from a
  name brand, and a 5 V 2.5 A supply. A DS3231 clock or a PiShop UPS HAT is
  optional.
- **A Linux computer to build the card** with `sudo`. The build needs
  `losetup`, `mount`, `rsync`, `openssl`, `curl`, `xz` and `dd`, and checks
  for them.

The full parts list, with the reason for each part, is in
[docs/build/hardware.md](docs/build/hardware.md).

## Build a pi-gate

**1. Clone the repository.**

```bash
git clone https://github.com/hatandspecs/aprs_igate_bidirectional_whitelist.git
cd aprs_igate_bidirectional_whitelist
```

**2. Make the station yours.** `igate.conf` is set up for KD3CCO-10. Change at
least these settings to your own:

| Setting | What it is |
|---|---|
| `MYCALL` | The gateway's callsign and SSID, such as `N0CALL-10` |
| `IGLOGIN_CALL` | Your callsign for the APRS-IS login, without an SSID |
| `WHITELIST_CALLS` | The callsigns that may receive messages over RF. `*` matches any SSID |
| `BEACON_GRID`, `BEACON_COMMENT`, `STATUS_TEXT` | What the gateway announces about itself |
| `RADIO` | `digirig` or `ftx1`, matching a file in `radios/` |
| `SELFTEST_TO`, `SELFTEST_FROM` | Your own stations for the delivery self-test |

**3. Add your secrets.** Both files are gitignored.

```bash
cp igate.secrets.example igate.secrets   # IGLOGIN_PASSCODE
cp pi.secrets.example pi.secrets         # the Pi's password, and each WiFi network
```

List WiFi networks as `WIFI_1_SSID`/`WIFI_1_PSK`, then `WIFI_2_...` and so
on, in order of preference, such as home first and a phone hotspot second.

**4. Set up the Pi in `pi.conf`.** It is set up for this station's hardware.
Check these:

| Setting | What to set |
|---|---|
| `PI_WIFI_COUNTRY` | Your two-letter country code. Required: the Pi's WiFi stays off without it |
| `PI_SSH_PUBKEY` | The path to your own public key, or blank for password login only |
| `PI_UPS` | `auto` if you might fit a PiShop UPS HAT, `no` if not. `yes` warns at every boot when no HAT is found |
| `PI_RTC` | `ds3231` with a DS3231 clock or the UPS HAT fitted. Harmless when there is none |
| `PI_RADIO` | Blank to use `RADIO` from `igate.conf` |

**5. Build and write the card.**

```bash
./build_pi_image.sh check     # validates everything; fix what it reports
./build_pi_image.sh build     # asks for sudo; writes pi-build/aprs-igate-pi.img
lsblk                         # find the card, usually /dev/sdb or /dev/mmcblk0
./build_pi_image.sh flash /dev/sdX
```

`/dev/sdX` is a placeholder on purpose. Replace it with the card from `lsblk`.
`flash` refuses anything that is not a removable disk and asks you to type
the name twice.

**6. Boot it.** Put the card in the Pi, connect the radio, tune the radio to
144.390 MHz FM, and plug in the power last. The first boot reboots once and
then installs Dire Wolf over WiFi, which takes several minutes. Then:

```bash
ssh igate@aprs-igate.local
cd ~/aprs-igate && ./deploy_igate.sh status
```

The web monitor is at `http://aprs-igate.local:8080/` on your network.

The walkthrough with every check and fix, from a blank card to a gateway on
the air, is [docs/build/pi-gate-setup.md](docs/build/pi-gate-setup.md).

## Or run it on a Linux computer with Docker

Do steps 1 to 3 above, then:

```bash
./deploy_igate.sh config      # shows every setting and where it came from
./deploy_igate.sh up          # builds and starts the container
./deploy_igate.sh monitor     # watch decoded packets
```

A Digirig needs a udev rule installed once so it can key the radio. That and
the steps for each radio are in
[docs/build/quickstarts.md](docs/build/quickstarts.md).

## Before you leave it on the air

**Set the radio's time-out timer to three minutes.** Nothing in software can
unkey a stuck transmitter, so the radio's own timer is the only backstop.
Keep RF out of the USB cable with a choke and an antenna away from the
computer. The other precautions are in [docs/use/safety.md](docs/use/safety.md).

## Everyday use

| To | Run |
|---|---|
| See whether it is running | `./deploy_igate.sh status` |
| Watch traffic | `./deploy_igate.sh monitor` |
| Prove messages still reach a phone | `./deploy_igate.sh selftest` |
| Stop it | `./deploy_igate.sh down` |
| Change the whitelist | Edit `WHITELIST_CALLS` in `igate.conf`, then restart: `sudo systemctl restart aprs-igate` on a pi-gate, `./deploy_igate.sh restart` under Docker. See [docs/use/configuration.md](docs/use/configuration.md#editing-the-whitelist) |

Every command is in [docs/use/commands.md](docs/use/commands.md).

## Repository layout

| Path | What it is |
|---|---|
| `deploy_igate.sh` | Starts, stops and checks the gateway, in Docker or directly on the host |
| `build_pi_image.sh` | Builds the Raspberry Pi SD card image |
| `igate.conf` | The station: callsign, whitelist, beacon, APRS-IS server |
| `igate.local.conf.example` | Settings for one machine only, such as which radio it drives |
| `igate.test.conf` | A ready-made forced-digipeat-path test |
| `pi.conf`, `pi.secrets.example` | Image build settings and the credentials template |
| `igate.secrets.example` | The APRS-IS passcode template |
| `radios/` | One profile per radio interface: audio device, levels, PTT |
| `igate_web.py`, `web/` | The read-only web monitor |
| `igate-archive.sh`, `igate_counts.py`, `systemd-units/` | The daily packet-log archive |
| `selftest_inject.py` | Used by `deploy_igate.sh selftest` |
| `udev/` | Rules for Digirig PTT and the USB watchdog |
| `Dockerfile`, `entrypoint.sh` | The container for Docker mode |
| `tests/` | Tests for the gateway's own scripts |
| `docs/` | Everything else to read; start at [docs/README.md](docs/README.md) |
| `analysis/` | Scripts that studied this station's traffic. Not needed to build or run a gateway |

## License

See [LICENSE](LICENSE).
