# Deployment modes, and tearing it down

Docker or bare-metal, the local control ports, and how to remove the gateway from a machine.

## Deployment modes

`DEPLOY_MODE = docker` (the default) or `bare-metal`, set in each machine's
`igate.local.conf` — not in `igate.conf`, since it describes the machine rather
than the station. Override a single run with `IGATE_MODE=bare-metal`. Both modes have carried live
traffic in both directions — bare-metal on a Raspberry Pi 3B+ built by
`build_pi_image.sh`.

Docker mode is locked down to the minimum that still works — all capabilities
dropped (verified: `CapEff` and `CapBnd` both zero), `no-new-privileges`,
Docker's seccomp profile active, read-only root filesystem with only `/tmp`
writable, non-root, 64 PIDs, 512 MB, and no published ports.

Device access is **only this radio's nodes** — the FTX-1's two serial ports, or a
Digirig's single `/dev/hidraw` PTT node, plus the radio's single ALSA card
(`controlC1`, `pcmC1D0c`, `pcmC1D0p`, `timer`). Notably it does
*not* get the whole `/dev/snd` directory, which the common recipe passes and
which would include the laptop's built-in microphone.

### Local control ports

Direwolf can listen for AGW clients (Xastir, APRSIS32) and KISS TCP clients
(`kissutil`). It binds both to `0.0.0.0` and authenticates nothing, so anything
that can reach the KISS port can transmit arbitrary packets under `MYCALL`.
Direwolf has no bind-address setting, so off is the only way to make them
unreachable.

```
AGW_PORT  = 0    # 0 disables; 8000 is Direwolf's default
KISS_PORT = 0    # 0 disables; 8001 is Direwolf's default
```

Both default to `0`. Docker mode concealed the exposure by publishing no ports;
bare-metal mode has no such boundary, which matters most for a headless station
on a shared network. Enable `KISS_PORT` only while injecting test packets, and
check with `ss -tln | grep -E '8000|8001'`.

Outbound traffic is restricted to DNS and the APRS-IS port via a dedicated
docker network filtered in the `DOCKER-USER` iptables chain. This needs `sudo`;
without it `up` warns and continues with unrestricted egress rather than
refusing to start. Disable with `RESTRICT_EGRESS = no`.

Note that `monitor` redacts the APRS-IS passcode, which Direwolf echoes in its
login line. Raw `logs` does not — prefer `monitor` when sharing output.

Full detail and remaining gaps are in §13.4 of the design doc.

## Tearing it down

```bash
./deploy_igate.sh down       # stop and remove the container
./deploy_igate.sh uninstall  # also remove the image and run/ — back to a fresh clone
```

On a Raspberry Pi built by `build_pi_image.sh`, `uninstall` does **not** remove
the systemd units — it did not create them — so the gateway would still start
itself at the next boot. It says so, and prints the command:

```bash
sudo systemctl disable --now aprs-igate igate-firstboot igate-logrotate.timer
```

It also leaves `run/` mounted there, since that tmpfs belongs to `/etc/fstab`
rather than to this script; the contents are cleared.

In bare-metal mode `uninstall` also removes the `direwolf` package, but
deliberately leaves `hamlib` and `alsa-utils` alone — other ham radio software
(WSJT-X among them) depends on hamlib. It prints the command if you want them
gone.
