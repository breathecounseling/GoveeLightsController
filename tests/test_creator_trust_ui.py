"""Browser check of the effect creator's trust and live feel (tests/ui_creator_trust.js) at
390x844 against a real controller driving fake boxes (tools/fake_govee.py, the owner's
layout). The effect creator audit, track A:
  - dragging a slider moves the house while the finger moves, not only on release;
  - one tap reaches the bulbs fast;
  - Start over / Open... with unsaved changes ask Keep editing / Discard / Save first, and
    Undo brings the old scene back;
  - after playing something on Play, Create shows that (no stale editor putting the old
    scene back on the first nudge), or asks when there are unsaved changes;
  - opening "moves by itself" and closing it changes nothing;
  - Randomize then Undo gives back the preset (Save, not only Save as new);
  - Save as new with a name you used asks "Replace?"; built-ins offer Save as my version,
    Restore the original, and never Delete.
The house frames are sampled here, in the server process (what the engine sends the boxes).
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N).
CREATOR_TRUST_SHOTS=<dir> saves screenshots."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"


class FrameSampler:
    """What the engine is doing, stamped in ms since the epoch (the browser's Date.now() runs on
    the same clock): every change of its output frame, and every change of the scene it renders
    (the first layer's opacity, the slider the browser drags). The owner's layout keeps every
    frame alive (calibration and light craft), so frame changes alone don't show an edit; an edit
    reaches the bulbs on the first frame after its scene arrives."""

    def __init__(self, ctl):
        self.ctl, self.changes, self.scenes, self._stop = ctl, [], [], threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        last = lastop = None
        while not self._stop.is_set():
            h = self.ctl.frame_hex()
            now = time.time() * 1000
            if h != last:
                self.changes.append((now, hash(h)))
                last = h
            try:
                op = round(float(self.ctl.scene_dict["layers"][0].get("opacity", 1)), 3)
            except (TypeError, KeyError, IndexError):
                op = None
            if op != lastop:
                self.scenes.append((now, op))
                lastop = op
            time.sleep(0.002)

    def stop(self):
        self._stop.set()
        self.t.join(2)

    def to_bulbs(self, t):
        """ms from an input at t to the first frame rendered with the scene it sent, or None."""
        sc = next((ts for ts, _ in self.scenes if ts > t), None)
        fr = sc and next((ts for ts, _ in self.changes if ts > sc), None)
        return None if fr is None else fr - t

    def scene_values(self, t0, t1):
        """distinct values the house rendered between t0 and t1 (a slider drag's steps)"""
        return len({op for ts, op in self.scenes if t0 <= ts <= t1})


def serve(test):
    """A controller on the owner's layout with fake boxes, its app server, and a frame sampler."""
    from goveelights import controller as C
    from goveelights.app_server import Server, make_handler
    from goveelights.auth import Auth
    from goveelights.config import Config
    tmp = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, tmp, True)           # last, once the threads are gone (a late discovery reply saves the config)
    pre = set(threading.enumerate())
    test.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
    base = 30 + (os.getpid() * 13) % 190                # a range of its own (other runs may be going)
    house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
    fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts", "93,108,60,108",
                             "--quiet", "--base", str(base), "--macs", ",".join(m for m, _ in house)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    test.addCleanup(fake.stdout.close)
    test.addCleanup(fake.wait, 5)
    test.addCleanup(fake.terminate)
    test.assertIn("fake devices", fake.stdout.readline())
    cfg = Config(tmp / "govee_config.json")
    cfg.import_layout(OWNER, create_missing=True)
    for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
        d["ip"] = f"127.0.0.{base + k}"
        d["sku"] = "H805A"
    cfg.data["schedule"]["enabled"] = False
    cfg.save()
    ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
    test.addCleanup(ctl.shutdown)
    srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    sampler = FrameSampler(ctl)
    test.addCleanup(sampler.stop)
    return f"http://127.0.0.1:{srv.server_address[1]}/", ctl, sampler


def run_js(test, script, url, shots=""):
    res = subprocess.run(["node", str(ROOT / "tests" / script), url, shots], capture_output=True, text=True,
                         timeout=300, env={**os.environ, "NODE_PATH": NODE_PATH})
    test.assertEqual(res.returncode, 0, res.stderr)
    return json.loads(res.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class HistoryAndPush(unittest.TestCase):
    """The editor's history and live push on their own (node, no browser)."""
    HARNESS = """
let draft = null, draftId = null, sel = 0, loadSeq = 0, savedSnap = null, ST = {live: false}, panel = 'source', PRESETS = [];
const hist = {u: [], r: [], last: null}, posts = [], asked = [];
const $ = () => ({classList: {remove() {}, contains: () => false}}), renderEditor = () => {}, renderLayers = () => {}, staleBar = () => {}, undoUI = () => {}, nameUI = () => {};
const tabTo = () => {}, openSheet = (t) => asked.push(t), closeSheet = () => {}, toast = () => {}, esc = s => s;
const h = () => ({querySelector: () => ({})});
let reply = 0; const post = (p, b) => { posts.push([Date.now(), JSON.parse(JSON.stringify(b.scene.layers[0]))]); return new Promise(z => setTimeout(() => z({ok: true}), reply)) };
const blankLayer = (effect='gradient', extra={}) => ({effect, params:{}, blend:'normal', opacity:1, target:'all', enabled:true, mod:{}, fx:[], ...extra});
function debounce(fn, ms){ let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms) } }
function norm(){ draft.layers.forEach(L => { L.params ||= {}; L.mod ||= {}; L.fx ||= [] }) }
let getReply = null; const get = async p => getReply;
"""
    NAMES = ("snap", "histEntry", "isDirty", "markSaved", "commit", "commitSoon", "resetHistory", "restore", "undo", "redo",
             "PUSH_GAP", "push", "pumpPush", "changed", "askUnsaved", "blankScene", "loadDraft", "newScene", "editPreset",
             "goneIds", "housePlayingDraft", "forgetSaved")

    def run_js(self, body):
        from test_r3_web import APP, extract, run_node
        src = "\n".join(extract(APP, n) for n in self.NAMES)
        return run_node(self.HARNESS + "let pushWant = false, pushBusy = false, pushTimer = null, pushAt = -1e9, pushFresh = false;\n" + src + body)

    def test_loading_another_scene_is_undoable_with_its_id_and_selection(self):
        out = self.run_js("""
loadDraft({name:'Mine', layers:[blankLayer('solid'), blankLayer('twinkle')]}, 'mine', 1);
draft.layers[1].opacity = 0.5; commit();
const d1 = isDirty();
loadDraft({name:'Candy', layers:[blankLayer('candy_cane')]}, 'candy-cane');      // (after Discard)
const d2 = isDirty();
undo();
const back = [draftId, sel, draft.layers[1].opacity, isDirty()];
redo();
const fwd = [draftId, draft.name];
undo(); markSaved();
console.log(JSON.stringify([d1, d2, back, fwd, isDirty()]))""")
        self.assertEqual(out, [True, False, ["mine", 1, 0.5, True], ["candy-cane", "Candy"], False])

    def test_unsaved_changes_ask_and_a_clean_scene_does_not(self):
        out = self.run_js("""
loadDraft({name:'Mine', layers:[blankLayer('solid')]}, 'mine');
let went = 0; askUnsaved('q', () => went++);
draft.layers[0].opacity = 0.3;
askUnsaved('q', () => went++);
console.log(JSON.stringify([went, asked]))""")
        self.assertEqual(out, [1, ["Unsaved changes"]])

    def test_undo_after_delete_does_not_bring_back_a_saved_preset_that_is_gone(self):
        # Delete keeps the scene open, unsaved; Undo (or Redo) must not say "saved as del-me" again
        out = self.run_js("""
loadDraft({name:'Del me', layers:[blankLayer('solid')]}, 'del-me');
draft.layers[0].opacity = 0.5; commit(); markSaved();                     // saved twice, two entries
draft.layers[0].opacity = 0.4; commit();
forgetSaved('del-me');                                                    // what Delete does
const now = [draftId, isDirty()];
undo(); const u1 = [draftId, isDirty()];
undo(); const u2 = [draftId, isDirty()];
redo(); redo(); const r = [draftId, isDirty()];
console.log(JSON.stringify([now, u1, u2, r]))""")
        self.assertEqual(out, [[None, True], [None, True], [None, True], [None, True]])

    def test_the_house_playing_a_deleted_preset_still_counts_as_this_scene(self):
        # after Delete the house still carries the old id; coming back to Create must not ask
        out = self.run_js("""
loadDraft({name:'Del me', layers:[blankLayer('solid')]}, 'del-me');
draft.layers[0].opacity = 0.4; commit();
forgetSaved('del-me');
console.log(JSON.stringify([housePlayingDraft({kind:'scene', id:'del-me', name:'Del me'}),
  housePlayingDraft({kind:'preset', id:'del-me', name:'Del me'}),
  housePlayingDraft({kind:'preset', id:'icicles', name:'Icicles'})]))""")
        self.assertEqual(out, [True, True, False])

    def test_start_over_shows_the_blank_on_the_phone_too(self):
        # phone only: the blank goes to the engine so the drawing matches the editor (the house is dark)
        out = self.run_js("""
loadDraft({name:'Mine', layers:[blankLayer('solid')]}, 'mine');
ST.live = false; newScene();
setTimeout(() => console.log(JSON.stringify([posts.length, draft.name])), 50)""")
        self.assertEqual(out, [1, "New scene"])

    def test_push_sends_at_once_then_paced_one_at_a_time_and_always_the_last(self):
        out = self.run_js("""
loadDraft({name:'Mine', layers:[blankLayer('solid')]}, 'mine');
reply = 120;                                              // a slow link: each answer takes 120 ms
const t0 = Date.now(); let k = 0;
const iv = setInterval(() => { draft.layers[0].opacity = +(1 - ++k / 100).toFixed(2); push();
  if (k === 60) { clearInterval(iv); setTimeout(() => {
    const gaps = posts.slice(1).map((p, i) => p[0] - posts[i][0]);
    console.log(JSON.stringify({n: posts.length, first: posts[0][0] - t0, minGap: Math.min(...gaps), last: posts[posts.length-1][1].opacity}))
  }, 600) } }, 1000 / 60);""")
        self.assertLess(out["first"], 40)                          # the first change goes at once
        self.assertGreaterEqual(out["minGap"], 110)                # never two in flight on a slow link
        self.assertGreaterEqual(out["n"], 7)
        self.assertEqual(out["last"], 0.4)                         # the final value always goes


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class CreatorTrustInTheBrowser(unittest.TestCase):
    def test_trust_and_live_feel(self):
        url, ctl, sampler = serve(self)
        ctl.set_live(True, manual=False)                                      # the house shows what you edit
        shots = os.environ.get("CREATOR_TRUST_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        out = run_js(self, "ui_creator_trust.js", url, shots)
        sampler.stop()
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["steps"], ["drag", "tap", "guard", "stale", "mod", "random", "save", "builtin", "review"], out)

        # 1. live drag: >= 15 scene posts in a 2 s drag, >= 10 distinct house frames, the last
        #    post within 100 ms of release and carrying the final value
        d = out["drag"]
        self.assertGreaterEqual(d["posts"], 15, d)
        self.assertLessEqual(d["maxInFlight"], 1, d)
        self.assertGreaterEqual(sampler.scene_values(d["t0"], d["t1"]), 10, d)
        self.assertLessEqual(d["lastPostAfterRelease"], 100, d)
        self.assertAlmostEqual(d["serverOpacity"], d["finalOpacity"], places=2)
        d["houseSteps"] = sampler.scene_values(d["t0"], d["t1"])

        # 2. one tap to the bulbs: median <= 70 ms (input event -> the engine's frame changes)
        lat = [sampler.to_bulbs(t) for t in out["taps"]]
        self.assertNotIn(None, lat)
        lat.sort()
        med = lat[len(lat) // 2]
        out["tapMedianMs"] = round(med, 1)
        self.assertLessEqual(med, 70, lat)

        # 3. Start over / Open... with unsaved changes ask; Discard then Undo gives it back
        g = out["guard"]
        self.assertTrue(g["dirtyLabel"], g)
        self.assertEqual(g["sheetButtons"], ["Keep editing", "Discard", "Save first"], g)
        self.assertEqual(g["afterKeep"], "trust-solid", g)
        self.assertTrue(g["afterDiscardNew"], g)
        self.assertEqual(g["afterUndo"], {"id": "trust-solid", "opacity": g["dirtyOpacity"]}, g)
        self.assertEqual(g["openSheetButtons"], ["Keep editing", "Discard", "Save first"], g)
        self.assertEqual(g["afterSaveFirst"], "candy-cane", g)
        self.assertEqual(g["savedFirstOpacity"], g["openDirtyOpacity"], g)

        # 4. Play Candy cane -> Create shows it; a nudge doesn't bring back the old scene
        s = out["stale"]
        self.assertEqual(s["clean"]["draftId"], "candy-cane", s)
        self.assertEqual(s["clean"]["playingAfterNudge"], "candy-cane", s)
        self.assertTrue(s["dirty"]["bar"], s)
        self.assertIn("Icicles", s["dirty"]["barText"])
        self.assertEqual(s["dirty"]["afterEditThat"], "icicles", s)
        self.assertEqual(s["dirty"]["undoBack"], "trust-solid", s)

        # 5. opening "moves by itself" and closing with Done changes nothing
        self.assertEqual(out["mod"]["after"], {}, out["mod"])
        self.assertEqual(out["mod"]["dirty"], False, out["mod"])
        self.assertEqual(out["mod"]["afterChange"], 1, out["mod"])

        # 6. Randomize then Undo: the preset is back (its id too), and Save offers Save
        r = out["random"]
        self.assertIsNone(r["randomId"])
        self.assertEqual(r["undoId"], "trust-solid", r)
        self.assertIn("Save", r["saveButtons"], r)

        # 7. Save as new with a used name asks; Keep both makes a second; Replace replaces
        v = out["save"]
        self.assertIn("Replace", v["askText"], v)
        self.assertEqual(v["keptBoth"], "trust-solid-2", v)
        self.assertEqual(v["replaced"], "trust-solid", v)
        self.assertEqual(ctl.presets.get("trust-solid")["layers"][0]["opacity"], v["replacedOpacity"])

        # 8. built-ins: no Delete; Save as my version; Restore the original when overridden
        b = out["builtin"]
        self.assertNotIn("Delete preset", b["untouched"], b)
        self.assertEqual(b["untouched"][0], "Save as my version", b)
        self.assertIn("Save as new", b["untouched"], b)
        self.assertNotIn("Restore the original", b["untouched"], b)
        self.assertIn("Restore the original", b["overridden"], b)
        self.assertNotIn("Delete preset", b["overridden"], b)
        self.assertTrue(b["restored"], b)
        self.assertEqual(b["draftIdAfterRestore"], "icicles", b)
        self.assertIn("Delete preset", b["mine"], b)

        # 9. the review's cases
        v = out["review"]
        self.assertEqual(v["playingBefore"], "trust-solid", v)
        # Edit on the now-playing card while it already plays your unsaved scene: straight to Create
        self.assertEqual(v["editNowPlaying"], {"sheet": False, "id": "trust-solid", "name": "Trust solid",
                                               "opacity": 0.5, "dirty": True, "tab": True}, v)
        # the phone wakes on Create after the house moved on: no old scene back on the first nudge
        self.assertEqual(v["wakeClean"], "icicles", v)
        self.assertEqual(v["wakeNudgePlaying"], "icicles", v)
        self.assertTrue(v["wakeDirtyBar"], v)
        self.assertEqual(v["barButtons"], [["Edit Candy cane", True], ["Put my scene back on", False]], v)
        self.assertEqual(v["backOn"], "trust-solid", v)
        # every field on the Save sheet is a 44 px target
        self.assertTrue(v["saveInputs"] and all(hh >= 44 for _, hh in v["saveInputs"]), v)
        # Delete: open and unsaved; Undo doesn't bring back a "saved" preset that is gone
        self.assertEqual((v["afterDelete"]["id"], v["afterDelete"]["dirty"]), (None, True), v)
        self.assertEqual((v["afterDeleteUndo"]["id"], v["afterDeleteUndo"]["dirty"]), (None, True), v)
        self.assertFalse(v["barAfterDelete"], v)
        print("\ncreator trust:", json.dumps({"drag": out["drag"], "tapMedianMs": out["tapMedianMs"], "taps": lat}),
              file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
