"""Browser check of Play -> Music (tests/ui_music.js) on an iPhone-sized screen, against a
real controller driving fake boxes: Chrome's fake microphone plays a generated WAV (drums,
a pad and a voice at 120 BPM) and the page's /api/beat updates carry sensible bands, kicks,
hats and singing; a generated WAV picked as a song is studied, its map POSTed to the real
server and kept there, played with position updates, tapped along to (the lights' own song
clock sets the song's timing) and forgotten. No JS errors, no horizontal scroll, 44 px touch targets. Skipped when node or
Playwright is missing, or not on Linux (the fakes bind 127.0.0.N).
MUSIC_SHOTS=<dir> saves screenshots of the card."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"
SYNTH = ROOT / "tests" / "music_synth.js"


def make_wavs(tmp: Path):
    code = f"""
const Y = require({json.dumps(str(SYNTH))}), fs = require('fs');
let sr = 48000, x = Y.buf(sr, 16);
Y.drums(x, sr, 120, 0, 16, {{kick: 0.6, snare: 0.35, hat: 0.2}}); Y.pad(x, sr, 0, 16, 0.05); Y.vocal(x, sr, 0, 16, 0.25);
fs.writeFileSync({json.dumps(str(tmp / 'mic.wav'))}, Y.wav(x, sr));
sr = 44100; x = Y.buf(sr, 24);
Y.drums(x, sr, 120, 0.5, 24, {{kick: 0.5, snare: 0.3, hat: 0.15}}); Y.pad(x, sr, 0, 24, 0.08); Y.vocal(x, sr, 8, 20, 0.2);
fs.writeFileSync({json.dumps(str(tmp / 'Test Song.wav'))}, Y.wav(x, sr));
"""
    subprocess.run(["node", "-e", code], check=True, timeout=120)
    return tmp / "mic.wav", tmp / "Test Song.wav"


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class MusicInTheBrowser(unittest.TestCase):
    def test_listen_and_play_a_song(self):
        from goveelights import controller as C
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        base = 20 + (os.getpid() * 13) % 200
        house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
        macs = ",".join(m for m, _ in house)
        fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts", "93,108,60",
                                 "--quiet", "--base", str(base), "--macs", macs],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(fake.stdout.close)
        self.addCleanup(fake.wait, 5)
        self.addCleanup(fake.terminate)
        self.assertIn("fake devices", fake.stdout.readline())
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        mic, song = make_wavs(tmp)
        cfg = Config(tmp / "govee_config.json")
        cfg.import_layout(OWNER, create_missing=True)
        for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
            d["ip"] = f"127.0.0.{base + k}"
            d["sku"] = "H805A"
        cfg.data["schedule"]["enabled"] = False
        cfg.save()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("MUSIC_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_music.js"), f"http://127.0.0.1:{srv.server_address[1]}/",
                              str(mic), str(song), *([shots] if shots else [])], capture_output=True, text=True,
                             timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out["errors"])
        self.assertEqual(out["overflow"], [], out["overflow"])
        self.assertEqual(out["small"], [], out["small"])
        self.assertEqual(out["steps"], ["idle", "listened", "studied", "played", "forgot"], out["steps"])
        idle = out["idle"]
        self.assertTrue(idle["pcHidden"])                  # a phone can't share its own sound
        self.assertTrue(idle["playerHidden"])
        self.assertEqual(idle["pick"], "🎵 Play a song")
        self.assertEqual(idle["asked"], [])               # nothing asked of the song endpoints with the page
        self.assertFalse(idle["savedOpen"])

        # --- listening: the updates the real server took
        self.assertTrue(out["worklet"])                   # raw samples through the AudioWorklet tap
        beats = [b["body"] for b in out["beats"] if not b["body"].get("stop")]
        self.assertGreater(len(beats), 8 * 12, len(beats))            # ~20 a second for ~9 s
        span = (out["beats"][-1]["at"] - out["beats"][0]["at"]) / 1000
        self.assertLessEqual(len(beats) / max(span, 1), 30)           # never more than MAX_RATE
        self.assertTrue(all(s == 200 for s in out["beatReplies"]), set(out["beatReplies"]))
        for b in beats:
            self.assertEqual(b["source"], "mic")
            self.assertEqual(len(b["bands"]), 8)
            self.assertEqual(len(b["chroma"]), 12)
            self.assertTrue(all(0 <= v <= 1 for v in b["bands"] + b["chroma"]))
            for k in ("level", "bass", "vocal", "harmonic", "percussive", "bright", "energy", "kick", "snare", "hat"):
                self.assertTrue(0 <= b[k] <= 1, (k, b[k]))
            for k in ("kick", "snare", "hat"):
                if b[k]:
                    self.assertTrue(0 <= b[k + "_ago"] <= 3000)
                else:
                    self.assertNotIn(k + "_ago", b)
            self.assertIsInstance(b["section"], int)
            self.assertIsInstance(b["drop"], bool)
            self.assertTrue(b["key"] is None or 0 <= b["key"] <= 11)
        late = beats[len(beats) // 3:]
        kicks = sum(1 for b in late if b["kick"])
        hats = sum(1 for b in late if b["hat"])
        secs = len(late) / 20
        self.assertGreater(kicks, 0.5 * secs, kicks)                   # a kick every second
        self.assertLess(kicks, 2.5 * secs, kicks)
        self.assertGreater(hats, 0.8 * secs, hats)                     # hats on the eighths
        self.assertGreater(max(max(b["bands"][:2]) for b in late), 0.5)
        self.assertGreater(max(b["bands"][6] for b in late), 0.3)
        self.assertGreater(sum(b["percussive"] for b in late) / len(late), 0.15)
        self.assertGreater(max(b["vocal"] for b in late), 0.3)          # the voice is heard over the drums
        self.assertTrue(any(b.get("bpm") for b in late))
        self.assertAlmostEqual(next(b["bpm"] for b in reversed(late) if b.get("bpm")), 120, delta=3)
        self.assertEqual(out["listening"]["pressed"], "true")
        self.assertIn("BPM", out["listening"]["note"])
        self.assertEqual(out["stopped"], {"on": False, "pressed": "false"})
        self.assertTrue(out["beats"][-1]["body"].get("stop"))

        # --- the song: one map, the contract's shape, the right tempo
        self.assertEqual(len(out["songMaps"]), 1, "picking the file again must not study it again")
        m = out["songMaps"][0]
        self.assertEqual(m["name"], "Test Song")
        self.assertAlmostEqual(m["duration"], 24, places=1)
        self.assertEqual(m["fps"], 50)
        self.assertEqual(m["n"], round(m["duration"] * 50))
        self.assertEqual(m["bandsN"], m["n"])
        self.assertEqual(m["frameKeys"], ["bands", "bright", "chroma", "energy", "harmonic", "percussive", "vocal"])
        self.assertEqual((len(m["band0"]), len(m["chroma0"])), (8, 12))
        self.assertAlmostEqual(m["bpm"], 120, delta=1)
        for b in m["beats"]:
            self.assertLess(abs((b - 0.5) / 0.5 - round((b - 0.5) / 0.5)) * 0.5, 0.03, b)
        for t, s in m["kicks"]:
            self.assertLess(abs((t - 0.5) - round(t - 0.5)), 0.03, t)
        self.assertGreater(m["hits"]["kick"], 18)
        self.assertGreater(m["hits"]["hat"], 40)
        self.assertGreater(m["downbeats"], 8)
        self.assertEqual(out["songReply"]["status"], 200, out["songReply"])
        sid = out["songReply"]["body"]["id"]
        self.assertRegex(sid, r"^test-song-[0-9a-f]{6}$")
        ready = out["ready"]
        self.assertEqual((ready["name"], ready["id"], ready["saved"]), ("Test Song", sid, " (1)"))
        self.assertIn("Studied in", ready["note"])
        self.assertIn("120 BPM", ready["note"])
        self.assertIn("screen on", ready["note"])

        # --- playing: position updates, pause, seek
        self.assertEqual(out["playing"]["btn"], "⏸ Pause")
        # nothing on the house followed music: the card offered a look that does, once a song played
        self.assertEqual((out["listening"]["noLook"], out["listening"]["lookMusic"]), (True, False))
        self.assertEqual((out["ready"]["micNote"], out["ready"]["noLook"]), (False, False))   # the mic's note is for Listen
        self.assertEqual((out["playing"]["noLook"], out["playing"]["micNote"]), (True, False))
        self.assertEqual(out["lookOn"], {"noLook": False, "lookMusic": True, "playing": "concert-whole-band"})
        self.assertGreater(out["playing"]["t"], 1.5)
        posts = [p for p in out["playPosts"] if not p.get("stop")]
        self.assertTrue(all(p["id"] == sid and p["rate"] == 1 for p in posts))
        playing = [p for p in posts if p["playing"]]
        self.assertGreater(len(playing), 10)                            # 4 a second (and play/seek)
        self.assertEqual([p["pos"] for p in playing[:6]], sorted(p["pos"] for p in playing[:6]))
        self.assertTrue(any(not p["playing"] for p in posts))           # pause is sent
        self.assertTrue(any(not p["playing"] and abs(p["pos"] - 12) < 0.1 for p in posts))   # and a seek
        self.assertEqual(out["paused"]["btn"], "▶ Play")
        self.assertIn("Paused: the house holds still", out["paused"]["note"])
        self.assertIn("is paused, so the house holds still for it", out["pausedMap"])   # the Music map's Hearing line
        lapsed = out["lapsed"]                                          # paused and left for a minute
        self.assertFalse(lapsed["posting"], lapsed)
        self.assertEqual(lapsed["posts"][-1], {"stop": True}, lapsed)   # the lights let go at once
        self.assertLessEqual(len(lapsed["posts"]), 2, lapsed)           # (after the last heartbeat at most)
        self.assertEqual(lapsed["after"], 0, lapsed)
        self.assertIn("went back to its look", lapsed["note"])

        # --- tap along: taps 0.1 s after the beats -> the lights for songs go 100 ms later
        self.assertEqual(len(out["calibrations"]), 1, out["calibrations"])
        self.assertEqual(out["calibrations"][0]["source"], "song")
        self.assertEqual(len(out["calibrations"][0]["taps"]), 8)
        self.assertEqual(out["calReply"]["status"], 200, out["calReply"])
        cal = out["calReply"]["body"]
        self.assertAlmostEqual(cal["error_ms"], 100, delta=35)
        self.assertAlmostEqual(cal["offset_ms"], 70 - 100, delta=35)
        self.assertIn("Set:", out["tap"]["res"])
        self.assertEqual(ctl.music_offsets()["song"], cal["offset_ms"])        # kept by the lights

        # --- forgetting asks first and only then sends DELETE
        self.assertEqual(out["reused"], 1)
        self.assertEqual(len(out["deletes"]), 1)
        self.assertEqual(out["deletes"][0][0], "DELETE")
        self.assertTrue(out["deletes"][0][1].endswith("/api/song?id=" + sid))
        self.assertEqual(ctl.songs.list(), [])            # the study is gone from the lights computer
        self.assertEqual(out["forgot"], {"player": True, "n": " (0)", "list": "None yet."})

        # --- a desktop browser offers the PC's own sound, and says what to tick without it
        self.assertEqual(out["desktop"], {"pc": True, "text": "🖥 Listen to this PC"})
        pc = out["pcNote"]
        self.assertEqual((pc["on"], pc["src"], pc["pressed"], pc["mic"], pc["video"]), (True, "pc", "true", "false", 0), pc)
        self.assertEqual(pc["text"], "🖥 Listening to this PC")
        self.assertGreater(len(out["pcBeats"]), 20)
        self.assertEqual(set(out["pcBeats"]), {"pc"})
        self.assertTrue(out["pcStop"])
        self.assertFalse(out["pcNoSound"]["on"])
        self.assertIn("No sound came with the share", out["pcNoSound"]["note"])
        self.assertIn("Share system audio", out["pcNoSound"]["note"])


if __name__ == "__main__":
    unittest.main()
