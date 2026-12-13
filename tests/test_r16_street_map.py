"""Map from the street (goveelights/streetmap.py, More -> Map from the street): mapping the
house without a clear camera view. Landmarks marked with a bright marker bulb, bulbs evenly
spaced between them, tape readings, photo taps and camera-mapped parts combined in one fit,
with per-section confidence, Use this map and Undo last. Nothing changes on the house until
the owner applies a map."""
import copy
import json
import math
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_integration import Rig  # noqa: E402

from goveelights import streetmap as sm  # noqa: E402
from goveelights.config import Config  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOUSE = ROOT / "layouts" / "house.json"
FT = 10 / 12                     # feet per bulb spacing in these made-up houses (10 in spacing)


def config(path=HOUSE, tmp=None) -> Config:
    tmp = tmp or Path(tempfile.mkdtemp())
    c = Config(Path(tmp) / "c.json")
    c.import_layout(path, create_missing=True)
    return c


def lm(c, L, run, bulb0):
    return next(x for x in sm.landmarks(c, L) if x["run"] == run and x["bulb0"] == bulb0)


def applied_layout(c, L, f=None) -> Layout:
    """The layout 'Use this map' would give (without a controller)."""
    p = sm.plan(c, L, f)
    c2 = copy.deepcopy(c.data)
    for mac, kn in p["geometry"].items():
        c2["devices"][mac]["geometry"] = kn
    if p["aspect"]:
        c2["devices"][p["aspect"]["mac"]]["aspect"] = p["aspect"]["new"]
    fake = type("C", (), {"devices": c2["devices"], "data": c2})()
    return Layout.from_config(fake)


def ranch(tmp) -> Config:
    """A stranger's house: one long run (150 bulbs, the last 6 coiled up behind the gutter)
    along a ranch roof with one low gable over the door, wired right to left, and a garage
    strip with no drawing yet."""
    c = Config(Path(tmp) / "ranch.json")
    c.devices["roofline-box"] = {
        "name": "Roofline", "pixel_count": 150, "order": 0, "reversed": True, "hidden": [144, 145, 146, 147, 148, 149],
        "geometry": [[0, 100, 0], [60, 40, 0], [75, 28, 9], [90, 16, 0], [143, -37, 0]]}
    c.devices["garage-box"] = {"name": "Garage", "pixel_count": 50, "order": 1, "geometry": []}
    c.save()
    return c


# ================================================================== lengths
class Lengths(unittest.TestCase):
    def test_tape_readings(self):
        for text, ft in (("24", 24), ("24.5", 24.5), ("24' 6\"", 24.5), ("24 ft 6 in", 24.5), ("24'6", 24.5),
                         ("6 in", 0.5), ("7.5 m", 7.5 * 3.28084), ("750 cm", 7.5 * 3.28084), ("24,5", 24.5),
                         ("24′ 6″", 24.5)):
            self.assertAlmostEqual(sm.parse_length(text), ft, places=4, msg=text)
        self.assertAlmostEqual(sm.parse_length("10", "in"), 10 / 12)      # a bulb spacing is in inches
        for bad in ("", "lots", "24 furlongs", "-3", "0", "5000"):
            with self.assertRaises(ValueError, msg=bad):
                sm.parse_length(bad)

    def test_say_length(self):
        self.assertEqual(sm.say_length(24.5), "24' 6\"")
        self.assertEqual(sm.say_length(20.0), "20'")
        self.assertEqual(sm.say_length(10 / 12), "10 in")
        self.assertEqual(sm.say_length(19.99), "20'")


# ================================================================== landmarks
class Landmarks(unittest.TestCase):
    def test_this_house_names_its_corners(self):
        c = config()
        L = Layout.from_config(c)
        ls = sm.landmarks(c, L)
        names = {(x["run"], x["bulb0"]): x["name"] for x in ls if x["offer"]}
        self.assertEqual(names[("Eaves", 30)], "Front gable: right (north) foot")
        self.assertEqual(names[("Eaves", 42)], "Front gable: the top")
        self.assertEqual(names[("Accent", 23)], "Porch: left (south) end")
        self.assertEqual(names[("Accent", 49)], "Garage peak: the top")
        self.assertEqual(names[("Peak", 26)], "Zigzag bottom row: right (north) end")
        # every knot of the drawing is a landmark (so nothing moves until marked); the ones
        # house.json doesn't name are shape points, not offered
        self.assertEqual(sorted(x["bulb0"] for x in ls if x["run"] == "Accent"), [0, 4, 23, 24, 40, 41, 49, 58, 59])
        self.assertFalse(next(x for x in ls if x["run"] == "Accent" and x["bulb0"] == 4)["offer"])
        # the Peak is a zigzag: six rows, bottom first
        rows = {x["bulb0"]: x["row"] for x in ls if x["run"] == "Peak"}
        self.assertEqual((rows[0], rows[26], rows[27], rows[98], rows[107]), (0, 0, 1, 5, 5))
        # no hidden bulb is a landmark (Eaves ends at 92, the Accent at 59)
        self.assertEqual(max(x["bulb0"] for x in ls if x["run"] == "Eaves"), 92)
        self.assertEqual(max(x["bulb0"] for x in ls if x["run"] == "Accent"), 59)

    def test_measurements_of_this_house(self):
        c = config()
        L = Layout.from_config(c)
        ids = [m["id"] for m in sm.measures(c, L)]
        for want in ("north-wall", "gable-width", "gable-height", "porch", "garage", "zigzag-height", "zigzag-width",
                     "spacing"):
            self.assertIn(want, ids)

    def test_a_strangers_house_gets_plain_names(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        c = ranch(tmp)
        L = Layout.from_config(c)
        ls = sm.landmarks(c, L)
        self.assertEqual([x["bulb0"] for x in ls], [0, 60, 75, 90, 143])        # 143: the last bulb you can see
        names = [x["name"] for x in ls]
        self.assertEqual(names[0], "Roofline: bulb 1 end (next to the box)")
        self.assertEqual(names[2], "Roofline: top of a peak")
        self.assertEqual(names[-1], "Roofline: far end")
        self.assertTrue(all(x["offer"] for x in ls))
        # the garage strip has no drawing: no landmarks, and the summary says what to do
        self.assertFalse([x for x in ls if x["run"] == "Garage"])
        v = sm.view(c, L)
        g = next(r for r in v["runs"] if r["name"] == "Garage")
        self.assertTrue(g["nodrawing"])
        self.assertTrue(any("Garage: no drawing yet" in t for t in v["summary"]))
        ms = sm.measures(c, L)
        self.assertTrue(any(m["kind"] == "dy" and "top of a peak" in m["name"] for m in ms))
        self.assertTrue(any(m["kind"] == "pitch" for m in ms))

    def test_camera_mapped_run_gives_its_corners(self):
        """A run the camera mapped has a knot per bulb: its landmarks are the corners."""
        c = config()
        L = Layout.from_config(c)
        r = L.run("Eaves")
        pos = r.positions()
        d = c.devices[r.mac]
        d["geometry"] = [[k, round(pos[k][0], 3), round(pos[k][1], 3)] for k in range(r.count)]
        c.data.pop("street_map", None)
        L = Layout.from_config(c)
        got = [x["bulb0"] for x in sm.landmarks(c, L) if x["run"] == "Eaves"]
        for k in (0, 30, 42, 53, 71, 81, 92):
            self.assertTrue(any(abs(g - k) <= 1 for g in got), (k, got))
        self.assertLessEqual(len(got), 12)
        self.assertEqual(sm.camera_ranges(d, r), [[0, 95]])

    def test_outline_is_frozen(self):
        """The landmarks keep their ids after a map rewrites the shape."""
        c = config()
        L = Layout.from_config(c)
        before = [x["id"] for x in sm.landmarks(c, L)]
        eaves = L.run("Eaves")
        c.devices[eaves.mac]["geometry"] = [[0, 5, 0], [95, -90, 0]]
        L = Layout.from_config(c)
        self.assertEqual([x["id"] for x in sm.landmarks(c, L)], before)


# ================================================================== marks
class Marks(unittest.TestCase):
    def setUp(self):
        self.c = config()
        self.L = Layout.from_config(self.c)

    def test_refused_marks(self):
        c, L = self.c, self.L
        foot, top = lm(c, L, "Eaves", 30), lm(c, L, "Eaves", 42)
        sm.set_mark(c, L, foot["id"], 31)
        with self.assertRaisesRegex(ValueError, "out of order"):
            sm.set_mark(c, L, top["id"], 20)               # the top can't come before the foot
        with self.assertRaisesRegex(ValueError, "already marked"):
            sm.set_mark(c, L, top["id"], 31)
        with self.assertRaisesRegex(ValueError, "hidden"):
            sm.set_mark(c, L, lm(c, L, "Eaves", 92)["id"], 94)
        with self.assertRaisesRegex(ValueError, "bulbs 1 to 96"):
            sm.set_mark(c, L, top["id"], 200)
        with self.assertRaisesRegex(ValueError, "reload"):
            sm.set_mark(c, L, "nope#3", 3)
        sm.set_mark(c, L, foot["id"], None)                # clear
        self.assertEqual(sm.state(c)["marks"], {})

    def test_unmarked_corners_follow_their_marked_neighbours(self):
        c, L = self.c, self.L
        sm.set_mark(c, L, lm(c, L, "Eaves", 0)["id"], 0)
        sm.set_mark(c, L, lm(c, L, "Eaves", 30)["id"], 32)       # the box has 2 extra bulbs on the north wall
        b = sm.estimate_bulbs(sm.landmarks(c, L), sm.state(c)["marks"])
        e = {x["bulb0"]: b[x["id"]] for x in sm.landmarks(c, L) if x["run"] == "Eaves"}
        self.assertEqual((e[0], e[30], e[42], e[53], e[71]), (0, 32, 44, 54, 72))   # the shift fades out towards the last bulb
        self.assertEqual(e[92], 92)                         # never past the last bulb you can see
        p = {x["bulb0"]: b[x["id"]] for x in sm.landmarks(c, L) if x["run"] == "Peak"}
        self.assertEqual(p[26], 26)                         # other runs: as drawn

    def test_between_two_marks_the_bulbs_are_evenly_spaced_on_a_straight_line(self):
        c, L = self.c, self.L
        sm.set_mark(c, L, lm(c, L, "Eaves", 30)["id"], 31)
        sm.set_mark(c, L, lm(c, L, "Eaves", 42)["id"], 44)      # 13 bulbs up the gable's north slope
        L2 = applied_layout(c, L)
        pos = L2.run("Eaves").positions()
        a, b = pos[31], pos[44]
        for k in range(32, 44):
            f = (k - 31) / 13
            self.assertAlmostEqual(pos[k][0], a[0] + f * (b[0] - a[0]), places=6)
            self.assertAlmostEqual(pos[k][1], a[1] + f * (b[1] - a[1]), places=6)
        # the corner sits where the drawing had the corner: the marked bulb moved onto it
        self.assertAlmostEqual(pos[31][0], -30.0, delta=1.2)   # a 13-bulb slope drawn 11 long: both ends give a little
        self.assertAlmostEqual(pos[44][1], 5.76, delta=1.2)

    def test_nothing_marked_changes_nothing(self):
        c, L = self.c, self.L
        f = sm.fit(c, L)
        self.assertEqual(sm.plan(c, L, f), {"geometry": {}, "aspect": None, "zones": []})
        for x in sm.landmarks(c, L):                       # the fit gives the drawing back
            self.assertAlmostEqual(f["points"][x["id"]][0], x["x0"], places=6)
            self.assertAlmostEqual(f["points"][x["id"]][1], x["y0"], places=6)
        L2 = applied_layout(c, L, f)
        self.assertEqual([(p.x, p.y) for p in L2.pixels], [(p.x, p.y) for p in L.pixels])
        self.assertTrue(all(s["grade"] == "rough" and s["source"] == ["drawing only"] for s in f["sections"]))


# ================================================================== the fit
class Fit(unittest.TestCase):
    def setUp(self):
        self.c = config()
        self.L = Layout.from_config(self.c)

    def mark_all(self, run, shift=0):
        c, L = self.c, self.L
        for x in sm.landmarks(c, L):
            if x["run"] == run and x["offer"]:
                sm.set_mark(c, L, x["id"], min(x["bulb0"] + shift, x["hi"]) if x["bulb0"] else 0)

    def tape_gables(self):
        """Tape the gables' heights and widths as drawn (bulb spacing 10 inches)."""
        c, L = self.c, self.L
        pts = {x["id"]: (x["x0"], x["y0"]) for x in sm.landmarks(c, L)}
        tape = {"spacing": "10 in"}
        for m in sm.measures(c, L):
            if m["id"] in ("gable-width", "gable-height", "south-gable-width", "south-gable-height"):
                (ax, ay), (bx, by) = pts[m["a"]], pts[m["b"]]
                d = abs(by - ay) if m["kind"] == "dy" else abs(bx - ax) if m["kind"] == "dx" else math.hypot(bx - ax, by - ay)
                tape[m["id"]] = f"{d * 10 / 12:.2f}'"
        self.assertEqual(sm.set_measures(c, L, tape), [])

    def test_marked_run_is_spot_on_and_the_rest_says_guess(self):
        self.mark_all("Eaves")
        f = sm.fit(self.c, self.L)
        eaves = {s["name"]: s["grade"] for s in f["sections"] if s["run"] == "Eaves"}
        # marks pin the level stretches; a gable's height is still the drawing's word
        self.assertEqual((eaves["North wall"], eaves["Front eave"]), ("good", "good"), eaves)
        self.assertNotIn("rough", eaves.values(), eaves)
        acc = [s for s in f["sections"] if s["run"] == "Accent"]
        self.assertTrue(all(s["grade"] == "rough" for s in acc))
        v = sm.view(self.c, self.L, f)
        self.assertRegex(v["summary"][0], r"^Eaves: \d+% spot on, the rest close \(by landmarks\)\.$")
        self.assertEqual(v["summary"][2], "Accent: still the drawing's guess.")
        self.assertEqual(f["problems"], [])
        # the tape on the gables settles them
        self.tape_gables()
        f = sm.fit(self.c, self.L)
        eaves = [s for s in f["sections"] if s["run"] == "Eaves"]
        self.assertNotIn("rough", [s["grade"] for s in eaves])
        before = {s["name"]: s["err"] for s in sm.fit(config(), self.L)["sections"]}   # nothing at all
        for s in eaves:
            self.assertLess(s["err"], 1.0, s)
            self.assertLess(s["err"], before.get(s["name"], 99), s)
        self.assertEqual(f["problems"], [])

    def test_a_longer_north_wall_moves_the_back_corner_not_the_front(self):
        """One extra bulb on the north wall: the back end moves out, the front stays."""
        c, L = self.c, self.L
        for b0, b in ((0, 0), (30, 31), (42, 43), (53, 54), (71, 72)):
            sm.set_mark(c, L, lm(c, L, "Eaves", b0)["id"], b)
        f = sm.fit(c, L)
        p = lambda b0: f["points"][lm(c, L, "Eaves", b0)["id"]]   # noqa: E731
        self.assertAlmostEqual(p(0)[0] - p(30)[0], 31.0, delta=0.4)     # 31 bulbs of spacing 1
        self.assertAlmostEqual(p(53)[0], -50.0, delta=0.5)
        self.assertAlmostEqual(p(42)[1], 5.76, delta=0.5)
        zones = {(z["zone"], z["edge"]): (z["old"], z["new"]) for z in sm.plan(c, L, f)["zones"]}
        self.assertEqual(zones[("North wall", "to")], (30, 31))
        self.assertEqual(zones[("Front gable outline", "from")], (30, 31))
        self.assertEqual(zones[("Front eave", "to")], (71, 72))

    def test_tape_gives_true_proportions_and_the_zigzag_row_gap(self):
        """The zigzag measured: rows 0.66 of a bulb spacing apart, as the owner's photos say."""
        c, L = self.c, self.L
        bad = sm.set_measures(c, L, {"zigzag-height": f"{5 * 0.66 * 0.7 * FT:.3f}", "zigzag-width": f"{18.2 * FT:.3f}",
                                     "spacing": "10"})
        self.assertEqual(bad, [])
        f = sm.fit(c, L)
        self.assertAlmostEqual(f["aspect"]["new"], 0.66, delta=0.04)
        self.assertEqual(f["aspect"]["old"], 0.66)
        self.assertAlmostEqual(f["spacing_ft"] * 12, 10.0, delta=0.3)
        L2 = applied_layout(c, L, f)
        ys = [p.y for p in L2.run("Peak").pixels]
        self.assertAlmostEqual(max(ys) - min(ys), 5 * 0.66 * 0.7, delta=0.25)    # squashed to the real height
        # and the drawing's guess (rows 0.84 apart) is gone
        self.assertLess(max(ys) - min(ys), 3.0)

    def test_inconsistent_tape_is_flagged(self):
        c, L = self.c, self.L
        self.mark_all("Eaves")
        sm.set_measures(c, L, {"spacing": "10", "gable-width": f"{20 * FT:.2f}", "north-wall": "60'"})
        f = sm.fit(c, L)
        self.assertTrue(f["problems"])
        self.assertTrue(any("North wall" in p["say"] and "Check the tape" in p["say"] for p in f["problems"]),
                        f["problems"])

    def test_bad_marks_are_flagged(self):
        """Measured spacing and the tape say one thing; a mark 6 bulbs off says another."""
        c, L = self.c, self.L
        sm.set_measures(c, L, {"spacing": "10", "north-wall": f"{30 * FT:.3f}", "gable-width": f"{20 * FT:.3f}"})
        sm.set_mark(c, L, lm(c, L, "Eaves", 0)["id"], 0)
        sm.set_mark(c, L, lm(c, L, "Eaves", 30)["id"], 36)
        f = sm.fit(c, L)
        self.assertTrue(any(p["kind"] in ("count", "measure") for p in f["problems"]), f["problems"])

    def test_fast_enough(self):
        import time
        self.mark_all("Eaves")
        self.mark_all("Accent")
        sm.set_measures(self.c, self.L, {"spacing": "10", "zigzag-height": "2'", "porch": "16'"})
        t = time.perf_counter()
        sm.view(self.c, self.L)
        self.assertLess(time.perf_counter() - t, 1.0)


# ================================================================== photos
class Photo(unittest.TestCase):
    def setUp(self):
        self.c = config()
        self.L = Layout.from_config(self.c)

    def snap(self, pts, scale=9.0, turn=3.0, ox=800.0, oy=500.0):
        """Where layout points land in a photo: scaled, turned a little, y down."""
        co, si = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        return [(ox + scale * (co * x - si * y), oy - scale * (si * x + co * y)) for x, y in pts]

    def test_photo_taps_move_a_corner_the_drawing_had_wrong(self):
        """The garage peak is really 2 bulb spacings taller (and narrower) than drawn; a
        square-on photo of the front shows it."""
        c = config()
        L = even_house(c)
        truth = steeper(L, "Accent", 49, 2.0)
        self.assertTrue(sm.set_photo(c, "p1", 4000, 3000, shoot(L, FRONT, truth={"Accent": truth}), L))
        f = sm.fit(c, L)
        top = f["points"][lm(c, L, "Accent", 49)["id"]]
        self.assertAlmostEqual(top[1], truth[49][1], delta=0.6)
        self.assertEqual(f["used"]["taps"], 23)
        self.assertEqual(f["problems"], [])

    def test_a_wild_tap_counts_less_and_is_named(self):
        c = config()
        L = even_house(c)
        acc = L.run("Accent")
        pos = acc.positions()
        taps = shoot(L, FRONT)
        k = next(i for i, t in enumerate(taps) if t[0] == acc.mac and t[1] == 24)
        taps[k][2] += 300                                  # tapped the wrong spot
        sm.set_photo(c, "p1", 4000, 3000, taps, L)
        f = sm.fit(c, L)
        self.assertTrue(any("bulb 25" in p["say"] and "Photo" in p["say"] for p in f["problems"]), f["problems"])
        for k in (0, 40, 58):                              # the good taps still hold the rest in place
            x = f["points"][lm(c, L, "Accent", k)["id"]]
            self.assertAlmostEqual(x[0], pos[k][0], delta=0.3)
            self.assertAlmostEqual(x[1], pos[k][1], delta=0.3)

    def test_photo_limits_and_removal(self):
        c, L = self.c, self.L
        mac = L.run("Eaves").mac
        for k in range(3):
            sm.set_photo(c, f"p{k}", 10, 10, [[mac, 1, 1, 1]], L)
        with self.assertRaisesRegex(ValueError, "up to 3"):
            sm.set_photo(c, "p9", 10, 10, [[mac, 1, 1, 1]], L)
        sm.set_photo(c, "p1", 10, 10, [], L)               # removes it
        self.assertEqual([p["id"] for p in sm.state(c)["photos"]], ["p0", "p2"])
        out = sm.set_photo(c, "p3", 10, 10, [[mac, 1, 1, 1], [mac, 1, 2, 2], ["nope", 1, 1, 1], [mac, 999, 1, 1]], L)
        self.assertEqual(out["taps"], [[mac, 1, 2.0, 2.0]])     # one tap per bulb, the last one wins


# ================================================================== camera + street
class WithTheCamera(unittest.TestCase):
    def test_camera_parts_stay_and_anchor_the_landmarks(self):
        c = config()
        L = Layout.from_config(c)
        peak = L.run("Peak")
        pos = peak.positions()
        d = c.devices[peak.mac]
        d["geometry"] = [[k, round(pos[k][0], 3), round(pos[k][1] * 0.6, 3)] for k in range(peak.count)]
        d["camera_mapped"] = [[0, 107]]
        c.data.pop("street_map", None)
        L = Layout.from_config(c)
        for x in sm.landmarks(c, L):
            if x["run"] == "Eaves" and x["offer"]:
                sm.set_mark(c, L, x["id"], x["bulb0"])
        f = sm.fit(c, L)
        self.assertIsNone(f["aspect"])                       # hexcanvas measures a camera-mapped zigzag itself
        self.assertEqual(f["knots"][peak.mac], d["geometry"])  # bulb for bulb where the camera put them
        secs = [s for s in f["sections"] if s["run"] == "Peak"]
        self.assertTrue(all("camera" in s["source"] and s["grade"] == "good" for s in secs))
        self.assertNotIn(peak.mac, sm.plan(c, L, f)["geometry"])

    def test_camera_ranges_record(self):
        d = {"pixel_count": 100, "camera_mapped": [[40, 20], ["x"], [90, 120]]}
        self.assertEqual(sm.camera_ranges(d), [[20, 40], [90, 99]])
        self.assertEqual(sm.camera_ranges({"pixel_count": 10, "geometry": [[0, 0, 0], [9, 9, 0]]}), [])
        self.assertEqual(sm.ranges_of([1, 2, 3, 9, 30]), [[1, 9], [30, 30]])


# ================================================================== the controller
class Controller(unittest.TestCase):
    def rig(self):
        r = Rig(self, datetime(2026, 12, 13, 19, 0), {"schedule": {"enabled": False}})
        r.ctl.play_preset("warm-white", fade=0)
        r.ctl.set_live(True)
        return r, r.ctl

    def test_walk_mark_apply_undo(self):
        r, ctl = self.rig()
        eaves = ctl.engine.layout.run("Eaves")
        before = [(p.x, p.y) for p in ctl.engine.layout.pixels]
        zones_before = json.dumps(ctl.cfg.data["zones"])
        v = ctl.street_view()
        ids = {x["bulb0"]: x["id"] for x in v["runs"][0]["landmarks"]}
        w = ctl.street_walk("start", eaves.mac, at=29)
        self.assertEqual((w["mode"], w["purpose"], w["bulb"]), ("find", "street", 29))
        self.assertEqual(ctl.street_walk("step", by=10)["bulb"], 39)
        self.assertEqual(ctl.street_walk("step", by=-8)["bulb"], 31)
        self.assertEqual(ctl.street_mark(ids[30])["bulb"], 31)          # the marker's bulb
        frame = ctl.engine.takeover(0.0)[eaves.mac]
        self.assertEqual(frame[31], (255, 255, 255))
        ctl.street_walk("goto", at=0)
        ctl.street_mark(ids[0])
        frame = ctl.engine.takeover(0.0)[eaves.mac]
        self.assertEqual(frame[31], (0, 120, 30))                        # marked: green
        self.assertEqual(frame[60], (0, 0, 0))
        self.assertEqual(ctl.street_view()["walk"]["bulb"], 0)
        ctl.street_walk("stop")
        self.assertIsNone(ctl.engine.takeover)
        self.assertFalse(ctl.bulbcheck.active)
        self.assertEqual([(p.x, p.y) for p in ctl.engine.layout.pixels], before)   # nothing applied yet

        res = ctl.street_apply()
        self.assertEqual(res["runs"][0], "Eaves")
        self.assertIn("North wall", res["zones"])
        L2 = ctl.engine.layout
        self.assertNotEqual([(p.x, p.y) for p in L2.pixels], before)
        nw = next(z for z in ctl.cfg.data["zones"] if z["name"] == "North wall")
        self.assertEqual(nw["parts"][0]["to"], 31)
        self.assertEqual(L2.zones["North wall"], [p.i for p in L2.run("Eaves").pixels if p.local <= 31])
        # applied again: the zone edge is already on the corner, nothing moves twice
        self.assertEqual(sm.zone_moves(ctl.cfg, L2, sm.fit(ctl.cfg, L2)), [])

        self.assertGreater(ctl.map_undo(), 0)
        self.assertEqual([(p.x, p.y) for p in ctl.engine.layout.pixels], before)
        self.assertEqual(json.dumps(ctl.cfg.data["zones"]), zones_before)
        self.assertEqual(sm.state(ctl.cfg)["applied"], {})
        self.assertEqual(sorted(sm.state(ctl.cfg)["marks"][eaves.mac].values()), [0, 31])   # marks are kept

    def test_aspect_apply_and_undo(self):
        r, ctl = self.rig()
        L = ctl.engine.layout
        peak = L.run("Peak")
        ctl.cfg.devices[peak.mac]["aspect"] = 0.66
        ctl.build_engine()
        ctl.street_measures({"dist:%s#0:%s#26" % (peak.mac, peak.mac): f"{18.2 * FT:.3f}",
                             "dy:%s#0:%s#98" % (peak.mac, peak.mac): f"{5 * 0.5 * 0.7 * FT:.3f}"})
        res = ctl.street_apply()
        self.assertAlmostEqual(res["aspect"], 0.5, delta=0.04)
        self.assertAlmostEqual(ctl.cfg.devices[peak.mac]["aspect"], res["aspect"])
        ctl.map_undo()
        self.assertEqual(ctl.cfg.devices[peak.mac]["aspect"], 0.66)

    def test_camera_map_after_a_street_map_is_one_undo(self):
        r, ctl = self.rig()
        L = ctl.engine.layout
        eaves = L.run("Eaves")
        v = ctl.street_view()
        ids = {x["bulb0"]: x["id"] for x in v["runs"][0]["landmarks"]}
        ctl.street_mark(ids[0], bulb=0)
        ctl.street_mark(ids[30], bulb=31)
        ctl.street_apply()
        after_street = [(p.x, p.y) for p in ctl.engine.layout.pixels]
        L = ctl.engine.layout
        pts = [[p.i, 100 + p.x * 12.0, 500 - p.y * 12.0, 1.0] for p in L.pixels if p.run == "Peak"]
        ctl.map_apply(pts, "Peak")
        peak = ctl.cfg.devices[L.run("Peak").mac]
        self.assertEqual(peak["camera_mapped"], [[0, 107]])        # recorded for the next street map
        self.assertIsNone(peak["camera_mapped_prev"])
        self.assertNotIn("camera_mapped", ctl.cfg.devices[eaves.mac])
        ctl.map_undo()                                             # steps back the camera map only
        self.assertEqual([(p.x, p.y) for p in ctl.engine.layout.pixels], after_street)
        self.assertNotIn("camera_mapped", peak)

    def test_refusals(self):
        r, ctl = self.rig()
        with self.assertRaisesRegex(ValueError, "mark a landmark"):
            ctl.street_apply()
        eaves = ctl.engine.layout.run("Eaves")
        lid = ctl.street_view()["runs"][0]["landmarks"][1]["id"]
        with self.assertRaisesRegex(ValueError, "light a bulb"):
            ctl.street_mark(lid)
        with self.assertRaisesRegex(ValueError, "isn't on"):
            ctl.street_walk("step", by=1)
        # one test on the lights at a time
        ctl.bulbcheck.start(eaves.mac, "groups")
        with self.assertRaisesRegex(ValueError, "bulb check is using the lights"):
            ctl.street_walk("start", eaves.mac)
        self.assertEqual(ctl.street_view()["busy"], "The bulb check")
        ctl.bulbcheck.stop()
        ctl.street_walk("start", eaves.mac)
        with self.assertRaisesRegex(ValueError, "Map from the street is using the lights"):
            ctl.bulbcheck.start(eaves.mac, "groups")
        with self.assertRaisesRegex(ValueError, "Map from the street is using the lights"):
            ctl.colourtest.start()
        peak = ctl.engine.layout.run("Peak")
        with self.assertRaisesRegex(ValueError, "another run"):
            ctl.street_mark(ctl.street_view()["runs"][1]["landmarks"][0]["id"])
        ctl.street_walk("start", peak.mac)                 # moving the marker to another run is fine
        self.assertEqual(ctl.bulbcheck.view()["name"], "Peak")
        r.tick(250)                                        # no tap for 4 minutes: the house comes back
        self.assertFalse(ctl.bulbcheck.active)

    def test_dead_bulb_under_the_marker(self):
        r, ctl = self.rig()
        eaves = ctl.engine.layout.run("Eaves")
        ctl.bulbcheck.mark(eaves.mac, 30, True)
        w = ctl.street_walk("start", eaves.mac, at=30)
        self.assertEqual((w["bulb"], w["dead_here"]), (30, True))     # the walk visits dead bulbs too
        fr = ctl.engine.takeover(0.0)[eaves.mac]
        self.assertEqual((fr[29], fr[31]), ((255, 120, 0), (255, 120, 0)))   # its neighbours show where it is
        lid = next(x["id"] for x in ctl.street_view()["runs"][0]["landmarks"] if x["bulb0"] == 30)
        self.assertEqual(ctl.street_mark(lid)["bulb"], 30)            # and it can still be a corner
        ctl.street_walk("stop")
        ctl.street_mark(next(x["id"] for x in ctl.street_view()["runs"][0]["landmarks"] if x["bulb0"] == 0), bulb=0)
        ctl.street_apply()
        L = ctl.engine.layout
        self.assertNotIn(30, [p.local for p in L.run("Eaves").pixels])  # still dark and skipped

    def test_reset(self):
        r, ctl = self.rig()
        lid = ctl.street_view()["runs"][0]["landmarks"][0]["id"]
        ctl.street_mark(lid, bulb=0)
        ctl.street_measures({next(m["id"] for m in ctl.street_view()["measures"]): "20'"})
        ctl.street_reset("marks")
        st = sm.state(ctl.cfg)
        self.assertEqual((st["marks"], len(st["measures"])), ({}, 1))
        ctl.street_reset("all")
        self.assertEqual(st["measures"], {})
        ctl.street_reset("drawing")
        self.assertEqual(st["outline"], {})


class StrangersHouse(unittest.TestCase):
    def test_ranch_house_end_to_end(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        c = ranch(tmp)
        L = Layout.from_config(c)
        ls = sm.landmarks(c, L)
        ids = {x["bulb0"]: x["id"] for x in ls}
        # from the street: the gable's top is really bulb 77, its feet 61 and 92
        sm.set_mark(c, L, ids[0], 0)
        sm.set_mark(c, L, ids[60], 61)
        sm.set_mark(c, L, ids[75], 77)
        sm.set_mark(c, L, ids[90], 92)
        ms = sm.measures(c, L)
        tape = {next(m["id"] for m in ms if m["kind"] == "pitch"): "10 in",
                next(m["id"] for m in ms if m["kind"] == "dy"): "7' 6\""}      # the gable is 9 spacings tall
        self.assertEqual(sm.set_measures(c, L, tape), [])
        f = sm.fit(c, L)
        L2 = applied_layout(c, L, f)
        pos = L2.run("Roofline").positions()
        self.assertGreater(pos[77][1], pos[76][1])
        self.assertGreater(pos[77][1], pos[78][1])                 # the top is on bulb 77 now
        self.assertAlmostEqual(pos[61][1], 0.0, delta=0.5)
        self.assertEqual(L2.run("Garage").geometry, [])            # no drawing: left alone
        secs = [s for s in f["sections"] if s["from"] >= 61 and s["to"] <= 92]
        self.assertTrue(all(s["grade"] == "good" for s in secs), secs)
        v = sm.view(c, L, f)
        self.assertEqual(v["changes"]["runs"], ["Roofline"])
        json.dumps(v)                                              # the app gets plain JSON


# ================================================================== review fixes
def shoot(L, runs_ks, yaw=0.0, D=80.0, f=1000.0, truth=None):
    """Taps on a street photo taken from D layout units away, turned `yaw` degrees off
    square (a pinhole camera; the house front is one plane). truth: {run: positions}
    where the real house differs from the drawing."""
    th = math.radians(yaw)
    taps = []
    for name, ks in runs_ks:
        r = L.run(name)
        pos = (truth or {}).get(name) or r.positions()
        for k in ks:
            x, y = pos[k]
            x += 44                                         # the middle of the house in front of the camera
            Z = D + x * math.sin(th)
            taps.append([r.mac, k, 2000 + f * x * math.cos(th) / Z, 1500 - f * y / Z])
    return taps


def even_house(c):
    """The house drawing with every run's bulbs at one spacing (house.json's drawing is
    only roughly so), for photos of a house that could really be built."""
    for d in c.devices.values():
        kn = sorted(d.get("geometry") or [])
        if len(kn) < 2:
            continue
        steps = sorted(math.dist(a[1:], b[1:]) / (b[0] - a[0]) for a, b in zip(kn, kn[1:]) if b[0] - a[0] >= 3)
        p = steps[len(steps) // 2] if steps else 1.0
        out = [list(kn[0])]
        for a, b in zip(kn, kn[1:]):
            dx, dy = b[1] - a[1], b[2] - a[2]
            L = math.hypot(dx, dy) or 1.0
            out.append([b[0], round(out[-1][1] + dx / L * (b[0] - a[0]) * p, 3),
                        round(out[-1][2] + dy / L * (b[0] - a[0]) * p, 3)])
        d["geometry"] = out
    c.data.pop("street_map", None)
    return Layout.from_config(c)


def steeper(L, run, apex, dy):
    """A run's positions with the peak at drawing bulb `apex` dy higher and its sides as
    long as before (so its feet come closer and the rest of the run follows)."""
    r = L.run(run)
    kn = sorted(r.geometry)
    vec = [[b[0], b[1] - a[1], b[2] - a[2]] for a, b in zip(kn, kn[1:])]
    i = next(j for j, v in enumerate(vec) if v[0] == apex)
    for j, s in ((i, 1), (i + 1, -1)):
        _, vx, vy = vec[j]
        L0 = math.hypot(vx, vy)
        ny = vy + s * dy
        vec[j][1], vec[j][2] = math.copysign(math.sqrt(max(0.0, L0 * L0 - ny * ny)), vx), ny
    out = [list(kn[0])]
    for k, vx, vy in vec:
        out.append([k, out[-1][1] + vx, out[-1][2] + vy])
    return Run(mac="", name="", count=r.count, geometry=out).positions()


FRONT = (("Eaves", (0, 15, 30, 36, 42, 48, 53, 62, 71, 76, 81, 86, 91)), ("Accent", (0, 12, 23, 24, 32, 40, 45, 49, 54, 58)))


def max_move(L, L2, name):
    a, b = L.run(name).positions(), L2.run(name).positions()
    r = L.run(name)
    return max(math.dist(a[k], b[k]) for k in range(r.count) if k not in r.hidden)


class AngledPhoto(unittest.TestCase):
    """A tree in the way means the photo is taken from off to one side: the photo's
    perspective must not bend the house."""

    def test_square_and_angled_photos_leave_a_right_drawing_alone(self):
        for yaw in (0, 20, 35):
            c = config()
            L = even_house(c)
            sm.set_photo(c, "p", 4000, 3000, shoot(L, FRONT, yaw), L)
            f = sm.fit(c, L)
            L2 = applied_layout(c, L, f)
            for name in ("Eaves", "Peak", "Accent"):
                self.assertLess(max_move(L, L2, name), 1.0, (yaw, name))
            self.assertEqual(f["problems"], [], yaw)

    def test_an_angled_photo_still_finds_a_wrong_corner(self):
        """The garage peak is really 1.5 spacings taller (and so narrower) than drawn; the
        photo is square on, then 25 degrees off square: the same answer."""
        for yaw in (0, 25):
            c = config()
            L = even_house(c)
            truth = steeper(L, "Accent", 49, 1.5)
            sm.set_photo(c, "p", 4000, 3000, shoot(L, FRONT, yaw, truth={"Accent": truth}), L)
            f = sm.fit(c, L)
            top = f["points"][lm(c, L, "Accent", 49)["id"]]
            self.assertAlmostEqual(top[0], truth[49][0], delta=0.5)
            self.assertAlmostEqual(top[1], truth[49][1], delta=0.5)    # drawn 1.5 lower
            self.assertIn("photo", next(s for s in f["sections"] if s["run"] == "Accent" and s["from"] == 40)["source"])
            self.assertEqual(f["problems"], [])

    def test_a_photo_alone_is_never_spot_on(self):
        c = config()
        L = Layout.from_config(c)
        sm.set_photo(c, "p", 4000, 3000, shoot(L, FRONT, 0), L)
        f = sm.fit(c, L)
        only = [s for s in f["sections"] if s["source"] == ["photo"]]
        self.assertTrue(only)
        self.assertTrue(all(s["grade"] != "good" for s in only), only)

    def test_photo_size_is_checked(self):
        c = config()
        L = Layout.from_config(c)
        mac = L.run("Eaves").mac
        for w, h in ((0, 10), (10, 0), (30000, 10), (-5, 5)):
            with self.assertRaisesRegex(ValueError, "photo size"):
                sm.set_photo(c, "p", w, h, [[mac, 1, 1, 1]], L)


class GuessedCorners(unittest.TestCase):
    def setUp(self):
        self.c = config()
        self.L = Layout.from_config(self.c)

    def est(self, run):
        b = sm.estimate_bulbs(sm.landmarks(self.c, self.L), sm.state(self.c)["marks"])
        return {x["bulb0"]: b[x["id"]] for x in sm.landmarks(self.c, self.L) if x["run"] == run}

    def test_the_first_and_last_bulbs_stay_put(self):
        c, L = self.c, self.L
        sm.set_mark(c, L, lm(c, L, "Accent", 23)["id"], 25)
        e = self.est("Accent")
        self.assertEqual((e[0], e[23], e[59]), (0, 25, 59))
        ks = sorted(e)
        self.assertTrue(all(e[a] < e[b] for a, b in zip(ks, ks[1:])), e)        # in order, never two on one bulb
        self.assertEqual(e[24], 26)                                            # the garage's edge follows the porch

    def test_eaves_marks_keep_the_south_gable_whole(self):
        c, L = self.c, self.L
        sm.set_mark(c, L, lm(c, L, "Eaves", 30)["id"], 31)
        sm.set_mark(c, L, lm(c, L, "Eaves", 42)["id"], 44)
        e = self.est("Eaves")
        self.assertEqual((e[0], e[92]), (0, 92))
        self.assertEqual((e[81], e[91]), (81, 91))          # the south gable keeps its bulbs
        f = sm.fit(c, L)
        kn = f["knots"][L.run("Eaves").mac]
        self.assertEqual((kn[0][0], kn[-1][0]), (0, 92))    # the shape still starts on bulb 1

    def test_a_shift_into_the_hidden_tail_is_explained(self):
        c, L = self.c, self.L
        sm.set_mark(c, L, lm(c, L, "Eaves", 81)["id"], 83)
        f = sm.fit(c, L)
        self.assertTrue(any("hidden" in n and "94" in n for n in f["notes"]), f["notes"])
        v = sm.view(c, L, f)
        self.assertTrue(any("hidden" in t for t in v["problems"]))

    def test_marks_on_the_end_bulbs_belong_to_the_ends(self):
        c, L = self.c, self.L
        with self.assertRaisesRegex(ValueError, "last lit bulb"):
            sm.set_mark(c, L, lm(c, L, "Eaves", 91)["id"], 92)


class EvenSpacing(unittest.TestCase):
    def test_tape_alone_keeps_one_spacing_along_a_run(self):
        """Consistent tape (the drawing's gable, 10 inch spacing): every Eaves stretch gets
        about the taped spacing."""
        c = config()
        L = Layout.from_config(c)
        Fit.tape_gables(type("T", (), {"c": c, "L": L, "assertEqual": self.assertEqual})())
        f = sm.fit(c, L)
        self.assertEqual(f["problems"], [])
        self.assertAlmostEqual(f["spacing_ft"] * 12, 10.0, delta=0.15)

    def test_tape_that_cannot_add_up_is_flagged(self):
        """12 bulbs at 10 inches can't reach a gable 20 feet wide and 6 feet high."""
        c = config()
        L = Layout.from_config(c)
        sm.set_measures(c, L, {"gable-width": "20'", "gable-height": "6'", "zigzag-height": "3'", "spacing": "10"})
        f = sm.fit(c, L)
        self.assertTrue(f["problems"], "inconsistent tape went unnoticed")
        self.assertAlmostEqual(f["spacing_ft"] * 12, 10.0, delta=0.3)          # the taped spacing holds


class PartialCameraMap(unittest.TestCase):
    def noisy(self, c, L, noise, runs=("Eaves", "Peak", "Accent"), part=None):
        import random
        rnd = random.Random(1)
        for name in runs:
            r = L.run(name)
            pos = r.positions()
            d = c.devices[r.mac]
            lo, hi = part or (0, r.count - 1)
            d["geometry"] = [[k, round(pos[k][0] + rnd.gauss(0, noise), 3), round(pos[k][1] + rnd.gauss(0, noise), 3)]
                             for k in range(r.count) if k not in r.hidden]
            d["camera_mapped"] = [[lo, hi]]
        c.data.pop("street_map", None)
        return Layout.from_config(c)

    def test_named_corners_stay_after_a_partial_camera_map(self):
        c = config()
        L = self.noisy(c, Layout.from_config(c), 0.2, runs=("Accent",), part=(41, 59))
        names = {x["name"] for x in sm.landmarks(c, L) if x["run"] == "Accent" and x["offer"]}
        for want in ("Porch: left (south) end", "Garage: right (north) edge",
                     "Garage: left (south) edge, foot of the garage peak"):
            self.assertIn(want, names)

    def test_noisy_camera_map_stays_quick(self):
        import time
        c = config()
        L = self.noisy(c, Layout.from_config(c), 0.4)
        for r in L.runs:
            self.assertLessEqual(len([x for x in sm.landmarks(c, L) if x["mac"] == r.mac]), sm.MAX_CORNERS + 12)
        t = time.perf_counter()
        sm.view(c, L)
        self.assertLess(time.perf_counter() - t, 0.4)


class NoEvidenceNoMove(unittest.TestCase):
    def test_runs_nobody_measured_stay_as_drawn(self):
        c = config()
        L = Layout.from_config(c)
        sm.set_mark(c, L, lm(c, L, "Eaves", 30)["id"], 31)
        sm.set_mark(c, L, lm(c, L, "Eaves", 42)["id"], 44)
        f = sm.fit(c, L)
        p = sm.plan(c, L, f)
        self.assertEqual([L.run(m).name for m in p["geometry"]], ["Eaves"])
        L2 = applied_layout(c, L, f)
        self.assertEqual(max_move(L, L2, "Peak"), 0.0)
        self.assertEqual(max_move(L, L2, "Accent"), 0.0)


class ZoneEdges(unittest.TestCase):
    def spans(self, zones):
        out = {}
        for z in zones:
            for pt in z.get("parts") or []:
                out.setdefault((z["name"], pt["run"]), []).append((pt.get("from"), pt.get("to")))
        return out

    def test_zones_that_did_not_overlap_never_do(self):
        r = Rig(self, datetime(2026, 12, 13, 19, 0), {"schedule": {"enabled": False}})
        ctl = r.ctl
        L = ctl.engine.layout
        acc = L.run("Accent")
        before = json.loads(json.dumps(ctl.cfg.data["zones"]))

        def disjoint(zones):
            ps = [(z["name"], pt) for z in zones for pt in z.get("parts") or [] if pt.get("run") in (acc.name, acc.mac)]
            return {(a, b) for (a, p), (b, q) in ((x, y) for x in ps for y in ps if x[0] < y[0])
                    if p.get("to", 999) < q.get("from", 0) or q.get("to", 999) < p.get("from", 0)}
        apart = disjoint(before)
        self.assertIn(("Garage", "Porch"), apart)
        ctl.street_mark(f"{acc.mac}#23", bulb=25)
        ctl.street_apply()
        self.assertTrue(apart <= disjoint(ctl.cfg.data["zones"]), apart - disjoint(ctl.cfg.data["zones"]))
        s = self.spans(ctl.cfg.data["zones"])
        self.assertEqual(s[("Porch", "Accent")], [(0, 25)])
        self.assertEqual(s[("Garage", "Accent")][0][0], 26)

    def test_undo_keeps_zone_edits_made_after_the_map(self):
        r = Rig(self, datetime(2026, 12, 13, 19, 0), {"schedule": {"enabled": False}})
        ctl = r.ctl
        eaves = ctl.engine.layout.run("Eaves")
        ctl.street_mark(f"{eaves.mac}#30", bulb=31)
        ctl.street_apply()
        fe = next(z for z in ctl.cfg.data["zones"] if z["name"] == "Front eave")
        fe["parts"][0]["to"] = 70                          # the owner trims a zone afterwards
        ctl.map_undo()
        nw = next(z for z in ctl.cfg.data["zones"] if z["name"] == "North wall")
        self.assertEqual(nw["parts"][0]["to"], 30)         # the map's move is undone
        fe = next(z for z in ctl.cfg.data["zones"] if z["name"] == "Front eave")
        self.assertEqual(fe["parts"][0]["to"], 70)         # the owner's edit stays


class Names(unittest.TestCase):
    def test_the_tip_says_which_row(self):
        from goveelights import addrun
        c = config()
        L = Layout.from_config(c)
        mac = "tip-box"
        c.devices[mac] = {"name": "Tip", "pixel_count": 108, "order": 3}
        addrun.add_run(c, L, mac, 108, "peak top")
        L = Layout.from_config(c)
        names = [x["name"] for x in sm.landmarks(c, L) if x["run"] == "Tip"]
        self.assertIn("Tip: the top bulb", names)
        self.assertTrue(any(n.startswith("Tip: 7-bulb row, left end") for n in names), names)
        self.assertTrue(any(n.startswith("Tip: 4-bulb row, right end") for n in names), names)
        self.assertFalse(any("near bulb" in n for n in names), names)

    def test_no_one_bulb_sections(self):
        c = config()
        L = Layout.from_config(c)
        f = sm.fit(c, L)
        self.assertTrue(all(s["to"] - s["from"] >= 3 for s in f["sections"]), [s for s in f["sections"] if s["to"] - s["from"] < 3])
        self.assertLessEqual(len(f["sections"]), 20)


class Housekeeping(unittest.TestCase):
    def test_marks_cleared_by_a_new_bulb_count_are_reported(self):
        c = config()
        L = Layout.from_config(c)
        acc = L.run("Accent")
        sm.set_mark(c, L, lm(c, L, "Accent", 23)["id"], 24)
        c.devices[acc.mac]["hidden"] = list(range(58, 108))
        L = Layout.from_config(c)
        v = sm.view(c, L)
        self.assertTrue(any("Accent" in t and "cleared" in t for t in v["problems"]), v["problems"])
        sm.set_mark(c, L, lm(c, L, "Accent", 23)["id"], 24)
        self.assertFalse(any("cleared" in t for t in sm.view(c, L)["problems"]))

    def test_view_is_cached_and_runs_outside_the_lock(self):
        r = Rig(self, datetime(2026, 12, 13, 19, 0), {"schedule": {"enabled": False}})
        ctl = r.ctl
        calls = []
        real = sm.fit

        def counting(cfg, layout):
            calls.append(ctl.cfg.lock._is_owned())
            return real(cfg, layout)
        sm.fit = counting
        self.addCleanup(setattr, sm, "fit", real)
        ctl.street_view()
        ctl.street_view()
        self.assertEqual(calls, [False])                   # once, and not holding the config lock
        eaves = ctl.engine.layout.run("Eaves")
        ctl.street_mark(f"{eaves.mac}#30", bulb=31)
        ctl.street_view()
        self.assertEqual(len(calls), 2)                    # a new mark: worked out again


# ================================================================== the API
class Api(unittest.TestCase):
    def test_endpoints(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = Rig(self, datetime(2026, 12, 13, 19, 0), {"schedule": {"enabled": False}})
        ctl = r.ctl
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}/api/"

        def post(path, body):
            req = urllib.request.Request(base + path, json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "X-Requested-With": "lights"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                return json.loads(e.read())

        with urllib.request.urlopen(base + "streetmap", timeout=5) as resp:
            v = json.loads(resp.read())
        self.assertEqual([x["name"] for x in v["runs"]], ["Eaves", "Peak", "Accent"])
        self.assertIn("preview", v)
        mac = v["runs"][0]["mac"]
        lid = v["runs"][0]["landmarks"][1]["id"]
        self.assertEqual(post("streetmap/walk", {"action": "start", "mac": mac, "at": 31})["walk"]["bulb"], 31)
        self.assertEqual(post("streetmap/walk", {"action": "step", "by": -1})["walk"]["bulb"], 30)
        self.assertEqual(post("streetmap/mark", {"landmark": lid})["bulb"], 30)
        self.assertFalse(post("streetmap/mark", {"landmark": v["runs"][0]["landmarks"][0]["id"], "bulb": 40})["ok"])
        self.assertEqual(post("streetmap/measures", {"values": {"north-wall": "x"}})["unreadable"], [])
        mid = v["measures"][0]["id"]
        self.assertEqual(post("streetmap/measures", {"values": {mid: "lots"}})["unreadable"], [mid])
        self.assertTrue(post("streetmap/photo", {"id": "a", "w": 10, "h": 10, "taps": [[mac, 3, 1, 2]]})["photo"])
        self.assertIsNone(post("streetmap/walk", {"action": "stop"})["walk"])
        self.assertTrue(post("streetmap/apply", {"zones": False})["ok"])
        self.assertGreater(post("map/undo", {})["restored"], 0)
        self.assertTrue(post("streetmap/reset", {"what": "all"})["ok"])


if __name__ == "__main__":
    unittest.main()
