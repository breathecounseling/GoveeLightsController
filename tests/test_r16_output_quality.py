"""Round 16, output quality: what reaches the bulbs, and making problems visible.

* Output health (outhealth.py): per-box counters, status-check results, plain-words
  verdicts, the pacing verdict, masking for the Diagnostics report.
* The sender: every box's packet is built first and they go out back to back
  (send_frames), with the same bytes as before; the render loop draws each frame a few
  ms ahead and sends it on its moment, so frames leave evenly spaced whatever they cost
  to draw, never in a burst after a stall, and never after the lights were released.
* The dim floor (calibrate.py, "Flickers when dim"): steady, never dithered below it;
  0 leaves the output byte-identical; stored only when set.
* The new nudges and test colours of the guided "Make it look its best" check.
* The controller: /api/status "output", the health loop's status checks, the report
  (no full IP or MAC), the HTTP endpoints, and the phone UI at 390 px (Playwright).
"""
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import types
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_integration import Rig  # noqa: E402
from test_r12_calibration import NODE_PATH, owner_cfg  # noqa: E402

from goveelights import calibrate, outhealth  # noqa: E402
from goveelights import protocol as p  # noqa: E402
from goveelights.engine import Engine, to_device_frames  # noqa: E402
from goveelights.layout import Layout  # noqa: E402
from goveelights.output import GoveeRazerOutput, MultiOutput  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


# ================================================================ outhealth
class Counting(unittest.TestCase):
    def test_sent_skipped_errors_in_the_last_minute(self):
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        for _ in range(20):
            h.sent("A")
        h.skipped("A")
        h.error("A", "Network is unreachable")
        b = h.box("A")
        self.assertEqual((b["sent"], b["skipped"], b["errors"]), (20, 1, 1))
        self.assertEqual(b["last_error"], "Network is unreachable")
        c.t += 30
        h.sent("A")
        self.assertEqual(h.box("A")["sent"], 21)
        c.t += 45                                        # the first second is now over a minute ago
        self.assertEqual(h.box("A")["sent"], 1)
        self.assertEqual(h.box("A")["errors"], 0)

    def test_an_unknown_box_reads_as_empty(self):
        b = outhealth.OutputHealth().box("nobody")
        self.assertEqual((b["sent"], b["polls"], b["latency_ms"]), (0, 0, None))

    def test_polls(self):
        h = outhealth.OutputHealth(clock=Clock())
        for lat in (30, 50, 40):
            h.poll("A", True, lat)
        h.poll("A", False)
        h.poll("A", True, 400, retried=True)
        b = h.box("A")
        self.assertEqual((b["polls"], b["answered"], b["retried"], b["missed_in_a_row"]), (5, 4, 1, 0))
        self.assertEqual((b["latency_ms"], b["latency_max_ms"]), (130, 400))
        h.poll("A", False)
        h.poll("A", False)
        self.assertEqual(h.box("A")["missed_in_a_row"], 2)
        for _ in range(40):
            h.poll("A", True, 10)
        self.assertEqual(h.box("A")["polls"], outhealth.POLLS_KEPT)      # the last 10 minutes only

    def test_old_status_checks_expire(self):
        """Polling stops (Self-healing off, lights off, diagnostics, mapping): two misses
        from an hour ago must not keep the box red."""
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        h.poll("A", True, 30)
        h.poll("A", False)
        h.poll("A", False)
        self.assertEqual(outhealth.verdict("Accent", h.box("A"), True)[0], "bad")
        c.t += 3600
        b = h.box("A")
        self.assertEqual((b["polls"], b["answered"], b["missed_in_a_row"], b["latency_ms"]), (0, 0, 0, None))
        self.assertEqual(outhealth.verdict("Accent", b, True)[0], "good")
        self.assertEqual(outhealth.verdict("Accent", b, False)[0], "idle")
        h.poll_window_s = 7200                           # a slow heal interval keeps them longer
        self.assertEqual(h.box("A")["missed_in_a_row"], 2)

    def test_lights_off_is_idle_even_after_missed_checks(self):
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        h.poll("A", False)
        h.poll("A", False)
        self.assertEqual(outhealth.verdict("Accent", h.box("A"), False)[0], "idle")

    def test_a_rejected_frame_clears_once_frames_go_out_again(self):
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        h.rejected("A", "razer frame needs 1..255 colours")
        b = h.box("A")
        self.assertEqual(b["rejected"], 1)
        lvl, say = outhealth.verdict("Accent", b, True)
        self.assertEqual(lvl, "bad")
        self.assertIn("refuses our frames (razer frame", say)
        h.sent("A")                                      # bulb count fixed: frames flow again
        lvl, say = outhealth.verdict("Accent", h.box("A"), True)
        self.assertEqual((lvl, say), ("good", "Accent: smooth"))

    def test_a_network_error_is_not_called_a_rejected_frame(self):
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        h.rejected("A", "razer frame needs 1..255 colours")
        h.sent("A")
        h.error("A", "Network is unreachable")
        lvl, say = outhealth.verdict("Accent", h.box("A"), True)
        self.assertEqual(lvl, "bad")
        self.assertIn("sending fails (Network is unreachable)", say)
        self.assertNotIn("refuses", say)
        h.rejected("A", "razer frame needs 1..255 colours")
        self.assertIn("refuses our frames (razer frame", outhealth.verdict("Accent", h.box("A"), True)[1])

    def test_rejected_frames_count_in_the_last_minute(self):
        c = Clock()
        h = outhealth.OutputHealth(clock=c)
        for _ in range(3):
            h.rejected("A", "too many colours")
        self.assertEqual(h.box("A")["rejected"], 3)
        c.t += 90
        self.assertEqual(h.box("A")["rejected"], 0)
        self.assertNotEqual(outhealth.verdict("Accent", h.box("A"), True)[0], "bad")

    def test_a_signal_field_is_kept_if_a_box_sends_one(self):
        h = outhealth.OutputHealth()
        h.poll("A", True, 20, status={"onOff": 1, "brightness": 100})
        self.assertIsNone(h.box("A")["signal"])
        h.poll("A", True, 20, status={"onOff": 1, "wifiRssi": -81})
        self.assertEqual(h.box("A")["signal"], -81)
        self.assertIsNone(outhealth.signal_of({"rssi": float("nan")}))

    def test_pacing(self):
        h = outhealth.OutputHealth()
        self.assertIsNone(h.pacing()["interval_ms"])
        t0 = time.perf_counter() - 10
        for k in range(100):
            h.send_round(t0 + k * 0.05 + (0.001 if k % 2 else 0), 0.1, late=(k == 50))
        pc = h.pacing()
        self.assertAlmostEqual(pc["interval_ms"], 50.0, delta=0.05)
        self.assertAlmostEqual(pc["jitter_ms"], 1.0, delta=0.05)
        self.assertEqual((pc["late"], pc["rounds"], pc["spread_max_ms"]), (1, 100, 0.1))
        lvl, say = outhealth.pacing_verdict(pc, 20)
        self.assertEqual(lvl, "good")
        self.assertIn("every 50.0 ms", say)


class Verdicts(unittest.TestCase):
    def box(self, **kw):
        b = outhealth.OutputHealth().box("x")
        b.update(kw)
        return b

    def v(self, live=True, **kw):
        return outhealth.verdict("Accent", self.box(**kw), live, kw.pop("re", 0) if "re" in kw else 0)

    def test_smooth(self):
        self.assertEqual(self.v(sent=1200, polls=10, answered=10, latency_ms=40), ("good", "Accent: smooth"))

    def test_weak_wifi_shows_as_missed_checks(self):
        lvl, say = self.v(polls=10, answered=7, latency_ms=60)
        self.assertEqual(lvl, "warn")
        self.assertIn("Wi-Fi signal weak", say)

    def test_slow_answers(self):
        lvl, say = self.v(polls=10, answered=10, latency_ms=600)
        self.assertEqual(lvl, "warn")
        self.assertIn("600 ms", say)

    def test_not_answering(self):
        lvl, say = self.v(polls=10, answered=8, missed_in_a_row=2)
        self.assertEqual(lvl, "bad")
        self.assertIn("not answering", say)

    def test_send_errors_and_rejected_frames(self):
        self.assertEqual(self.v(errors=3, last_error="No route to host")[0], "bad")
        lvl, say = self.v(rejected=1, last_reject="razer frame needs 1..255 colours")
        self.assertEqual(lvl, "bad")
        self.assertIn("bulb count", say)

    def test_dropping_out(self):
        lvl, say = outhealth.verdict("Peak", self.box(polls=5, answered=5), True, reasserts_15min=3)
        self.assertEqual(lvl, "warn")
        self.assertIn("3 times", say)
        self.assertEqual(outhealth.verdict("Peak", self.box(), True, paused=True)[0], "warn")

    def test_signal(self):
        self.assertEqual(self.v(signal=-80)[0], "warn")
        self.assertEqual(self.v(signal=-55)[0], "good")

    def test_lights_off_and_other_kinds(self):
        self.assertEqual(self.v(live=False)[0], "idle")
        self.assertEqual(outhealth.verdict("W", self.box(), True, kind="wled")[0], "good")
        self.assertEqual(outhealth.verdict("C", self.box(), True, kind="cloud")[0], "idle")

    def test_pacing_verdicts(self):
        base = {"rounds": 1200, "interval_ms": 50.0, "jitter_ms": 0.1, "worst_ms": 0.4, "late": 0,
                "spread_ms": 0.05, "spread_max_ms": 0.2}
        self.assertEqual(outhealth.pacing_verdict(base, 20)[0], "good")
        self.assertEqual(outhealth.pacing_verdict(dict(base, worst_ms=40), 20)[0], "warn")
        self.assertEqual(outhealth.pacing_verdict(dict(base, late=200), 20)[0], "warn")
        self.assertEqual(outhealth.pacing_verdict(dict(base, spread_max_ms=25), 20)[0], "warn")
        slowed = {"fps": 15.0, "configured_fps": 20.0, "slowed": True, "reason": "frames took 48 ms"}
        lvl, say = outhealth.pacing_verdict(base, 20, slowed)
        self.assertEqual(lvl, "warn")
        self.assertIn("15 fps instead of 20", say)
        self.assertEqual(outhealth.pacing_verdict(base, 20, live=False)[0], "idle")


class Masking(unittest.TestCase):
    def test_ip_and_mac(self):
        self.assertEqual(outhealth.mask_ip("192.168.1.37"), "…37")
        self.assertEqual(outhealth.mask_ip(""), "no IP")
        self.assertEqual(outhealth.mask_mac("aa:bb:cc:dd:ee:ff:11:22"), "…11:22")
        self.assertEqual(outhealth.mask_mac("AABBCCDDEEFF"), "…EEFF")
        self.assertEqual(outhealth.fmt_secs(3725), "1 h 2 min")


# ================================================================ the sender
class Lan:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def send(self, ip, msg):
        if ip in self.fail:
            raise OSError(101, "Network is unreachable")
        self.sent.append((time.perf_counter(), ip, p.encode(msg)))

    def send_razer(self, ip, pkt):
        self.send(ip, p.razer_msg(pkt))


class RawStreamer:
    """Has send_raw, like the real Streamer."""
    def __init__(self, lan, ip):
        self.lan, self.ip, self.realtime = lan, ip, True

    def send_raw(self, pkt):
        self.lan.send_razer(self.ip, pkt)


class FrameStreamer:
    """Only send_frame (older fakes, other streamers)."""
    def __init__(self, lan, ip):
        self.lan, self.ip, self.realtime = lan, ip, True

    def send_frame(self, pixels, gradient=False):
        self.lan.send_razer(self.ip, p.razer_frame_packet(pixels, gradient))


def _out(lan, streamer=RawStreamer, n=4, orders=None):
    devs = {f"M{k}": {"ip": f"10.0.0.{k}", "name": f"Box{k}", **({"color_order": orders[k]} if orders else {})}
            for k in range(n)}
    o = GoveeRazerOutput(lan, devs, streamers={m: streamer(lan, d["ip"]) for m, d in devs.items()})
    o.health = outhealth.OutputHealth()
    return o


class SendTogether(unittest.TestCase):
    def frames(self, n=4, seed=1):
        rnd = random.Random(seed)
        return {f"M{k}": [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(108)]
                for k in range(n)}

    def test_same_bytes_as_one_at_a_time(self):
        fr = self.frames()
        orders = ["RGB", "RBG", "GRB", "BGR"]
        a, b = Lan(), Lan()
        _out(a, orders=orders).send_frames(fr)
        o = _out(b, FrameStreamer, orders=orders)
        for m, px in fr.items():
            o.send_frame(m, px)
        self.assertEqual([(ip, d) for _, ip, d in a.sent], [(ip, d) for _, ip, d in b.sent])
        self.assertEqual(len(a.sent), 4)

    def test_all_boxes_within_a_fraction_of_a_millisecond(self):
        lan = Lan()
        o = _out(lan)
        spreads = []
        for k in range(30):
            del lan.sent[:]
            o.send_frames(self.frames(seed=k))
            ts = [t for t, _, _ in lan.sent]
            spreads.append((max(ts) - min(ts)) * 1000)
        spreads.sort()
        self.assertLess(spreads[len(spreads) // 2], 0.5, spreads)

    def test_unchanged_frames_are_skipped_and_counted(self):
        lan = Lan()
        o = _out(lan, n=2)
        fr = self.frames(2)
        o.send_frames(fr)
        o.send_frames(fr)
        self.assertEqual(len(lan.sent), 2)
        self.assertEqual((o.health.box("M0")["sent"], o.health.box("M0")["skipped"]), (1, 1))

    def test_one_failing_box_is_counted_and_the_others_still_go(self):
        lan = Lan(fail={"10.0.0.1"})
        o = _out(lan, n=3)
        o.send_frames(self.frames(3))
        self.assertEqual(sorted(ip for _, ip, _ in lan.sent), ["10.0.0.0", "10.0.0.2"])
        b = o.health.box("M1")
        self.assertEqual(b["errors"], 1)
        self.assertEqual(outhealth.verdict("Box1", b, True)[0], "bad")

    def test_a_frame_the_protocol_rejects_only_drops_that_box(self):
        lan = Lan()
        o = _out(lan, n=2)
        fr = self.frames(2)
        fr["M0"] = fr["M0"] * 3                           # 324 colours: more than a razer frame carries
        o.send_frames(fr)
        self.assertEqual([ip for _, ip, _ in lan.sent], ["10.0.0.1"])
        self.assertEqual(o.health.box("M0")["rejected"], 1)

    def test_multi_output_sends_the_govee_boxes_together(self):
        lan = Lan()
        g = _out(lan, n=2)

        class Other:
            def __init__(self):
                self.got = []

            def send_frame(self, run_id, px):
                self.got.append(run_id)

        w = Other()
        m = MultiOutput(g, {"W": w})
        fr = self.frames(2)
        fr["W"] = [(1, 2, 3)] * 10
        m.send_frames(fr)
        self.assertEqual(len(lan.sent), 2)
        self.assertEqual(w.got, ["W"])

    def test_multi_output_with_a_govee_output_that_only_sends_one_at_a_time(self):
        class One:
            devices = {}

            def __init__(self):
                self.got = []

            def send_frame(self, run_id, px):
                self.got.append(run_id)

        g, w = One(), One()
        MultiOutput(g, {"W": w}).send_frames({"A": [(1, 1, 1)], "B": [(2, 2, 2)], "W": [(3, 3, 3)]})
        self.assertEqual((g.got, w.got), (["A", "B"], ["W"]))


class Recorder:
    """Records when each tick's frames go out (perf_counter) and the show time they were drawn for."""
    def __init__(self):
        self.rounds = []

    def start(self, force=False):
        pass

    def stop(self):
        pass

    def send_frames(self, frames):
        self.rounds.append(time.perf_counter())

    def send_frame(self, run_id, px):
        self.rounds.append(time.perf_counter())


class Pacing(unittest.TestCase):
    """The render loop: frames leave evenly spaced, whatever each one costs to draw."""

    def engine(self, cost):
        from test_rack import house
        L = house()
        rec = Recorder()
        e = Engine(L, rec, fps=20)
        e.governor.enabled = False
        drawn = []

        class Slow:
            def render(self, t, layout, master=None, audio=None):
                drawn.append(t)
                time.sleep(cost(len(drawn)))
                return [(0.2, 0.1, 0.0)] * layout.n

            def adopt_state(self, *a, **k):
                pass

        e.scene = Slow()
        e.health = outhealth.OutputHealth()
        return e, rec, drawn

    def run_for(self, e, secs):
        e.live = True
        e.start(live=False)
        time.sleep(secs)
        e._run = False
        e._thread.join(2)

    def test_even_spacing_while_the_drawing_cost_varies(self):
        rnd = random.Random(7)
        e, rec, drawn = self.engine(lambda k: rnd.choice((0.0, 0.004, 0.012)))   # 0-12 ms to draw
        self.run_for(e, 3.0)
        iv = [(b - a) * 1000 for a, b in zip(rec.rounds[5:], rec.rounds[6:])]
        self.assertGreater(len(iv), 40)
        worst = max(abs(x - 50.0) for x in iv)
        self.assertLess(worst, 6.0, iv)                    # before: up to the 12 ms the drawing varied by
        pc = e.health.pacing()
        self.assertAlmostEqual(pc["interval_ms"], 50.0, delta=1.0)
        # each frame was drawn for the moment it went out (show time = perf time - t0)
        for t, sent in list(zip(drawn, rec.rounds))[5:]:
            self.assertAlmostEqual(t, sent - e.t0, delta=0.006)

    def test_no_burst_after_a_stall(self):
        e, rec, _ = self.engine(lambda k: 0.3 if k == 10 else 0.0)                # one frame takes 300 ms
        self.run_for(e, 1.5)
        iv = [(b - a) * 1000 for a, b in zip(rec.rounds, rec.rounds[1:])]
        self.assertGreater(min(iv), 35.0, iv)              # no catch-up frames back to back
        self.assertGreaterEqual(e.stats["late"], 1)

    def test_nothing_goes_out_after_the_lights_were_released_mid_wait(self):
        e, rec, _ = self.engine(lambda k: 0.0)
        e.live = True
        at = time.perf_counter() + 0.15
        threading.Timer(0.05, lambda: setattr(e, "live", False)).start()
        e.tick(at=at)
        self.assertEqual(rec.rounds, [])
        e.live = True
        e.tick(at=time.perf_counter() + 0.01)
        self.assertEqual(len(rec.rounds), 1)

    def test_tick_without_a_moment_sends_at_once(self):
        e, rec, _ = self.engine(lambda k: 0.0)
        e.live = True
        a = time.perf_counter()
        e.tick()
        self.assertLess(rec.rounds[0] - a, 0.05)


# ================================================================ the dim floor
def _layout():
    from test_rack import house
    return house()


class DimFloor(unittest.TestCase):
    def test_floor_zero_is_byte_identical(self):
        L1, L2 = _layout(), _layout()
        calibrate.apply_to_run(L2.runs[0], dict(calibrate.IDENTITY))
        rnd = random.Random(3)
        d1 = [[0.0, 0.0, 0.0] for _ in L1.pixels]
        d2 = [[0.0, 0.0, 0.0] for _ in L2.pixels]
        for _ in range(20):
            cols = [(rnd.random() ** 3, rnd.random() ** 3, rnd.random() ** 3) for _ in L1.pixels]
            self.assertEqual(to_device_frames(L1, cols, 2.8, d1), to_device_frames(L2, cols, 2.8, d2))
        self.assertIsNone(calibrate.pixel_floors(L2))

    def test_below_the_floor_is_steady_and_never_dithered(self):
        L = _layout()
        run = L.runs[0]
        calibrate.apply_to_run(run, dict(calibrate.IDENTITY, floor=6))
        dith = [[0.0, 0.0, 0.0] for _ in L.pixels]
        k = next(i for i, px in enumerate(L.pixels) if px.mac == run.mac)
        other = next(i for i, px in enumerate(L.pixels) if px.mac != run.mac)
        lin = lambda q: (q / 255.0) ** (1 / 2.8)                      # noqa: E731 - linear value for output level q
        seen, seen_other = set(), set()
        for f in range(12):
            cols = [(0.0, 0.0, 0.0)] * L.n
            cols[k] = (lin(4.5), lin(2.5), lin(1.4))                  # floor 6: 4.5 -> 6, 2.5 -> 0, 1.4 -> 0
            cols[other] = (lin(4.5), 0.0, 0.0)
            fr = to_device_frames(L, cols, 2.8, dith)
            seen.add(fr[run.mac][L.pixels[k].local])
            seen_other.add(fr[L.pixels[other].mac][L.pixels[other].local][0])
        self.assertEqual(seen, {(6, 0, 0)})                           # the same every frame: no flicker
        self.assertEqual(seen_other, {4, 5})                          # a run without a floor still dithers
        cols = [(0.0, 0.0, 0.0)] * L.n
        cols[k] = (lin(30), lin(6.0), 0.0)
        fr = to_device_frames(L, cols, 2.8, dith)
        self.assertEqual(fr[run.mac][L.pixels[k].local][1], 6)       # at the floor and above: as before
        self.assertIn(fr[run.mac][L.pixels[k].local][0], (29, 30, 31))

    def test_stored_only_when_set(self):
        dev = {}
        c = calibrate.write(dev, dict(calibrate.IDENTITY, brightness=0.9))
        self.assertEqual(c["floor"], 0)
        self.assertNotIn("floor", dev["calibration"])
        calibrate.write(dev, dict(calibrate.IDENTITY, floor=4))
        self.assertEqual(dev["calibration"]["floor"], 4)
        self.assertEqual(calibrate.read(dev)["floor"], 4)
        calibrate.write(dev, dict(calibrate.IDENTITY))
        self.assertNotIn("calibration", dev)
        self.assertEqual(calibrate.read({"calibration": {"floor": 99}})["floor"], 16)
        self.assertEqual(calibrate.read({"calibration": {"floor": "x"}})["floor"], 0)

    def test_from_config(self):
        cfg = owner_cfg(self, {"Accent": {"calibration": {"floor": 8}}})
        L = Layout.from_config(cfg)
        self.assertEqual({r.name: r.floor for r in L.runs}, {"Eaves": 0, "Peak": 0, "Accent": 8})


class NewNudges(unittest.TestCase):
    def cals(self, **c):
        return {"A": dict(calibrate.IDENTITY, gain=[1.0, 1.0, 1.0], **c)}

    def test_floor_and_soft_colour_nudges(self):
        self.assertEqual(calibrate.nudge(self.cals(), "A", "steadier")["A"]["floor"], 2)
        self.assertEqual(calibrate.nudge(self.cals(floor=16), "A", "steadier")["A"]["floor"], 16)
        self.assertEqual(calibrate.nudge(self.cals(floor=2), "A", "smoother")["A"]["floor"], 0)
        self.assertEqual(calibrate.nudge(self.cals(), "A", "smoother")["A"]["floor"], 0)
        self.assertEqual(calibrate.nudge(self.cals(), "A", "deeper")["A"]["gamma"], 1.05)
        self.assertEqual(calibrate.nudge(self.cals(), "A", "lighter")["A"]["gamma"], 0.95)
        self.assertEqual(calibrate.nudge(self.cals(gamma=1.6), "A", "deeper")["A"]["gamma"], 1.6)

    def test_describe(self):
        self.assertEqual(calibrate.describe(dict(calibrate.IDENTITY)), "as it came")
        self.assertEqual(calibrate.describe(dict(calibrate.IDENTITY, brightness=0.85, floor=4)),
                         "brightness 85%, dim floor 4")

    def test_test_colours(self):
        for k in calibrate.SWATCHES:
            Scene.from_dict(calibrate.swatch_scene(k))            # every test colour is a valid scene
        sc = Scene.from_dict(calibrate.swatch_scene("dim"))
        L = _layout()
        lv = [max(sc.render(t / 4, L)[0]) for t in range(25)]
        self.assertLess(min(lv), 0.02)                            # fades down to off
        self.assertLess(max(lv), 0.4)                             # and only up to about a third


# ================================================================ the controller
class ControllerHealth(unittest.TestCase):
    def rig(self):
        r = Rig(self, datetime(2026, 12, 13, 18, 0).astimezone(), {"schedule": {"enabled": False}})
        return r, r.ctl

    def test_status_has_output_health(self):
        r, ctl = self.rig()
        ctl.play_preset("warm-white")
        ctl.set_live(True)
        o = ctl.status()["output"]
        self.assertEqual([b["name"] for b in o["boxes"]], [x.name for x in ctl.engine.layout.runs])
        self.assertTrue(all(b["level"] in ("good", "warn", "bad", "idle") for b in o["boxes"]))
        self.assertTrue(all(b["ip"].startswith("…") for b in o["boxes"]))
        json.dumps(o)

    def test_health_loop_records_status_checks(self):
        r, ctl = self.rig()
        ctl.set_live(True)
        runs = ctl.engine.layout.runs
        ctl.engine.output.devices = {x.mac: ctl.cfg.devices[x.mac] for x in runs}
        ips = {ctl.cfg.devices[x.mac]["ip"]: x.mac for x in runs}
        weak = ctl.cfg.devices[runs[2].mac]["ip"]
        calls = []

        def status(ip, timeout=1.5):
            calls.append(ip)
            if ip == weak and len(calls) % 2:                    # the Accent misses some first answers
                return None
            return {"onOff": 1, "brightness": 100, "latency_ms": 420 if ip == weak else 35}

        ctl.lan = types.SimpleNamespace(status=status)
        rounds = iter([False] * 6 + [True])
        ctl._stop = types.SimpleNamespace(wait=lambda s: next(rounds))
        ctl._health_loop()
        o = ctl.output_health()
        by = {b["name"]: b for b in o["boxes"]}
        self.assertEqual(by[runs[0].name]["polls"], 6)
        self.assertEqual(by[runs[0].name]["latency_ms"], 35)
        self.assertEqual(by[runs[2].name]["latency_ms"], 420)
        self.assertEqual(by[runs[2].name]["level"], "warn")
        self.assertIn("slow to answer", by[runs[2].name]["say"])
        self.assertEqual(set(ips), set(calls))

    def test_report_has_everything_and_nothing_private(self):
        r, ctl = self.rig()
        mac = ctl.engine.layout.runs[1].mac
        ctl.calibrate({"mac": mac, "brightness": 0.8, "floor": 4})
        ctl.play_preset("warm-white")
        ctl.set_live(True)
        ctl.cfg.data.setdefault("server", {})["remote_url"] = "https://lights.example.org"
        ctl.outhealth.error(ctl.engine.layout.runs[0].mac, "No route to host")
        txt = ctl.report()
        for x in ctl.engine.layout.runs:
            self.assertIn(x.name, txt)
            self.assertNotIn(x.mac, txt)
            self.assertNotIn(ctl.cfg.devices[x.mac]["ip"], txt)
        self.assertNotIn("example.org", txt)
        self.assertNotRegex(txt, r"\d+\.\d+\.\d+\.\d+")
        for s in ("Frame rate:", "Pacing:", "Boxes:", "brightness 80%, dim floor 4", "No route to host",
                  "colour order R-G-B", "gamma"):
            self.assertIn(s, txt)

    def test_floor_through_the_api(self):
        r, ctl = self.rig()
        mac = ctl.engine.layout.runs[2].mac
        ctl.calibrate({"mac": mac, "nudge": "steadier"})
        self.assertEqual(ctl.calibrations()[mac]["floor"], 2)
        self.assertEqual(ctl.engine.layout.run(mac).floor, 2)
        self.assertEqual(ctl.cfg.devices[mac]["calibration"]["floor"], 2)
        ctl.calibrate({"mac": mac, "floor": 10})
        self.assertEqual(ctl.engine.layout.run(mac).floor, 10)
        ctl.calibrate({"mac": mac, "reset": True})
        self.assertEqual(ctl.engine.layout.run(mac).floor, 0)

    def test_the_dim_test_colour_plays(self):
        r, ctl = self.rig()
        ctl.play_preset("warm-white")
        ctl.set_live(True)
        res = ctl.match("start", "dim")
        self.assertEqual(res["color"], "dim")
        self.assertEqual(ctl.engine.overlays["match"][0].layers[0].effect, "breathe")
        ctl.match("color", "soft")
        self.assertEqual(ctl.engine.overlays["match"][0].layers[0].effect, "solid")
        ctl.match("stop")


class Endpoints(unittest.TestCase):
    def test_report_and_output(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = Rig(self, datetime(2026, 12, 13, 18, 0).astimezone(), {"schedule": {"enabled": False}})
        srv = Server(("127.0.0.1", 0), make_handler(r.ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}/api/"
        with urllib.request.urlopen(base + "report", timeout=5) as resp:
            self.assertTrue(resp.headers["Content-Type"].startswith("text/plain"))
            self.assertIn("Boxes:", resp.read().decode())
        with urllib.request.urlopen(base + "output", timeout=5) as resp:
            self.assertIn("pacing", json.loads(resp.read()))


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
class InTheBrowser(unittest.TestCase):
    def test_phone_width(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = Rig(self, datetime(2026, 12, 13, 18, 0).astimezone(), {"schedule": {"enabled": False}})
        ctl = r.ctl
        ctl.play_preset("warm-white")
        ctl.set_live(True)
        runs = ctl.engine.layout.runs
        oh = ctl.outhealth
        t0 = time.perf_counter() - 30
        for k in range(600):
            oh.send_round(t0 + k * 0.05, 0.06)
        for x in runs:
            for _ in range(40):
                oh.sent(x.mac)
            for _ in range(8):
                oh.poll(x.mac, True, 30 if x is not runs[2] else 90)
        for _ in range(3):
            oh.poll(runs[2].mac, False)                       # the Accent misses a few checks
        oh.poll(runs[2].mac, True, 120)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_output_quality.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", os.environ.get("OQ_SHOTS", "")],
                             capture_output=True, text=True, timeout=180, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [])
        self.assertEqual(out["small"], [])
        self.assertEqual(out["steps"], ["health", "report", "guided"])
        lv = {b[1].split(":")[0]: b[0] for b in out["boxes"]}
        self.assertIn("good", lv[runs[0].name])
        self.assertIn("warn", lv[runs[2].name])
        self.assertIn("Even", out["pace"])
        self.assertNotRegex(out["report"], r"\d+\.\d+\.\d+\.\d+")
        self.assertEqual(out["swatches"], ["gold", "warm", "cool", "soft", "dim"])
        self.assertEqual(out["nudges"], [[], ["brighter", "dimmer"], ["warmer", "cooler"], ["deeper", "lighter"],
                                         ["steadier"]])
        self.assertEqual(out["afterSteadier"], ["Flickers when dim", "Smoother again"])
        self.assertIsNone(out["matchAfter"])                      # Done ends the test colour
        self.assertEqual([c["brightness"] for c in out["cal"]][0], 0.95)
        self.assertEqual(out["cal"][1]["gamma"], 1.05)
        self.assertEqual(out["cal"][2]["floor"], 2)
        self.assertEqual(out["defaultNudges"], ["warmer", "cooler", "brighter", "dimmer"])
        self.assertTrue(out["goVisible"])
        self.assertEqual(ctl.playing["id"], "warm-white")


if __name__ == "__main__":
    unittest.main()
