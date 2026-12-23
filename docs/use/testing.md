# Testing it on the air

Proving both directions work, including the aprs.wiki SMS gateway.

## Testing it

**1. Is it receiving?** Run `monitor` and wait for `RF RX` lines. If none appear
while there's audible activity, the RX gain is too low (see Audio levels below).

**2. Is it transmitting a decodable signal?** The best test needs no second
radio — send a packet with a digipeat path and see if a digipeater repeats it
back to you:

```bash
# Requires KISS_PORT = 8001 in igate.conf (default 0 = off), then a restart.
echo 'KD3CCO-10>APDW18,WIDE1-1,WIDE2-1::KD3CCO-7 :test{01' \
  | docker exec -i aprs-igate kissutil      # docker mode
echo 'KD3CCO-10>APDW18,WIDE1-1,WIDE2-1::KD3CCO-7 :test{01' \
  | kissutil                                # bare-metal mode
```

Set `KISS_PORT` back to `0` when you're done — see Local control ports below.

Watch `monitor`. You'll see `TX LOCAL` immediately. If within ~30 seconds you
also see the same message come back as `RF RX` or `IS GATED` with a digipeater
in the path (e.g. `W3YA-1,WIDE1*`), **your signal is good** — a real station
decoded and repeated it. That is the strongest single proof available.

> Use your own callsign or SSID in test packets. Never put another operator's
> callsign in a packet you transmit.

**3. Is the whitelist working?** Watch for `IS DROP` lines — those are packets
that arrived and were correctly refused. Seeing them is the whitelist working.

**4. Full round trip.** Text `@KD3CCO-7 <message>` to the aprs.wiki SMS gateway
at `866-352-4096`. It should appear as `IS GATED`. From RF, address a message to
`SMS` with body `@<your-number> <message>`. Both directions need the phone number
opted in first — see below.

### Using the aprs.wiki SMS gateway

The gateway that bridges APRS messages and cell phone SMS is run by NA7Q and
documented at <https://aprs.wiki/>. On the air it answers to the callsign `SMS`.
From a phone it is reached by texting `866-352-4096`.

**Do not follow guides that point at SMSGTE.** That is a different, earlier
service, unrelated to this one. It shut down over spam and carrier-regulation
problems, its domain has since lapsed and now serves unrelated commercial
content, and a surprising number of tutorials still link to it.

#### Every phone number must opt in first

This is a carrier requirement, not an APRS one, and it is the step most likely to
be missed: *"All SMS users are required to opt-in due to carrier regulations used
by this service."* A message to a number that has not opted in is simply not
delivered, and **nothing reports an error** — not the gateway, not your iGate,
not the monitor. From this end it looks exactly like a radio path problem.

1. Open <https://aprs.wiki/> in a browser. The opt-in box is on the front page.
2. Enter the phone number in the digit count for its country: **10 digits** for
   the US, Puerto Rico and Canada, 11 for Australia, 12 for the UK. No leading
   `1`, no punctuation.
3. Press **Opt-In**.

Repeat for every phone that will exchange messages with a radio — yours, and
anyone else's who agrees to it. Opting in is consent to receive messages from
APRS and Winlink users of the service.

To reverse it, use the **Opt-Out** box on the same page, or text `STOP` to the
gateway from the phone itself. Either works at any time.

The service covers the USA, Puerto Rico, Canada, Australia and the UK for APRS;
its Winlink side is US and Canada only.

#### Sending in each direction

| Direction | What to send | Where |
|---|---|---|
| Phone to radio | `@KD3CCO-7 your message` | text to `866-352-4096` |
| Radio to phone | `@2125550123 your message` | APRS message to `SMS` |

The recipient's callsign must be on this gateway's whitelist for the phone-to-
radio direction to reach RF — that is the whole point of this project.

#### Aliases, so a phone number is not broadcast every time

An APRS message is transmitted in the clear and archived publicly and
permanently — aprs.fi keeps it, indexed and searchable. Addressing a phone by
raw number therefore publishes that number, paired with your callsign and a
timestamp, on every message you send. The service supports aliases to avoid
this, managed entirely over the air by messaging `SMS`:

```
#alias #add wife 2125550123        create the alias
@wife heading home, 20 minutes     use it, no number on the air
#alias #remove wife 2125550123     delete it
```

The gateway answers `Alias Added.` on success, so the command is confirmed
rather than silent — which matters here, because almost nothing else on this
path reports anything when it fails.

Alias management takes **10-digit numbers only** — do not prefix with `1`. UK
numbers use 12 digits.

Note what this does and does not buy you. The number still crosses the air once,
in the clear, in the `#alias #add` message itself, and that packet is archived
like any other. What you get is one exposure instead of one per message. If even
that matters, the alias can be created from the phone side by texting the same
command to the gateway, which never puts it on RF at all.

#### Other commands worth knowing

| Send to `SMS` | Does |
|---|---|
| `APRSM` | Deliver any messages that were missed while you were off the air |
| `del` | Discard the missed-message queue |
| `ALLMSG` | Check SMS and mail queues together |

Putting `APOSMS` in a beacon's status or comment text makes the gateway deliver
queued messages automatically, about every ten minutes.
