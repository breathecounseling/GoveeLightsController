"""Round 16: the pictures come out of the rotations. The owner, Dec 2026: "I don't think we
have enough pixels on the peak for the pictures or text. Leave the text, but instead of
images, focus on making the lights cool in other ways."

The presets that draw an object on the zigzag (trees, a wreath, a snowman, a pumpkin, a
flag, hearts, eggs, ghosts, a turkey, a present, a sun disc, candles, an advent calendar)
are retired, not deleted:
  * the built-in shows, the holiday calendar and the app's main lists leave them out;
  * each one still loads, renders, plays and edits (the app lists it under 'Old pictures');
  * a playlist, show or schedule of the owner's that names one keeps playing it.
Words and numbers (text-*, JOY, the ball drop, the countdown, the scoreboard) stay."""
from __future__ import annotations

import json
import re
import sys
import unittest
import unittest.mock
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun, tonight  # noqa: E402
from goveelights import calendar_builtin as cal  # noqa: E402
from goveelights import schedule as sched  # noqa: E402
from goveelights import shows_builtin as SB  # noqa: E402
from goveelights.controller import PresetStore  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
STRANGER = ROOT / "layouts" / "examples" / "gable-house.json"
APP = ROOT / "goveelights" / "web" / "app.html"
IDS = sorted(f.stem for f in (ROOT / "presets").glob("*.json"))
WORDS = {"peak-joy", "ball-drop-at-midnight", "ball-drop-preview-loop"} | {i for i in IDS if i.startswith("text-")}
PICTURE_EFFECTS = {"peak_picture", "tree", "picture", "presents", "gift_wrap", "floaters",
                   "advent", "candlelight"}     # the advent calendar's doors; three candles on the zigzag
PEAKISH = {"Peak", "Tip", "Whole front gable", "Whole front", "Both peaks", "all", None}


def greenish(c: str) -> bool:
    r, g, b = (int(c[k:k + 2], 16) for k in (1, 3, 5))
    return g > 1.5 * max(r, b, 16)


def on_the_peak(L: dict) -> bool:
    t = L.get("target")
    return any(x in PEAKISH for x in (t if isinstance(t, list) else [t]))


def preset(pid: str) -> dict:
    return json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8"))


def effects(d: dict) -> set[str]:
    return {L.get("effect") for L in d.get("layers", [])}


def lit(sc: Scene, L, frames=24, step=0.5) -> float:
    best = 0.0
    for k in range(frames):
        cols = sc.render(k * step, L)
        best = max(best, max(max(c) for c in cols))
    return best


class TheRetiredList(unittest.TestCase):
    def test_every_retired_preset_exists_and_says_so(self):
        flagged = {i for i in IDS if preset(i).get("retired") is True}
        self.assertEqual(flagged, set(SB.RETIRED_PICTURES))
        self.assertEqual(len(SB.RETIRED_PICTURES), 24)

    def test_every_drawn_object_is_retired(self):
        """Any preset built on an effect that draws objects on the zigzag (the Peak picture
        screen, the tree, the little pictures, the presents, the gift wrap's bow, floating
        hearts, eggs and ghosts, the advent calendar, three candles), the stars-and-stripes
        flag, the turkey, the sunset's sun disc and the grand tour's moon and sleigh are
        retired. So is a flag of mostly green stripes on the Peak: that is a tree."""
        for pid in IDS:
            d = preset(pid)
            drawn = bool(effects(d) & PICTURE_EFFECTS)
            for L in d["layers"]:
                p = L.get("params") or {}
                if L.get("effect") == "flag" and p.get("canton_rows", 1) != 0:
                    drawn = True                     # the stars and stripes (stripes alone are abstract)
                if L.get("effect") == "flag" and on_the_peak(L):
                    cols = p.get("colors") or []
                    if cols and sum(map(greenish, cols)) * 2 > len(cols):
                        drawn = True                 # a green field with a garland and a star: a tree
                if L.get("effect") == "fan" and p.get("style", "turkey") in ("turkey", "sunset"):
                    drawn = True
                if L.get("effect") == "sleigh_tour" and on_the_peak(L) and p.get("peak") != "glitter wake":
                    drawn = True                     # the moon and the sleigh drawn on the zigzag
            if pid in WORDS:
                continue
            self.assertEqual(drawn, SB.retired(pid), pid)

    def test_words_and_numbers_stay(self):
        for pid in WORDS:
            self.assertFalse(SB.retired(pid), pid)
        # the abstract looks that share an effect with a picture stay too
        for pid in ("candy-cane-chase", "orange-crush", "christmas-twinkle", "st-patricks", "sleigh-grand-tour",
                    "summer-evening", "fill-the-peak", "fireworks", "plasma-party", "lighthouse"):
            self.assertFalse(SB.retired(pid), pid)
        # JOY is a word: its tag says so, and no preset left in the main list is tagged a picture
        self.assertIn("Peak words", preset("peak-joy")["tags"])
        for pid in IDS:
            if not SB.retired(pid):
                self.assertNotIn("Peak pictures", preset(pid).get("tags", []), pid)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_sleigh_tour_draws_no_picture_on_the_peak(self):
        """sleigh-grand-tour keeps the sleigh on the roofline; on the zigzag a sweep of light
        crosses the gable under it (peak = "glitter wake"), with no moon and no sleigh sprite."""
        from goveelights.effects_ext import showpieces as SP
        d = preset("sleigh-grand-tour")
        self.assertEqual(d["layers"][0]["params"]["peak"], "glitter wake")
        H = addrun.layout_with_tip(house_layout(OWNER))
        sc = Scene.from_dict(d)
        peak = [i for i, px in enumerate(H.pixels) if px.run in ("Peak", "Tip")]
        lit_peak = 0
        for k in range(20 * 20):
            cols = sc.render(k / 20, H)
            b = sum(1 for i in peak if max(cols[i]) > 0.3)
            lit_peak = max(lit_peak, b)
        # most of the gable lights up as the curtain crosses it
        self.assertGreater(lit_peak, len(peak) * 0.6)
        # with the moon style the moon is drawn in every frame; the wake draws none
        sc2 = Scene.from_dict(json.loads(json.dumps(d).replace('"glitter wake"', '"moon and sleigh"')))
        f2 = sc2.render(0.5, H)
        f1 = Scene.from_dict(d).render(0.5, H)
        moon = sum(1 for i in peak if max(f2[i]) > 0.3)
        self.assertGreater(moon, 0)
        self.assertEqual(sum(1 for i in peak if max(f1[i]) > 0.3), 0)
        self.assertIn("glitter wake", SP.PEAK_STYLES)

    def test_the_app_reads_the_flag_from_the_preset_list(self):
        """The retired list is not copied into the app: the preset list carries each file's
        "retired" flag, so a copy of a picture saved under a new id keeps it."""
        html = APP.read_text(encoding="utf-8")
        self.assertNotIn("OLD_PICTURES", html)
        self.assertRegex(html, r"const isOld = .*\.retired")
        store = PresetStore(ROOT / "presets")
        listed = {p["id"]: p["retired"] for p in store.list()}
        self.assertEqual({i for i, r in listed.items() if r}, set(SB.RETIRED_PICTURES))
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        st = PresetStore(ROOT / "presets", user=tmp)
        copy = st.get("peak-wreath")
        copy["name"] = "My wreath"
        pid = st.save(copy)
        self.assertNotEqual(pid, "peak-wreath")
        self.assertTrue(next(p for p in st.list() if p["id"] == pid)["retired"])
        mine = {"name": "Mine", "layers": [{"effect": "solid", "params": {}}]}
        pid2 = st.save(mine)
        self.assertFalse(next(p for p in st.list() if p["id"] == pid2)["retired"])

    def test_the_apps_featured_list_has_no_picture(self):
        html = APP.read_text(encoding="utf-8")
        f = re.search(r"const FEATURED = \[(.*?)\]", html, re.S)
        featured = set(re.findall(r"'([a-z0-9-]+)'", f.group(1)))
        self.assertTrue(featured)
        self.assertFalse(featured & SB.RETIRED_PICTURES)
        self.assertTrue(featured <= set(IDS), featured - set(IDS))


class ShowsAndCalendar(unittest.TestCase):
    def test_built_in_shows_play_no_picture(self):
        for name, sh in SB.active_shows().items():
            for c in sh["cues"]:
                if c.get("preset"):
                    self.assertFalse(SB.retired(c["preset"]), (name, c["preset"]))
                    self.assertIn(c["preset"], IDS, (name, c["preset"]))
            self.assertNotRegex(sh["description"].lower(), r"\btree\b|turkey|wreath|snowman|gift|present", name)

    def test_the_peak_pictures_show_is_kept_but_retired(self):
        """A showtime of the owner's that names it keeps playing; nothing built in schedules it."""
        sh = SB.BUILTIN_SHOWS["Peak pictures"]
        self.assertTrue(sh["retired"])
        self.assertNotIn("Peak pictures", SB.active_shows())
        self.assertTrue(all(c["preset"] in IDS for c in sh["cues"]))
        self.assertEqual(len(SB.active_shows()), len(SB.BUILTIN_SHOWS) - 1)

    def calendar(self, ids=IDS):
        return cal.build(ids, list(SB.BUILTIN_SHOWS), [{"league": "nfl", "team": "DEN"}], today=date(2026, 12, 13))

    def test_the_calendar_schedules_no_picture(self):
        c = self.calendar()
        self.assertEqual(c["skipped"], [])
        used = set()
        for r in c["rules"]:
            p = r["program"]
            used |= {p.get("preset"), p.get("evolve")} - {None}
        for pl in c["playlists"].values():
            used |= {i["preset"] for i in pl["items"]}
        self.assertTrue(used <= set(IDS), used - set(IDS))
        self.assertFalse(used & SB.RETIRED_PICTURES, used & SB.RETIRED_PICTURES)
        self.assertNotIn("Peak pictures", {s["show"] for s in c["showtimes"]})
        for spec in cal._PLAYLISTS.values():                 # not even as a fallback
            for cands in spec[2]:
                self.assertFalse(set(cands) & SB.RETIRED_PICTURES, cands)
        for r in cal._RULES:
            for v in (r.get("program") or {}).values():
                if isinstance(v, list):
                    self.assertFalse(set(v) & SB.RETIRED_PICTURES, (r["name"], v))

    def test_a_prefix_never_picks_a_retired_picture(self):
        """'halloween*' used to pick up the pumpkin and the haunted house."""
        hall = self.calendar()["playlists"]["Holiday: Halloween"]["items"]
        self.assertEqual([i["preset"] for i in hall], ["halloween-power-cut", "peak-fire", "halloween", "sequin-wave"])  # the new power cut joins Halloween through 'halloween*'

    def test_every_holiday_still_has_its_night(self):
        c = self.calendar()
        names = {r["name"]: r["program"] for r in c["rules"]}
        for n in ("Christmas Eve", "Christmas Day", "Advent", "Christmas season", "Thanksgiving", "Winter",
                  "Valentine's week", "Easter week", "July 4th week", "Halloween fortnight", "Broncos Sundays"):
            self.assertIn(n, names)
        self.assertEqual(names["Christmas Eve"], {"evolve": "starry-night-sleigh", "minutes": 4})
        self.assertEqual(names["Valentine's week"], {"playlist": "Holiday: Valentine's"})
        self.assertEqual([i["preset"] for i in c["playlists"]["Holiday: Valentine's"]["items"]],
                         ["heartbeat-from-the-apex", "mirror-comets"])
        self.assertEqual(names["Easter week"], {"playlist": "Holiday: Easter"})
        self.assertNotIn("spring-garden", json.dumps(c))     # its green Peak reads as a decorated tree
        for name, pl in c["playlists"].items():
            self.assertGreaterEqual(len({i["preset"] for i in pl["items"]}), 2, name)
        # Christmas nights stay varied: at least ten different looks in the season rotation
        self.assertGreaterEqual(len({i["preset"] for i in c["playlists"]["Holiday: Christmas"]["items"]}), 10)

    def test_the_owners_own_picture_playlist_keeps_working(self):
        """Retiring hides a picture from the built-in rotations only: the owner's own
        playlist, rule and showtime that name one are kept by the calendar and still play."""
        mine = {"My pictures": {"items": [{"preset": "christmas-tree", "minutes": 5},
                                          {"preset": "peak-wreath", "minutes": 5}], "fade": 3}}
        sch = {"enabled": True, "default": {"preset": "peak-snowman"},
               "rules": [{"name": "Tree week", "from": "12-20", "to": "12-26", "program": {"playlist": "My pictures"}}]}
        sts = [{"show": "Peak pictures", "from": "19:00", "to": "19:00", "every": 60, "enabled": True}]
        s2, p2, st2 = cal.merge(self.calendar(), sch, mine, sts, IDS)
        self.assertEqual(p2["My pictures"], mine["My pictures"])
        self.assertEqual(s2["rules"][0]["program"], {"playlist": "My pictures"})
        self.assertEqual(s2["default"], {"preset": "peak-snowman"})       # a picture is a fine usual program
        self.assertIn(sts[0], st2)
        self.assertTrue(cal.program_ok(s2["default"], set(IDS), p2))
        self.assertTrue(cal.program_ok({"playlist": "My pictures"}, set(IDS), p2))
        prog, rule = sched.program_for(date(2026, 12, 22), s2)
        self.assertEqual((prog, rule), ({"playlist": "My pictures"}, "Tree week"))

    def test_a_calendar_installed_with_pictures_is_offered_the_update(self):
        """The owner's calendar went in with pictures in it: Tonight says there is an update
        (one tap replaces the calendar's own rotations, nothing of the owner's)."""
        old = dict(cal._PLAYLISTS)
        old["Holiday: Christmas"] = (8, 4, [["christmas-tree"], ["peak-wreath"], ["sleigh-grand-tour"]])
        with unittest.mock.patch.dict(cal._PLAYLISTS, old), unittest.mock.patch.object(SB, "RETIRED_PICTURES", frozenset()):
            before = self.calendar()
        sch, pls, sts = cal.merge(before, {"enabled": True, "rules": []}, {}, [], IDS)
        ch = cal.changes(self.calendar(), sch, pls, sts, IDS)
        self.assertTrue(ch["outdated"])
        self.assertIn("Holiday: Christmas", ch["playlists"])
        items = [i["preset"] for i in ch["playlists_after"]["Holiday: Christmas"]["items"]]
        self.assertFalse(set(items) & SB.RETIRED_PICTURES)

    def test_tonight_and_evolve_name_no_picture(self):
        for mod in ("tonight.py", "evolve.py"):
            src = (ROOT / "goveelights" / mod).read_text(encoding="utf-8")
            for pid in SB.RETIRED_PICTURES:
                self.assertNotIn(f'"{pid}"', src, (mod, pid))
        self.assertTrue(hasattr(tonight, "build"))

    def test_no_night_of_the_year_plays_a_picture(self):
        """Behaviour, not source: install the calendar, then ask the schedule what plays on
        every night of 2027 and what each showtime plays; none of it is a picture."""
        c = self.calendar()
        sch, pls, sts = cal.merge(c, {"enabled": True, "rules": []}, {}, [], IDS)
        seen = set()
        d = date(2027, 1, 1)
        while d.year == 2027:
            prog, _ = sched.program_for(d, sch)
            if prog:
                if prog.get("playlist"):
                    seen |= {i["preset"] for i in pls[prog["playlist"]]["items"]}
                else:
                    seen |= {prog.get("preset"), prog.get("evolve")} - {None}
            d = date.fromordinal(d.toordinal() + 1)
        for st in sts:
            seen |= {cue["preset"] for cue in SB.BUILTIN_SHOWS[st["show"]]["cues"] if cue.get("preset")}
        self.assertGreater(len(seen), 25)
        self.assertFalse(seen & SB.RETIRED_PICTURES, seen & SB.RETIRED_PICTURES)
        self.assertTrue(seen <= set(IDS), seen - set(IDS))


class StillPlayable(unittest.TestCase):
    def test_every_retired_preset_loads_through_the_store(self):
        store = PresetStore(ROOT / "presets")
        listed = {p["id"] for p in store.list()}
        for pid in SB.RETIRED_PICTURES:
            self.assertIn(pid, listed)
            Scene.from_dict(store.get(pid))

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_every_retired_preset_renders_on_the_owners_house_with_and_without_the_tip(self):
        H = house_layout(OWNER)
        T = addrun.layout_with_tip(house_layout(OWNER))
        for pid in sorted(SB.RETIRED_PICTURES):
            sc = Scene.from_dict(preset(pid))
            self.assertGreater(lit(sc, H), 0.1, pid)
            self.assertGreater(lit(sc, T), 0.1, pid)

    @unittest.skipUnless(STRANGER.exists(), "the example house is not in this copy")
    def test_every_retired_preset_renders_on_a_strangers_house(self):
        S = house_layout(STRANGER)
        for pid in sorted(SB.RETIRED_PICTURES):
            self.assertGreater(lit(Scene.from_dict(preset(pid)), S), 0.05, pid)


if __name__ == "__main__":
    unittest.main()
