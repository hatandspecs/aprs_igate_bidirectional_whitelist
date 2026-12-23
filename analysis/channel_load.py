#!/usr/bin/env python3
"""Channel load on 144.390 MHz as this station hears it, from Dire Wolf's
console logs (`archive/frames/*.log.gz`, timestamped with -T).

Stage 1, `events`: every frame decoded here ([0.N ...] lines) and every frame
this station sent ([0L ...] lines), with its length in bytes and its airtime.

Airtime of one transmission, at 1200 baud:
    preamble (TXDELAY, flags while the transmitter keys up)   TXD seconds
  + the frame: address fields (7 B each: destination, source, each path
    entry), control and PID (2 B), information field, FCS (2 B), with
    AX.25 bit stuffing counted exactly on every byte but the FCS, whose
    value is not in the log (16 bits plus the mean stuffing rate)
  + one closing flag (8 bits)
  + tail                                                       TAIL seconds
TXDELAY and tail are set per transmitter by its owner and are not in the
frame, so they are parameters: TXD 0.30 s (the common default, and the value
IK2PIH's model uses) and TAIL 0.03 s, with --txd to test others.

Timestamps are 1 s resolution and mark when decoding finished, which is the
end of the frame; the transmission is placed on [t - airtime, t].

Usage:
  channel_load.py LOGDIR OUTDIR [--txd 0.30] [--tail 0.03]
"""
import argparse
import datetime as dt
import glob
import gzip
import os
import re

import numpy as np
import pandas as pd

BAUD = 1200
LINE = re.compile(r"^\[0(?:\.(\d)|(L)) (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[-+]\d{4})\] "
                  r"([^>\s]+)>([^:]+?):(.*)$")
HEX = re.compile(r"<0x([0-9a-fA-F]{2})>")
AUDIO = re.compile(r"^(?:Digipeater )?(\S+)(?: \(probably (\S+)\))? audio level = (\d+)")
# Dire Wolf's decoded position line, e.g. "N 40 00.0300, W 079 01.6800, 57 km/h (36 MPH)"
SPEED = re.compile(r", (\d+) km/h \(")


def info_bytes(text):
    """Dire Wolf prints unprintable bytes as <0xNN>; the rest is the byte."""
    out = bytearray()
    pos = 0
    for m in HEX.finditer(text):
        out += text[pos:m.start()].encode("utf-8", "replace")
        out.append(int(m.group(1), 16))
        pos = m.end()
    out += text[pos:].encode("utf-8", "replace")
    return bytes(out)


def stuffed_bits(data):
    """Bits on the air for `data` after AX.25 bit stuffing (LSB first)."""
    bits = 0
    ones = 0
    for byte in data:
        for i in range(8):
            bits += 1
            if (byte >> i) & 1:
                ones += 1
                if ones == 5:
                    bits += 1          # a stuffed 0
                    ones = 0
            else:
                ones = 0
    return bits


def address_field(call):
    """7 bytes: callsign shifted left one bit, padded with spaces, then SSID."""
    call = call.rstrip("*")
    base, _, ssid = call.partition("-")
    base = (base.upper() + "      ")[:6]
    out = bytes((ord(c) << 1) & 0xFE for c in base)
    s = int(ssid) if ssid.isdigit() else 0
    return out + bytes([0x60 | (s << 1)])


def frame_bytes(src, dest_path, info):
    parts = dest_path.split(",")
    calls = [parts[0], src] + parts[1:]
    addr = b"".join(address_field(c) for c in calls)
    return addr + b"\x03\xf0" + info_bytes(info)


def parse(logdir):
    rows = []
    for f in sorted(glob.glob(os.path.join(logdir, "frames-*.log.gz"))):
        with gzip.open(f, "rt", errors="replace") as fh:
            heard = None        # the "audio level" line Dire Wolf prints before a frame
            pending = None      # the last frame, until its decoded lines have passed
            for line in fh:
                if pending is not None:
                    if not line.strip():
                        pending = None
                    else:
                        sp = SPEED.search(line)
                        if sp:
                            rows[pending]["kmh"] = int(sp.group(1))
                        elif rows[pending]["desc"] is None:
                            rows[pending]["desc"] = line.strip()[:80]
                a = AUDIO.match(line)
                if a:
                    heard = (a.group(2) or a.group(1), int(a.group(3)))
                    continue
                m = LINE.match(line.rstrip("\n"))
                if not m:
                    continue
                guess, level = heard if (heard and not m.group(2)) else (None, None)
                heard = None
                _, own, ts, src, dest_path, info = m.groups()
                t = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
                body = frame_bytes(src, dest_path, info)
                path = dest_path.split(",")[1:]
                last = max((i for i, p in enumerate(path) if p.endswith("*")), default=-1)
                sender = src if (own or last < 0) else path[last].rstrip("*")
                if guess and (sender.startswith("WIDE") or sender.startswith("PA")):
                    # an alias used up without the digipeater inserting its call:
                    # Dire Wolf's guess, from the frames it has heard, of who sent it
                    sender = guess
                rows.append(dict(
                    t=t, kind="tx" if own else "rx", src=src, sender=sender,
                    relay=(not own and last >= 0), level=level, dti=info[:1], path=",".join(path), nbytes=len(body) + 2,
                    bits=stuffed_bits(body) + 16 + 8, file=os.path.basename(f),
                    kmh=None, desc=None))
                pending = len(rows) - 1
    ev = pd.DataFrame(rows)
    ev["t"] = pd.to_datetime(ev["t"], utc=True)
    # a log restart can repeat the last lines of the previous file
    ev = ev.drop_duplicates(subset=["t", "kind", "src", "sender", "nbytes", "bits"])
    return ev.sort_values("t").reset_index(drop=True)


def add_airtime(ev, txd, tail):
    ev = ev.copy()
    ev["data_s"] = ev["bits"] / BAUD
    ev["air_s"] = txd + ev["data_s"] + tail
    ev["end"] = ev["t"]
    ev["start"] = ev["t"] - pd.to_timedelta(ev["air_s"], unit="s")
    return ev


def coverage(ev, gap_min=30):
    """Stretches with no frame for gap_min minutes are logging gaps, not quiet."""
    t = ev["t"].sort_values()
    gaps = t.diff() > pd.Timedelta(minutes=gap_min)
    starts = [t.iloc[0]] + list(t[gaps])
    ends = list(t.shift(1)[gaps]) + [t.iloc[-1]]
    return pd.DataFrame({"start": starts, "end": ends})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logdir")
    ap.add_argument("outdir")
    ap.add_argument("--txd", type=float, default=0.30)
    ap.add_argument("--tail", type=float, default=0.03)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    ev = add_airtime(parse(a.logdir), a.txd, a.tail)
    ev.to_csv(os.path.join(a.outdir, "events.csv.gz"), index=False)
    cov = coverage(ev)
    cov.to_csv(os.path.join(a.outdir, "coverage.csv"), index=False)
    print(f"{len(ev)} transmissions, {ev['t'].min()} to {ev['t'].max()}")
    print(cov.assign(hours=(cov.end - cov.start).dt.total_seconds() / 3600))
    print(ev.groupby("kind")[["nbytes", "air_s"]].describe().T)


if __name__ == "__main__":
    main()
