# Safety notes

This station transmits unattended. Four things are not optional.

- **Enable the radio's time-out timer.** PTT has no software backstop. On the
  FTX-1 it is a CAT command, so a dropped USB link takes the unkey with it; on a
  CM108 interface it is a GPIO pin the interface holds, so a hung host holds the
  radio keyed. The radio's own timer is the only thing that ends a stuck
  transmission. **Set it to three minutes.** On the FTX-1 it is global, applying
  to voice as well as data, so a long SSB over could be cut — invisible to APRS,
  where bursts are milliseconds. On the VX-6R it is Set Mode 67 `TOT`.
- **Keep RF out of the USB cable.** Use a well-matched antenna, sited away from
  the computer and its cabling, with a ferrite choke on the interface's leads. RF
  in the USB link resets the sound card at best and sticks the radio in transmit
  at worst.
- **`up` refuses to start without a usable audio device**, and on a CM108 radio
  without a usable PTT device. Either one missing would otherwise leave a gateway
  that looks healthy while transmitting an unmodulated carrier, or one that can
  never transmit at all.
- **A radio without CAT is only as right as its front panel.** Nothing in
  software can confirm the VX-6R is on 144.390 MHz, tuned, turned up or switched
  on. The watchdog reports RF silence; it cannot say why.

Why RF in the USB link ends in a stuck transmitter, what caused it here and what
measurements resolved it, is §14.3 of the
[design document](../design/design-and-prototype.md).
