"""Tests for ups-detect.sh, the UPS HAT detection build_pi_image.sh generates.

    python3 -m unittest test_ups_detect -v

The script is generated with `build_pi_image.sh watchdog-files`, the same text
a build writes to the card, then run against a fake /sys and /dev. Each run
samples GPIO27 for 2 s, as it does on the Pi, so this takes about 15 s.
The detection is shared with aprs-pi-digipeter's digi-hardware.
"""
import os
import subprocess
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repository root; tests/ is one level down
BASE = 512                     # the sysfs base of a 3B+ on kernel 6.6 and later
PIN = BASE + 27


def setUpModule():
    global GEN, SCRIPT, UNIT
    GEN = tempfile.TemporaryDirectory()
    subprocess.run([os.path.join(HERE, "build_pi_image.sh"), "watchdog-files", GEN.name],
                   check=True, capture_output=True)
    SCRIPT = os.path.join(GEN.name, "ups-detect.sh")
    UNIT = os.path.join(GEN.name, "igate-hardware.service")


def tearDownModule():
    GEN.cleanup()


class FakePi:
    def __init__(self, gpio=True, rtc=False, heartbeat=False):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        if gpio:
            chip = "sys/class/gpio/gpiochip512"
            self._w(f"{chip}/label", "pinctrl-bcm2835\n")
            self._w(f"{chip}/base", f"{BASE}\n")
            self._w(f"{chip}/ngpio", "54\n")
            self._w("sys/class/gpio/export", "")
            self._w(f"sys/class/gpio/gpio{PIN}/value", "0\n")
        if rtc:
            self._w("dev/rtc0", "")
        self._stop = threading.Event()
        self._thread = None
        if heartbeat:
            self._thread = threading.Thread(target=self._toggle, daemon=True)
            self._thread.start()

    def _w(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def _toggle(self):
        v = 0
        while not self._stop.is_set():
            v ^= 1
            self._w(f"sys/class/gpio/gpio{PIN}/value", f"{v}\n")
            time.sleep(0.5)

    def run(self, mode):
        env = dict(os.environ, UPS_DETECT_ROOT=self.root)
        r = subprocess.run(["bash", SCRIPT, mode], env=env, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout + r.stderr

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join()
        self.tmp.cleanup()


class UpsDetect(unittest.TestCase):
    def pi(self, **kw):
        p = FakePi(**kw)
        self.addCleanup(p.close)
        return p

    def test_unit_runs_the_script_with_the_built_mode(self):
        with open(UNIT) as f:
            unit = f.read()
        self.assertRegex(unit, r"ExecStart=/opt/\S+/ups-detect.sh (auto|yes|no)\n")
        self.assertIn("Before=igate-ups.service", unit)

    def test_bare_pi(self):
        rc, out = self.pi().run("auto")
        self.assertEqual(rc, 0)
        self.assertIn("no UPS HAT detected", out)
        self.assertIn("runs idle", out)

    def test_heartbeat_detects(self):
        rc, out = self.pi(heartbeat=True, rtc=True).run("auto")
        self.assertIn("UPS HAT detected (heartbeat on GPIO27, DS3231 at /dev/rtc0)", out)
        self.assertNotIn("WARNING", out)

    def test_clock_alone_detects_and_warns_the_monitor_cannot_act(self):
        rc, out = self.pi(rtc=True).run("auto")
        self.assertIn("UPS HAT detected (DS3231 at /dev/rtc0)", out)
        self.assertIn("cannot act", out)

    def test_yes_without_a_hat_warns(self):
        rc, out = self.pi().run("yes")
        self.assertIn("WARNING: PI_UPS = yes but no HAT detected", out)

    def test_no_with_a_hat_warns(self):
        rc, out = self.pi(rtc=True, heartbeat=True).run("no")
        self.assertIn("WARNING: PI_UPS = no", out)

    def test_no_gpio_controller_is_unknown_not_a_failure(self):
        rc, out = self.pi(gpio=False).run("auto")
        self.assertEqual(rc, 0)
        self.assertIn("could not read it", out)


if __name__ == "__main__":
    unittest.main()
