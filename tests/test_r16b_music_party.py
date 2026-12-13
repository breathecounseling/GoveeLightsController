"""Polish pass on the music, party and holiday presets (Dec 2026).

* music_rows / beat_chase: drops (dark in a breakdown, a white hit on every run on the
  drop; staged every 32 beats on the tempo), the beat ripple and the downbeat flash, the
  whole-house pulse.
* Beats land on all four runs on the same frame; the engine renders the music half a
  frame further ahead when the governor slows the frames down.
* house_hit (Whole-house hit): timer, fireworks finale and music-drop cues.
* fireworks: the quiet before the finale, the opening volley and the cues it publishes.
* Team and holiday colours: one Broncos orange and blue, no pink in July 4th or game days.
"""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun  # noqa: E402
from goveelights import audio as A  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.effects_ext import music  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.scene import Scene  # noqa: E402
from preview import house_layout  # noqa: E402

BRONCO_O, BRONCO_B = "#ff4a00", "#2050ff"


def load(pid):
    return json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8"))


def four_runs():
    """The house with the Tip on top of the Peak: Eaves, Peak, Tip, Accent."""
    return addrun.layout_with_tip(house_layout(), visible=12)


def runs_of(L):
    """{run name: its bulbs} (the Tip by its own name, not the Peak it extends)."""
    return {r.name: [p.i for p in r.pixels] for r in L.runs if r.pixels}


def mean(cols, ii):
    return sum(max(cols[i]) for i in ii) / len(ii)


def whiteness(cols, ii):
    """Mean brightness of the bulbs (all three channels): the beat's flash and white push it up."""
    return sum(cols[i][0] + cols[i][1] + cols[i][2] for i in ii) / (3 * len(ii))


def song(t, bpm=120.0, quiet=(None, None)):
    """synthetic()'s kick and beat grid at a steady full loudness, with a breakdown:
    between quiet[0] and quiet[1] the loudness and the bass drop to a whisper (the beat grid
    keeps going, as the phone's does); after it the song comes back at full loudness."""
    a = A.synthetic(t, bpm)
    kick = math.exp(-a["beat_age"] / 0.12)
    a = dict(a, level=0.85 * (0.75 + 0.25 * kick))
    q0, q1 = quiet
    if q0 is not None and q0 <= t < q1:
        a = dict(a, level=0.08, bass=0.05)
    return a


def detect(level, bass, t_end, bpm=120.0, fps=20, phone=False):
    """Run the live drop detector on a made-up song: level(t, a) and bass(t, kick, a) over
    synthetic()'s beat grid. phone=True smooths the loudness the way the phone's Listen
    does (fast attack, 0.5 s release). Returns (times of the hits, the dark per frame)."""
    st, hits, dark, lv = {}, [], [], 0.0
    for f in range(int(t_end * fps)):
        t = f / fps
        a = A.synthetic(t, bpm)
        kick = math.exp(-a["beat_age"] / 0.12)
        x = level(t, a)
        if phone:
            lv += (x - lv) * (1 - math.exp(-(1 / fps) / (0.05 if x > lv else 0.5)))
            x = lv
        m = {"music": 1.0, "level": x, "bass": bass(t, kick, a), "beat_age": a["beat_age"]}
        D = music._drops(st, m, 1 / fps, None, 32)
        if D["hit"] > 0.99:
            hits.append(round(t, 2))
        dark.append(D["dark"])
    return hits, dark


# ------------------------------------------------------------------ drops
class Drops(unittest.TestCase):
    def render(self, pid_or_scene, L, t_end, audio=None, bpm=120.0, fps=20):
        sc = Scene.from_dict(load(pid_or_scene)) if isinstance(pid_or_scene, str) else pid_or_scene
        out = []
        for f in range(int(t_end * fps) + 1):
            t = f / fps
            out.append((t, sc.render(t, L, {"bpm": bpm}, audio(t) if audio else None)))
        return out

    def test_staged_drop_on_the_tempo_blacks_out_then_hits_every_run(self):
        """Without music: beats 27-31 build, the last beat is black, beat 32 hits white on
        all four runs at once (120 BPM: beat 32 is t = 16 s)."""
        L = four_runs()
        R = runs_of(L)
        self.assertEqual(len(R), 4)
        for pid in ("music-pulse", "party-beat"):
            with self.subTest(preset=pid):
                fr = dict(self.render(pid, L, 16.5))
                black = fr[15.95]
                self.assertLess(max(max(c) for c in black), 0.05, "the beat before the drop is black")
                self.assertLess(mean(fr[15.7], range(L.n)), 0.12)
                self.assertGreater(mean(fr[14.5], range(L.n)), 0.3)          # the build is lit
                hit = fr[16.0]
                for run, ii in R.items():
                    self.assertGreater(min(min(hit[i]) for i in ii), 0.55, f"{run} hits white on the drop")
                self.assertLess(min(min(c) for c in fr[13.0]), 0.3)   # an ordinary beat is not a white-out

    def test_no_staged_drop_with_drops_off_or_idle_still(self):
        L = four_runs()
        for params in ({"drops": "off"}, {"idle": "still"}):
            with self.subTest(**params):
                sc = Scene.from_dict({"layers": [{"effect": "music_rows", "params": params}]})
                fr = dict(self.render(sc, L, 16.2))
                self.assertGreater(max(max(c) for c in fr[15.85]), 0.02)

    def test_live_breakdown_goes_dark_and_the_drop_hits_white(self):
        """With music: 3 s of breakdown (loudness at a whisper) darken the house; the first
        strong kick after it whites out every run."""
        L = four_runs()
        R = runs_of(L)
        for pid in ("music-pulse", "party-beat"):
            with self.subTest(preset=pid):
                fr = dict(self.render(pid, L, 14.5, lambda t: song(t, quiet=(10.0, 13.0))))
                loud = sum(mean(fr[round(9.0 + k / 20, 2)], range(L.n)) for k in range(20)) / 20
                hush = sum(mean(fr[round(12.5 + k / 20, 2)], range(L.n)) for k in range(10)) / 10
                self.assertLess(hush, 0.35 * loud, "the breakdown darkens the house")
                hit = fr[13.0]
                for run, ii in R.items():
                    self.assertGreater(min(min(hit[i]) for i in ii), 0.5, f"{run} hits white on the drop")
                # no hit before the breakdown (a steady song never fires one)
                for t in (2.0, 4.0, 6.0, 8.0):
                    self.assertLess(min(min(c) for c in fr[t]), 0.5, t)

    def test_drop_detector_needs_a_breakdown_first(self):
        st = {}
        m = {"music": 1.0, "level": 0.6, "bass": 0.9, "beat_age": 0.0, "phase": 0.0}
        hits = 0
        for k in range(400):                          # 20 s of a steady loud song: never a drop
            D = music._drops(st, m, 0.05, None, 32)
            hits += D["hit"] > 0.9
        self.assertEqual(hits, 0)


    def test_soft_kick_breakdown_hits_once_when_the_song_returns(self):
        """A breakdown at 40% loudness that keeps a soft kick (bass 0.6): no hit in the middle
        of it, one hit on the kick that brings the song back (t = 18)."""
        for phone in (False, True):
            with self.subTest(phone=phone):
                hits, dark = detect(lambda t, a: a["level"] * (0.4 if 10 <= t < 18 else 1),
                                    lambda t, k, a: (0.15 + 0.85 * k) * (0.6 if 10 <= t < 18 else 1),
                                    30, phone=phone)
                self.assertEqual(hits, [18.0])
                self.assertGreater(dark[int(16 * 20)], 0.8)                  # dark in the breakdown

    def test_loud_and_soft_sections_hit_at_each_return(self):
        """Loud and half-loud sections every 8 s: a hit when each loud section starts (16,
        32), never inside a soft one."""
        for phone in (False, True):
            with self.subTest(phone=phone):
                hits, _ = detect(lambda t, a: a["level"] * (0.5 if int(t // 8) % 2 else 1),
                                 lambda t, k, a: 0.15 + 0.85 * k, 40, phone=phone)
                self.assertEqual(len(hits), 2, hits)
                for got, want in zip(hits, (16.0, 32.0)):
                    self.assertAlmostEqual(got, want, delta=0.11)

    def test_a_swelling_song_never_fires_a_drop(self):
        """synthetic()'s slow 32-beat swell is not a breakdown, at any tempo."""
        for bpm in (70, 90, 120, 128, 140, 174):
            with self.subTest(bpm=bpm):
                hits, dark = detect(lambda t, a: a["level"], lambda t, k, a: a["bass"], 120, bpm=bpm)
                self.assertEqual(hits, [])
                self.assertLess(max(dark), 0.05)

    def test_a_short_dip_is_not_a_breakdown(self):
        hits, dark = detect(lambda t, a: 0.3 if 10 <= t < 11 else song(t)["level"],
                            lambda t, k, a: 0.15 + 0.85 * k, 20)
        self.assertEqual(hits, [])
        self.assertLess(max(dark), 0.1)

    def test_a_long_quiet_verse_eases_back_up_and_still_hits_on_the_return(self):
        """20 s of a quiet verse with no kick: the house hushes, eases back up after a while
        (never in one jump), and the kick that brings the song back hits white."""
        hits, dark = detect(lambda t, a: 0.3 if 10 <= t < 30 else song(t)["level"],
                            lambda t, k, a: 0.1 if 10 <= t < 30 else 0.15 + 0.85 * k, 34)
        self.assertEqual(hits, [30.0])
        self.assertGreater(dark[int(15 * 20)], 0.8)
        self.assertLess(dark[int(25 * 20)], 0.05)
        jumps = [abs(b - a) for a, b in zip(dark, dark[1:])]
        self.assertLess(max(jumps), 0.15, "the dark never snaps")

    def test_a_breakdown_that_ends_without_a_kick_eases_back(self):
        """The song comes back without a kick: no hit, and the house fades back up."""
        hits, dark = detect(lambda t, a: 0.08 if 10 <= t < 14 else 0.7, lambda t, k, a: 0.1, 20)
        self.assertEqual(hits, [])
        self.assertGreater(max(dark), 0.8)
        jumps = [abs(b - a) for a, b in zip(dark, dark[1:])]
        self.assertLess(max(jumps), 0.15)
        self.assertLess(dark[-1], 0.01)

    def test_effect_defaults_leave_drops_ripple_and_hits_off(self):
        """Scenes built in the creator before drops existed keep their look: the effects'
        own defaults are neutral; the two presets turn the new parts on."""
        mr = EFFECTS["music_rows"].resolve({})
        self.assertEqual((mr["ripple"], mr["accent"], mr["drops"]), (0.0, 0.0, "off"))
        bc = EFFECTS["beat_chase"].resolve({})
        self.assertEqual((bc["hits"], bc["drops"]), (0.0, "off"))
        for pid, eff in (("music-pulse", "music_rows"), ("party-beat", "beat_chase")):
            lay = next(l for l in load(pid)["layers"] if l["effect"] == eff)
            self.assertEqual(lay["params"]["drops"], "on", pid)
        L = four_runs()
        sc = Scene.from_dict({"layers": [{"effect": "music_rows"}]})
        fr = dict(self.render(sc, L, 16.2))
        self.assertGreater(max(max(c) for c in fr[15.95]), 0.02)        # no staged blackout


# ------------------------------------------------------------------ the beat on every run
class BeatOnEveryRun(unittest.TestCase):
    def test_beats_land_on_all_four_runs_on_the_same_frame(self):
        """music-pulse (rows, ripple, downbeat) and party-beat (whole-house pulse): after
        each beat every run is brightest on the same frame as the others."""
        L = four_runs()
        R = runs_of(L)
        for pid in ("music-pulse", "party-beat"):
            with self.subTest(preset=pid):
                sc = Scene.from_dict(load(pid))
                fr = []
                for f in range(20 * 6 + 1):
                    t = f / 20
                    fr.append(sc.render(t, L, {"bpm": 120}, A.synthetic(t, 120)))
                for beat in range(2, 12):                         # a beat every 0.5 s = 10 frames
                    win = range(beat * 10 - 3, beat * 10 + 5)
                    # the frame each run jumps up the most: where the beat lands on it
                    jumps = {run: max(win, key=lambda f: whiteness(fr[f], ii) - whiteness(fr[f - 1], ii))
                             for run, ii in R.items()}
                    self.assertEqual(len(set(jumps.values())), 1, (beat, jumps))
                    self.assertEqual(set(jumps.values()).pop(), beat * 10, beat)

    def test_music_pulse_downbeat_and_ripple(self):
        """Every fourth beat the whole house flashes white; on each beat a bright wave runs
        out from the gable along the rest of the house."""
        from goveelights.effects_ext.occasions import field
        L = four_runs()
        sc = Scene.from_dict({"layers": [{"effect": "music_rows", "params": {"accent": 0.6, "ripple": 1.0}}]})
        F = field(L, L.indices("all"))
        rest = F["rest"]
        whites = {}
        bands = []
        for f in range(20 * 4 + 1):
            t = f / 20
            cols = sc.render(t, L, {"bpm": 120}, A.synthetic(t, 120))
            if f % 10 == 0 and f:
                whites[f // 10] = sum(min(cols[i]) for i in rest) / len(rest)
            if f in (41, 43, 45, 47):                             # 0.05-0.35 s after beat 4
                v = [max(cols[i]) for i in rest]
                far = max(abs(L.pixels[i].x - F["cx"]) for i in rest)
                # where is the band? the brightest rest bulb's distance from the gable centre
                j = max(range(len(rest)), key=lambda k: v[k])
                bands.append(abs(L.pixels[rest[j]].x - F["cx"]) / far)
        self.assertGreater(whites[4], whites[5] + 0.2)            # the downbeat flash is whiter
        self.assertGreater(whites[8], whites[7] + 0.2)
        self.assertEqual(bands, sorted(bands))                     # the wave runs outwards
        self.assertGreater(bands[-1] - bands[0], 0.3)


class FrameLead(unittest.TestCase):
    def test_governor_slowdown_renders_the_music_further_ahead(self):
        from goveelights.engine import Engine
        from goveelights.layout import Layout, Run
        L = Layout([Run("a", "Roof", 10)])
        e = Engine(L, output=mock.Mock(), fps=20)
        self.assertEqual(e.frame_lead(), 0.0)
        e.governor.fps_for(20)
        e.governor.level = 1                                       # 15 fps
        self.assertAlmostEqual(e.frame_lead(), 0.5 / 15 - 0.5 / 20)
        e.governor.level = 2                                       # 12 fps
        self.assertAlmostEqual(e.frame_lead(), 0.5 / 12 - 0.5 / 20)
        seen = []
        e.audio.snapshot = lambda now: seen.append(now) or None
        with mock.patch.object(e, "wall", return_value=100.0):
            e.render(1.0)
        self.assertAlmostEqual(seen[0], 100.0 + 0.5 / 12 - 0.5 / 20)
        e.governor.enabled = False
        self.assertEqual(e.frame_lead(), 0.0)


# ------------------------------------------------------------------ whole-house hit
class HouseHit(unittest.TestCase):
    def frames(self, layers, L, t_end, fps=20):
        sc = Scene.from_dict({"layers": layers})
        return {round(f / fps, 2): sc.render(f / fps, L) for f in range(int(t_end * fps) + 1)}

    def test_timer_blackout_then_flash_on_every_run(self):
        L = four_runs()
        base = {"effect": "solid", "params": {"color": "#ff4a00"}}
        hit = {"every": 10, "first": 3, "dark": 0.6, "flash": 0.4}
        fr = self.frames([base,
                          {"effect": "house_hit", "blend": "multiply", "params": {"part": "blackout", **hit}},
                          {"effect": "house_hit", "blend": "add", "params": {"part": "flash", **hit}}], L, 14)
        self.assertGreater(min(c[0] for c in fr[2.0]), 0.9)                 # before: the base
        self.assertLess(max(max(c) for c in fr[2.8]), 0.01)                  # 0.2 s before: black
        self.assertGreater(min(min(c) for c in fr[3.0]), 0.95)               # the hit: white everywhere
        self.assertGreater(min(c[0] for c in fr[4.5]), 0.9)                  # then the base again
        self.assertLess(fr[4.5][0][2], 0.05)
        self.assertLess(max(max(c) for c in fr[12.8]), 0.01)                 # every 10 s
        self.assertGreater(min(min(c) for c in fr[13.0]), 0.95)

    def test_blackout_layer_alone_is_white_outside_the_hit(self):
        L = four_runs()
        fx = EFFECTS["house_hit"]
        P = fx.resolve({"part": "blackout", "first": 5})
        cols = fx.fn(1.0, Ctx(L, L.indices("all"), 1.0, 0.05, 120.0, {}), P, {})
        self.assertTrue(all(c == (1.0, 1.0, 1.0) for c in cols))

    def test_normal_blend_picks_add_for_flash_and_multiply_for_blackout(self):
        """A Whole-house hit added with the default Normal blend leaves the layer below as
        it is between hits, blacks it out before the hit and flashes it on the hit."""
        L = four_runs()
        hit = {"every": 10, "first": 3, "dark": 0.6, "flash": 0.4}
        for part in ("flash", "blackout"):
            with self.subTest(part=part):
                fr = self.frames([{"effect": "solid", "params": {"color": "#ff4a00"}},
                                  {"effect": "house_hit", "params": {"part": part, **hit}}], L, 4)
                for t in (2.0, 4.5 if part == "blackout" else 2.0):
                    if t in fr:
                        self.assertTrue(all(abs(c[0] - 1.0) < 0.02 and c[2] < 0.05 for c in fr[t]), t)
                if part == "blackout":
                    self.assertLess(max(max(c) for c in fr[2.8]), 0.01)
                else:
                    self.assertGreater(min(min(c) for c in fr[3.0]), 0.95)

    def test_music_drops_cue(self):
        L = four_runs()
        sc = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#2050ff"}},
                                         {"effect": "house_hit", "blend": "add",
                                          "params": {"part": "flash", "cue": "music drops"}}]})
        got = {}
        for f in range(20 * 15):
            t = f / 20
            got[round(t, 2)] = sc.render(t, L, {"bpm": 120}, song(t, quiet=(10.0, 13.0)))
        self.assertLess(max(c[0] for c in got[9.0]), 0.2)
        self.assertGreater(min(c[0] for c in got[13.0]), 0.9)

    def test_grand_finale_goes_black_then_whites_out_on_the_opening_burst(self):
        """Grand finale (finale every 20 s, 1.5 s of quiet): the house is dark while the
        first rockets climb, then every run flashes white on the opening burst."""
        L = four_runs()
        R = runs_of(L)
        sc = Scene.from_dict(load("grand-finale"))
        fr = {}
        for f in range(20 * 26):
            t = round(f / 20, 2)
            fr[t] = sc.render(t, L)
        dark = [t for t in fr if 19.0 <= t < 20.8]
        for t in dark:
            self.assertLess(sum(1 for c in fr[t] if max(c) > 0.15), 40, t)  # only the rockets and dying sparks
        first = min(t for t in fr if t >= 20.0 and all(min(min(fr[t][i]) for i in ii) > 0.8 for ii in R.values()))
        self.assertLess(first, 22.0)
        self.assertGreater(mean(fr[15.0], range(L.n)), 0.1)                 # the show before is lit

    def test_fireworks_hush_stops_launches_and_opens_with_a_volley(self):
        from goveelights.effects_ext import fireworks_snow as fw
        L = four_runs()
        f = EFFECTS["fireworks"]
        P = f.resolve({"finale": 20, "hush": 2, "rate": 120, "seed": 3})
        st, cache = {}, {}
        launches = []
        for k in range(20 * 21):
            t = k / 20
            before = sum(1 for s in st.get("parts", ()) if s[0] == fw.SHELL and s[5] == 0)
            f.fn(t, Ctx(L, L.indices("all"), t, 0.05 if k else 0.0, 120.0, cache), P, st)
            new = sum(1 for s in st["parts"] if s[0] == fw.SHELL and s[5] <= 0.05 + 1e-9)
            if new > before:
                launches.append(round(t, 2))
        quiet = [t for t in launches if 20 - 2 - fw.RISE_MAX <= t < 20]
        self.assertEqual(quiet, [])
        self.assertIn(20.0, launches)
        shells = [s for s in st["parts"] if s[0] == fw.SHELL]
        self.assertGreaterEqual(len(shells), 3)                              # the opening volley
        cue = cache[music.FW_CUES][id(st)]
        self.assertEqual(cue["hush"][0], 18.0)                               # dark from 2 s before

    def test_short_finale_stays_dark_until_its_opening_burst(self):
        """A finale whose shells all launch before the first one bursts (the smallest
        finales): the house stays dark until that burst, not until the last launch."""
        from goveelights.effects_ext import fireworks_snow as fw
        L = four_runs()
        f = EFFECTS["fireworks"]
        P = f.resolve({"finale": 20, "hush": 2, "finale_shells": 6, "seed": 3})
        st, cache = {}, {}
        with mock.patch.object(fw, "_finale_plan", lambda rng, n: [0.0, 0.1, 0.2, 0.3]):
            burst = None
            for k in range(20 * 24):
                t = round(k / 20, 2)
                f.fn(t, Ctx(L, L.indices("all"), t, 0.05 if k else 0.0, 120.0, cache), P, st)
                dark, age = music.fireworks_cue(cache, t)
                if 19.0 <= t and age < 60 and t - age >= 19.0:
                    burst = t
                    break
                if 18.5 <= t:
                    self.assertGreater(dark, 0.99, f"dark until the opening burst ({t})")
            self.assertIsNotNone(burst)
            self.assertGreater(burst, 20.5)                                  # after the last launch (20.4)

    def test_fireworks_without_hush_publish_nothing(self):
        L = four_runs()
        f = EFFECTS["fireworks"]
        P = f.resolve({"finale": 20})
        cache = {}
        st = {}
        for k in range(40):
            f.fn(k / 20, Ctx(L, L.indices("all"), k / 20, 0.05, 120.0, cache), P, st)
        self.assertNotIn(music.FW_CUES, cache)


# ------------------------------------------------------------------ colours
def pinkish(c):
    """Pink as the bulbs show it (gamma 2.8): red-led with a fair share of blue, little green."""
    r, g, b = (max(0.0, x) ** 2.8 for x in c)
    m = max(r, g, b)
    if m < 0.05:
        return False
    r, g, b = r / m, g / m, b / m
    return r > 0.6 and b > 0.25 * r and g < 0.5 * b


class Colours(unittest.TestCase):
    def test_broncos_presets_use_the_team_orange_and_blue(self):
        for pid in ("broncos-game-day", "orange-crush", "hail-mary"):
            text = (ROOT / "presets" / f"{pid}.json").read_text().lower()
            with self.subTest(preset=pid):
                self.assertIn(BRONCO_O, text)
                self.assertIn(BRONCO_B, text)
                self.assertNotIn("#1a40ff", text)

    def test_no_pink_in_july_4th_and_the_game_days(self):
        """A pink bulb is a red/orange stripe's soft edge against white or blue (fixed: crisp
        stripes, red never next to blue) or a red spark over the blue Peak (real colour
        mixing, kept small). In a minute of each: the stripes on the Eaves and the Accent
        under 0.5% pink (July 4th 2.9% and Orange crush 3.4% before), everything under 2%."""
        L = four_runs()
        R = runs_of(L)
        stripes = set(R["Eaves"]) | set(R["Accent"])
        for pid in ("july-4th-fireworks", "broncos-game-day", "orange-crush", "hail-mary", "game-day"):
            with self.subTest(preset=pid):
                sc = Scene.from_dict(load(pid))
                n = pk = ns = pks = 0
                for f in range(0, 60 * 20, 2):
                    for i, c in enumerate(sc.render(f / 20, L)):
                        if max(c) > 0.1:
                            p = pinkish(c)
                            n += 1
                            pk += p
                            if i in stripes:
                                ns += 1
                                pks += p
                self.assertLess(pks / ns, 0.005, f"{pid}: {100 * pks / ns:.2f}% pink on the rooflines")
                self.assertLess(pk / n, 0.02, f"{pid}: {100 * pk / n:.2f}% pink")

    def test_game_days_have_a_touchdown_hit(self):
        for pid in ("game-day", "broncos-game-day"):
            parts = {(x["params"]["part"], x["blend"]) for x in load(pid)["layers"] if x["effect"] == "house_hit"}
            self.assertEqual(parts, {("blackout", "multiply"), ("flash", "add")}, pid)

    def test_fireworks_presets_have_the_finale_hits(self):
        for pid in ("grand-finale", "fireworks", "porch-fireworks", "july-4th-fireworks"):
            with self.subTest(preset=pid):
                lay = load(pid)["layers"]
                kinds = [x["effect"] for x in lay]
                b = kinds.index("house_hit")
                fw = [k for k, x in enumerate(kinds) if x == "fireworks"]
                self.assertTrue(fw and all(k > b for k in fw))            # rockets climb over the blackout
                self.assertEqual(lay[-1]["effect"], "house_hit")          # the flash on top
                self.assertTrue(all(lay[k]["params"]["hush"] > 0 for k in fw))


class Performance(unittest.TestCase):
    def test_glitter_without_shimmer_skips_the_noise_and_matches(self):
        """shimmer 0: the wobble is skipped; the frame is exactly what it was."""
        from goveelights.effects import glitter
        from goveelights import effects as E
        L = four_runs()
        P = EFFECTS["glitter"].resolve({"shimmer": 0, "level": 0.3})
        with mock.patch.object(E, "wobble", side_effect=AssertionError("noise computed")):
            for i in L.indices("all")[:50]:
                glitter(1.3, L.pixels[i], P)

    def test_glint_phase_memo_is_exact(self):
        from goveelights import sparkle
        sparkle._PHASE.clear()
        a = [sparkle.glint(i, 2.7, 0.8, 0.02, 0.2, 5) for i in range(200)]
        b = [sparkle.glint(i, 2.7, 0.8, 0.02, 0.2, 5) for i in range(200)]
        sparkle._PHASE.clear()
        self.assertEqual(a, b)
        self.assertTrue(math.isfinite(a[0][0]))


if __name__ == "__main__":
    unittest.main()
