"""Round 16: the pictures come out of the rotations. The owner, Dec 2026: "I don't think we
have enough pixels on the peak for the pictures or text. Leave the text, but instead of
images, focus on making the lights cool in other ways."

The presets that draw an object on the zigzag (trees, a wreath, a snowman, a pumpkin, a
flag, hearts, eggs, ghosts, a turkey, a present) are retired, not deleted:
  * the built-in shows, the holiday calendar and the app's main lists leave them out;
  * each one still loads, renders, plays and edits (the app lists it under 'Old pictures');
  * a playlist, show or schedule of the owner's that names one keeps playing it.
Words and numbers (text-*, JOY, the ball drop, the countdown, the scoreboard) stay."""
from __future__ import annotations

import json
import re
import sys
import unittest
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
PICTURE_EFFECTS = {"peak_picture", "tree", "picture", "presents", "gift_wrap", "floaters"}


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
        self.assertEqual(len(SB.RETIRED_PICTURES), 21)

    def test_every_drawn_object_is_retired(self):
        """Any preset built on an effect that draws objects on the zigzag (the Peak picture
        screen, the tree, the little pictures, the presents, the gift wrap's bow, floating
        hearts, eggs and ghosts), the stars-and-stripes flag and the turkey are retired."""
        for pid in IDS:
            d = preset(pid)
            drawn = bool(effects(d) & PICTURE_EFFECTS)
            for L in d["layers"]:
                p = L.get("params") or {}
                if L.get("effect") == "flag" and p.get("canton_rows", 1) != 0:
                    drawn = True                     # the stars and stripes (stripes alone are abstract)
                if L.get("effect") == "fan" and p.get("style") == "turkey":
                    drawn = True
            if pid in WORDS:
                continue
            self.assertEqual(drawn, SB.retired(pid), pid)

    def test_words_and_numbers_stay(self):
        for pid in WORDS:
            self.assertFalse(SB.retired(pid), pid)
        # the abstract looks that share an effect with a picture stay too
        for pid in ("candy-cane-chase", "orange-crush", "harvest-sunset", "christmas-twinkle", "st-patricks",
                    "summer-evening", "fill-the-peak", "fireworks", "plasma-party", "lighthouse"):
            self.assertFalse(SB.retired(pid), pid)

    def test_the_app_knows_the_same_list(self):
        html = APP.read_text(encoding="utf-8")
        m = re.search(r"const OLD_PICTURES = new Set\(\[(.*?)\]\)", html, re.S)
        self.assertTrue(m)
        self.assertEqual(set(re.findall(r"'([a-z0-9-]+)'", m.group(1))), set(SB.RETIRED_PICTURES))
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
        self.assertEqual([i["preset"] for i in hall], ["peak-fire", "halloween", "ember-falls"])

    def test_every_holiday_still_has_its_night(self):
        c = self.calendar()
        names = {r["name"]: r["program"] for r in c["rules"]}
        for n in ("Christmas Eve", "Christmas Day", "Advent", "Christmas season", "Thanksgiving", "Winter",
                  "Valentine's week", "Easter week", "July 4th week", "Halloween fortnight", "Broncos Sundays"):
            self.assertIn(n, names)
        self.assertEqual(names["Christmas Eve"], {"evolve": "starry-night-sleigh", "minutes": 4})
        self.assertEqual(names["Valentine's week"]["evolve"], "heartbeat-from-the-apex")
        self.assertEqual(names["Easter week"]["evolve"], "spring-garden")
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


import unittest.mock  # noqa: E402  (used above as unittest.mock)

if __name__ == "__main__":
    unittest.main()
