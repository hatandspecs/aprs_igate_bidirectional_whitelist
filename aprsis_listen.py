#!/usr/bin/env python3
"""Read-only APRS-IS listener: log every packet from one source, any gateway.

Used as a second scorer for W3YA-1 tests (2026-12-18 baud sweep). Logs in with
passcode -1, which APRS-IS treats as receive-only, and sends nothing but the
login line. Each line gets a local timestamp. The q-construct in the path names
the gateway that heard it, so a W3YA-1 relay gated by someone else shows as
`...,W3YA-1*,qAR,<gateway>:`.

  aprsis_listen.py KD3CCO-10 OUTFILE [--hours 3]
"""
import argparse, datetime, socket, time

p = argparse.ArgumentParser()
p.add_argument("src"); p.add_argument("out")
p.add_argument("--hours", type=float, default=3.0)
p.add_argument("--server", default="rotate.aprs2.net:14580")
a = p.parse_args()
host, port = a.server.split(":")
end = time.time() + a.hours * 3600
with open(a.out, "a", buffering=1, encoding="latin-1") as out:
    while time.time() < end:
        try:
            s = socket.create_connection((host, int(port)), timeout=60)
            s.sendall(f"user LISTEN1 pass -1 vers listen 0.1 filter b/{a.src}\r\n".encode())
            buf = b""
            while time.time() < end:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    out.write(datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S ")
                              + line.decode("latin-1").rstrip("\r") + "\n")
        except OSError as e:
            out.write(f"# {datetime.datetime.now():%F %T} reconnect: {e}\n")
            time.sleep(10)
