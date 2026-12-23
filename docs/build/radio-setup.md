# Radio setup

Settings on the radio itself that the software cannot fix.

## Radio setup — the one that matters

Set the FTX-1 to **D-FM (data FM)**, not plain FM. `deploy_igate.sh up` now
enforces this over CAT on every start, and warns if the radio reports plain FM.

This is worth understanding rather than just trusting: in plain FM the radio
modulates from the **microphone input**, not the USB codec. Direwolf keys the
radio and transmits a clean carrier with nothing in it. PTT works, SWR is fine,
a signal shows on the waterfall — and no receiver on earth can decode it. It
cost most of a bring-up session to find, because every obvious diagnostic comes
back healthy.

Verified via CAT: `rigctl M FM` -> `FM`, `rigctl M PKTFM` -> `FM-D`. The
relevant settings, in the radio profile `radios/ftx1.conf`:

```
RADIO_SET_ON_UP = yes
RADIO_FREQ = 144390000
RADIO_MODE = PKTFM        # hamlib's name for the radio's FM-D
RADIO_PASSBAND = 16000
```

Also confirm the radio's **USB MOD GAIN** (under its data-mode settings) is
sane, since that governs transmit deviation from the USB audio.

### Yaesu VX-6R on a Digirig Lite

The VX-6R has no CAT port. `up` can neither set nor read its frequency, so on
every start it prints a reminder where the FTX-1 gets its `Radio: … FM-D`
readback. Plain FM is the VX-6R's only 2 m mode, so the FTX-1's D-FM trap does
not exist here; being on the wrong frequency does, and nothing will report it.

The Digirig Lite is a C-Media CM108 USB sound card with no serial port. It keys
the radio from the chip's GPIO3 pin, through Digirig's VX-6R cable. The VX-6R has
no separate PTT contact: it transmits when its mic line is pulled low through a
resistor, and the cable does that.

These settings come from Yaesu's VX-6R operating manual. Enter Set mode with
**F/W** then **0(SET)**, turn the DIAL to the item, press **0(SET)** to change it,
and **PTT** to save.

| Set Mode item | Setting | Why |
|---|---|---|
| 53 `RXSAVE` | **OFF** | The manual's packet advice: the receive battery saver's sleep cycle "may collide with the beginning of an incoming Packet transmission" |
| 67 `TOT` | on (factory: 3 minutes) | Ends a stuck transmission; see [Safety notes](../use/safety.md#safety-notes) |
| 1 `APO` | OFF (factory default) | Auto power-off would take the gateway off the air with nothing to show for it |
| 27 `HLF.DEV` | OFF | Normal ±5 kHz deviation. ON halves it |
| 70 `TXSAVE` | OFF | ON lowers transmit power after a strong received signal |
| 58 `SQL` | low | Direwolf finds packets in noise itself; a high squelch clips their start. Digirig's forum reports success with squelch fully open |
| 37 `MCGAIN` | factory `LVL 5` to start | The radio's sensitivity to the Digirig's transmit audio: a second TX level alongside `TX_AUDIO_LEVEL` |
| VOL knob | low | The receive level into the Digirig. Digirig's forum suggests the first click from off |

**The Digirig's PTT needs a udev rule** on the machine it plugs into, because a
`/dev/hidraw` node is root-only by default. `udev/99-igate-cm108.rules` gives the
`audio` group access; Quickstart C step 2 installs it, and the Pi image installs it
for you. Without it, `up` refuses to start and prints the commands.
