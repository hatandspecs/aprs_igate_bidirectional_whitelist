# How a message travels

The uplink and downlink paths in detail, what `TX_VIA` changes, and how to read a path on aprs.fi.

## Appendix — How a message travels

The two directions are not symmetric, and the asymmetry decides how far the
station works. Understanding it is the difference between "it works at the house"
and "it works across town".

### Radio → APRS-IS → phone (the uplink)

```mermaid
flowchart LR
  HT["FT5DR<br/>KD3CCO-7"] -- "WIDE1-1,WIDE2-1" --> D["W3YA-1 digipeater<br/>49 W, 640 ft"]
  HT -. "direct, when close" .-> G1
  D --> G1["this station<br/>KD3CCO-10"]
  D --> G2["W3TM-10"]
  D --> G3["N3TJJ-13"]
  G1 --> IS["APRS-IS"]
  G2 --> IS
  G3 --> IS
  IS --> SMS["SMS gateway"]
  SMS --> P["phone"]
```

The handheld transmits with a digipeat path. A digipeater repeats it from a
mountaintop, and **any** iGate within earshot of that repeat can gate it up —
whichever one gets there first, with the rest dropped as duplicates. This station
is one of many and is not required.

Observed, with three different gateways carrying the same handheld on one
morning:

```
qAR,KD3CCO-10      this station, when the handheld was close
qAR,W3TM-10        3.5 miles away, when it was not
qAR,N3TJJ-13       73 miles away, via the digipeater
```

That redundancy is why this direction is reliable.

### Phone → APRS-IS → radio (the downlink)

```mermaid
flowchart LR
  P["phone"] --> SMS["SMS gateway"]
  SMS --> IS["APRS-IS"]
  IS --> GW["this station<br/>KD3CCO-10<br/>the only way down"]
  GW -- "direct" --> HT["FT5DR<br/>KD3CCO-7"]
  GW -- "WIDE1-1" --> D["W3YA-1 digipeater"]
  D --> HT
  G2["W3TM-10"] -. "receive only:<br/>cannot help here" .-> IS
```

There is less redundancy here than on the uplink, but it is not zero.
Corrected 2026-11-14: messages addressed to KD3CCO-7 were observed being gated
to RF independently by KB2WAC-1, N3TJJ-7, N3DXC-2 and N3TJJ-13, each named
before the `*` inside its own third-party header. Whitelisting is not what
another gateway needs; having heard the addressee is enough. What remains true
is that only a **transmitting** iGate can put an APRS-IS message onto RF, and
that this one is the only one tuned for these callsigns whitelisted. Everything
depends on one station's transmitter.

Three things must all be true:

1. **This station does not require having heard the addressee.** Corrected
   2026-11-14: it gated messages to KD3CCO-7 through six days of that radio
   being switched off, and gated test frames to KD3CCO-9, an SSID it has never
   heard at all. The paragraph below describes the standard iGate rule, which
   is worth knowing for other gateways, and is not what this one does. Dire
   Wolf follows the standard iGate rule of only gating a message down to a
   station it knows is local — otherwise every gateway on the continent would
   transmit every message. Out of receive range means out of transmit
   consideration, path or no path.
2. **The transmission must reach the digipeater**, if the handheld is beyond
   direct range.
3. **The digipeater must repeat it**, which it only does for a packet that
   carries a path it answers to.

### What `TX_VIA` changes

`TX_VIA` sets the digipeat path on gated messages, rendering as Dire Wolf's
`IGTXVIA`. `BEACON_VIA` sets it on the beacon, rendering as the beacon's `via=`.
They are separate because their volumes differ by two orders of magnitude: a
beacon goes out every `BEACON_EVERY` forever, while a gated message to a
whitelisted station may be a few times a month. Reach worth buying for the
message is not worth buying 1,400 times a month for the beacon.

**Blank is direct-only.** A packet with no path is a packet no digipeater will
repeat, because it was not asked to. Downlink coverage is then exactly this
station's own footprint, however good the digipeater on the hill is. A handheld
gateway covers its own neighborhood, while its *receive* coverage spans several
states because it hears everyone else's repeats.

**`TX_VIA = WIDE1-1`** gives the downlink the same relay the uplink already
uses. One hop, and it is **not** what this station runs: the deployed value is
`WIDE1-1,WIDE2-2`, and on 2026-11-14 the second slot is what carried an
acknowledgement to the handheld. KE4MHE-10 took the first hop and W3YA-1 the
second, which a single-slot path could not have offered. Treat one hop as the
polite default and two as the one that has been observed to deliver.

**A second slot is how a distant digipeater gets used at all.** Measured here
over 112 beacons on a single `WIDE1-1`: the near digipeater 3.5 miles away took
28 repeats, the mountain-top one 6.4 miles away took 14. Those are hearing
rates and not a race — with one hop offered, every digipeater that hears the
original repeats it — so naming the mountain explicitly would have traded the
station that hears this one most often for the one that covers the most ground,
and made the gateway quieter. What reaches the mountain is `WIDE1-1,WIDE2-1`:
the near digipeater repeats, the wide-area hop survives that repeat, and the
far one takes it off a transmitter that is not fighting this station's terrain.

Extra hops are cheap on a message and expensive on a beacon, which is what
`BEACON_VIA` is for. `WIDE2-2` on a beacon really is antisocial.

```mermaid
flowchart TB
  subgraph blank["TX_VIA blank — direct only"]
    A1["gateway"] --> B1["stations within<br/>its own footprint"]
    A1 -. "no path, so<br/>never repeated" .-x C1["W3YA-1"]
  end
  subgraph wide["TX_VIA = WIDE1-1"]
    A2["gateway"] --> B2["stations within<br/>its own footprint"]
    A2 -- "WIDE1-1" --> C2["nearest digipeater<br/>that hears it"]
    C2 --> D2["everything that<br/>digipeater reaches"]
  end
  subgraph two["TX_VIA = WIDE1-1,WIDE2-1"]
    A3["gateway"] --> B3["stations within<br/>its own footprint"]
    A3 -- "WIDE1-1" --> C3["near digipeater"]
    C3 --> D3["everything it reaches"]
    C3 -- "WIDE2-1 survives<br/>the first hop" --> E3["mountain digipeater<br/>that could not hear<br/>the gateway directly"]
    E3 --> F3["everything it reaches"]
  end
```

The relay is not a fallback. The gateway transmits one packet; the digipeater
repeats it whether or not the handheld already heard the original. A nearby
station hears both copies and its TNC discards the duplicate.

### Digipeater or iGate — they are not interchangeable

| | Digipeater (W3YA-1) | iGate (this station) |
|---|---|---|
| Does | Repeats RF packets that carry a path it answers to | Bridges RF and APRS-IS |
| Connected to the internet | No | Yes |
| Can put an APRS-IS message on the air | **No** | Yes, if it transmits |
| Helps the uplink | Yes — relays to distant gateways | Yes |
| Helps the downlink | Only by repeating a gateway's transmission | It *is* the downlink |

Being within a digipeater's range does nothing for the downlink on its own. The
digipeater has no way to learn that a message is waiting on the internet.

### Reading a path off aprs.fi

Which aliases a digipeater answers to is worth confirming rather than assuming.
The cleanest evidence is one packet gated twice — once unrepeated and once after
digipeating — because the original path is then known:

```
KD3CCO-7>APY05D,WIDE1-1,WIDE2-1,qAR,KD3CCO-10             heard direct
KD3CCO-7>APY05D,W3YA-1,WIDE1,N3SNN-3,WIDE2*,qAR,N3TJJ-13  after two hops
```

Path entries are consumed left to right, so `WIDE1-1` became `W3YA-1,WIDE1` and
`WIDE2-1` became `N3SNN-3,WIDE2`. W3YA-1 answered the `WIDE1-1`. The `*` marks
the last entry used.

The `qAR,<call>` construct names the gateway that injected the packet, which is
how to tell whether this station carried a packet or a neighbor did.

### Link length sweep

`linktest_sweep.py` transmits paired short and padded frames to find the length
at which a digipeater stops repeating this station. It exists because W3YA-1
repeats this station's beacons and none of its gated IS-to-RF traffic, and the
two obvious explanations are ruled out (see AGENTS.md). Frame length against a
thin margin is what is left.

Each cycle sends a control frame at the known-good beacon length, then a test
frame at the length under examination, so a missing test echo cannot be
confused with a dead minute. Lengths are visited round-robin rather than as a
rising staircase, because a monotonic sweep confounds length with time: if
conditions sag over the run, the longest frames are the ones sent last and a
false cliff appears.

Frames are status reports, not positions, so a run does not rewrite this
station's position history. The source is this station's own callsign.

**It needs the KISS port, which is off for a reason.** `KISS_PORT` opens an
unauthenticated transmit port on `0.0.0.0`, so anything on the LAN can key the
radio under `MYCALL`. Turn it on for the run and off afterward.

**It goes in `igate.conf`, not `igate.local.conf`.** The local layer accepts
only `DEPLOY_MODE`, `RADIO`, `WEB_*`, `DEVICE_WAIT`, `RF_QUIET_MINUTES` and
hardware keys; anything else is collected and reported as "sets keys it may
not" and then ignored. `igate.conf` carries the `KISS_PORT = 0` line and its
own comment saying to set it to 8001 temporarily.

Run these on the gateway machine, which on a pi-gate means over SSH.
`analysis/` is not copied to a pi-gate, so copy the two scripts across first:
`scp analysis/linktest_sweep.py analysis/linktest_report.py igate@aprs-igate.local:aprs-igate/analysis/`
after `ssh igate@aprs-igate.local mkdir -p aprs-igate/analysis`.

```
# 1. open the port
sed -i 's/^KISS_PORT *=.*/KISS_PORT = 8001/' igate.conf
./deploy_igate.sh restart
./deploy_igate.sh config | grep -i kiss        # expect 8001

# 2. prove the encoder before transmitting 240 frames
analysis/linktest_sweep.py --self-test                # expect "self-test passed"
analysis/linktest_sweep.py --dry-run

# 3. run it (one hour cap, stops early once the answer settles)
analysis/linktest_sweep.py

# 4. independent check from Direwolf's own log
analysis/linktest_report.py

# 5. TEARDOWN, do not skip
sed -i 's/^KISS_PORT *=.*/KISS_PORT = 0/' igate.conf
./deploy_igate.sh restart
./deploy_igate.sh config | grep -i kiss        # expect 0
```

`./deploy_igate.sh config | grep -i kiss` reporting 0 is the check that the
port is really shut, not the absence of an error. On the Pi, `/opt/aprs-igate`
is an rsync'd copy rather than a git checkout, so `git diff` is not available
there as a confirmation.

The two scripts are not part of a deployed image. Copy them over the documented
way:

```
scp linktest_sweep.py linktest_report.py igate@aprs-igate.local:aprs-igate/
```

At the 30-second default this is 4 frames a minute, up to 240 in an hour. That
is a real load on a shared channel, which is why `--max-minutes` defaults to 60
and the early stop exists. `--cycle-seconds 60` halves it.

Reading the result: `informative` counts cycles whose **control** frame the
target repeated. A cycle whose control went unheard is excluded, not scored as
a failure. `blocked` needs at least `--min-informative` informative cycles with
zero test echoes; `repeated` needs two test echoes. A gated message is about
120 bytes, so that is the length the verdict turns on.

If the target repeated no control frame at all, the run says "no information"
rather than reporting a false cliff. Check for `[0L] KD3CCO-10` lines in
`./deploy_igate.sh monitor` before concluding anything from an empty table.

### The aprs.fi API, for paths this station never heard

The dated log and the text log are this station's view. A packet gated by
somebody else's iGate is absent from both. The `qAR`/`qAS` field on APRS-IS is
the complete record, and aprs.fi serves it.

The key lives in `analysis/aprsfi.secrets`, gitignored, deliberately separate from
`igate.secrets`: it is a workstation query credential, the daemon never calls
aprs.fi, and `apply_secrets` in `deploy_igate.sh` reports any key other than
`IGLOGIN_PASSCODE` as a layer warning.

```
. analysis/aprsfi.secrets
curl -s "https://api.aprs.fi/api/get?name=KD3CCO-7&what=loc&apikey=${APRSFI_API_KEY}&format=json" \
  | python3 -m json.tool
```

The `path` field on a `loc` entry is the full digipeater path with the gating
station on the end. Worked example, 2026-11-07:

```
"time":     "1794063215"    09:53:35 EST
"lasttime": "1794063351"    09:55:51 EST
"path":     "W3YA-1,WIDE1,N3DXC-2,WIDE2*,qAS,K3MJW-10"
```

**The path belongs to one packet, the one at `lasttime`, and it is whichever
duplicate APRS-IS kept.** It is not a statement about which stations heard the
transmission. This station's own dated log has KD3CCO-7 copied DIRECT at
09:53:35, 09:54:35 and 10:48:01 that same morning, and has no entry at all for
09:55:51. A handheld asking for two hops reaches APRS-IS several times over
different paths, and `path` reports one of them. Check the dated log before
drawing any coverage conclusion from it.

**What the API will not do:**

- **No position history.** `what=loc` returns the *last* position per station,
  so one path sample, not a morning of them. Use the dated log for a series.
- **`what=msg` filters on `dst` only.** Messages *to* a station are one query;
  messages *from* one cannot be isolated, and `dst=<gateway>` returns that
  gateway's last ten messages globally, which is other operators' traffic.
- **Ten entries per message query**, most recent first.

**Retry count is the ack signal.** The SMS gateway resends until an ack comes
back, so a message that appears once was acknowledged and one that appears six
times was not. That is readable without any access to the handheld.

**Phone numbers.** SMS-gateway messages carry them in the message body. Redact
before pasting output anywhere, including into this repository.

### Symptoms of a direct-only downlink

* Messages sent **from** the handheld arrive reliably from anywhere in the area.
* Messages sent **to** the handheld arrive only close to the gateway.
* The sending service retries repeatedly, because no acknowledgement comes back.
* `IS GATED` appears in the monitor and `[0L]` in the log — the gateway really is
  transmitting. Nothing is receiving it.

The gateway looks healthy throughout, because it is.

## License

MIT — see [LICENSE](../../LICENSE). Use it, change it, no warranty.
