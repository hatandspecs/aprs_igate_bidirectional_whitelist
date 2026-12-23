# Documentation

Start with the [README](../README.md): what the gateway does and how to build
one. These pages go deeper.

## Building

| Page | What it covers |
|---|---|
| [pi-gate-setup.md](build/pi-gate-setup.md) | The full pi-gate walkthrough, from a blank card to a gateway on the air, with troubleshooting |
| [hardware.md](build/hardware.md) | The parts this station uses, and why each one |
| [quickstarts.md](build/quickstarts.md) | Four setups: laptop or Pi, Digirig radio or Yaesu FTX-1 |
| [radio-setup.md](build/radio-setup.md) | Settings on the radio itself |
| [pi-gate-design.md](build/pi-gate-design.md) | What the image puts on the card, and how it survives power loss |
| [deployment-modes.md](build/deployment-modes.md) | Docker or bare-metal, control ports, and removing it |

## Using it

| Page | What it covers |
|---|---|
| [commands.md](use/commands.md) | Every `deploy_igate.sh` command, the self-test, and reading the packet logs |
| [configuration.md](use/configuration.md) | Configuration layers, the whitelist, radio profiles, beacon, passcode, audio levels |
| [monitoring.md](use/monitoring.md) | The web monitor and its JSON |
| [testing.md](use/testing.md) | Proving both directions on the air, including the SMS gateway |
| [safety.md](use/safety.md) | Four precautions before leaving it on the air unattended |

## Design and background

| Page | What it covers |
|---|---|
| [design-and-prototype.md](design/design-and-prototype.md) | The design document: requirements, architecture, the bench prototype, constraints and limitations |
| [how-a-message-travels.md](design/how-a-message-travels.md) | Uplink and downlink in detail, `TX_VIA`, reading a path on aprs.fi, the link-length sweep |
| [slides/](slides/) | A talk about the project |

## This station

| Page | What it covers |
|---|---|
| [station/OPERATIONS.md](station/OPERATIONS.md) | KD3CCO-10's station log: hardware changes, outages, and which date windows are unsuitable for comparison |
