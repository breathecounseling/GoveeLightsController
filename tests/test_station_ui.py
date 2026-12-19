"""Browser check of the radio station (tests/ui_station.js) on an iPhone-sized screen, against
a real controller driving fake boxes. The song study is the real server's; the station's own
endpoints (GET/POST /api/station, /api/station/cmd, PUT /api/song/audio and the visitor
page's station and audio) are stubbed in the browser exactly as the station contract
describes them (README, "Radio station"). Checks: a song added from the station sheet is
studied and its sound sent as a 16-bit stereo WAV in parts (44.1 kHz, or 48 kHz for a 48 kHz
file), a failed sound leaves "Add the audio", which sends it again; the playlist reorders,
asks before taking a song off and adds it back; On air from sunset until 10 pm; 88.1 FM (a
wrong number refused in plain words); on air; the printed yard sign says "Tune to 88.1 FM"
with the visitor QR code; the visitor page's Listen on your phone stays within 150 ms of the
station for 20 s; 🎤 Listen with lists the inputs, remembers the choice and uses it. No JS
errors, no horizontal scroll, 44 px touch targets. Skipped when node or Playwright is
missing, or not on Linux (the fakes bind 127.0.0.N). STATION_SHOTS=<dir> saves screenshots."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"
SYNTH = ROOT / "tests" / "music_synth.js"
TOKEN = "station-test-token-1234"
LAT, LON = 39.74, -104.99


def make_wavs(tmp: Path):
    code = f"""
const Y = require({json.dumps(str(SYNTH))}), fs = require('fs');
let sr = 44100, x = Y.buf(sr, 24);
Y.drums(x, sr, 120, 0.5, 24, {{kick: 0.5, snare: 0.3, hat: 0.15}}); Y.pad(x, sr, 0, 24, 0.08); Y.vocal(x, sr, 8, 20, 0.2);
fs.writeFileSync({json.dumps(str(tmp / 'Test Song.wav'))}, Y.wav(x, sr));
sr = 48000; x = Y.buf(sr, 12);
Y.drums(x, sr, 100, 0.2, 12, {{kick: 0.5, snare: 0.3, hat: 0.15}}); Y.pad(x, sr, 0, 12, 0.08);
fs.writeFileSync({json.dumps(str(tmp / 'Second Song.wav'))}, Y.wav(x, sr));
sr = 44100; x = Y.buf(sr, 40);
Y.drums(x, sr, 120, 0, 40, {{kick: 0.5, snare: 0.3, hat: 0.15}});
fs.writeFileSync({json.dumps(str(tmp / 'Long Song.wav'))}, Y.wav(x, sr));
"""
    subprocess.run(["node", "-e", code], check=True, timeout=120)
    return tmp / "Test Song.wav", tmp / "Second Song.wav", tmp / "Long Song.wav"


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class RadioStationInTheBrowser(unittest.TestCase):
    def test_station_sheet_sign_visitor_and_inputs(self):
        from goveelights import controller as C
        from goveelights import schedule as sched
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        base = 20 + (os.getpid() * 17) % 200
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
        song, song48, long_song = make_wavs(tmp)
        cfg = Config(tmp / "govee_config.json")
        cfg.import_layout(OWNER, create_missing=True)
        for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
            d["ip"] = f"127.0.0.{base + k}"
            d["sku"] = "H805A"
        cfg.data["schedule"].update(enabled=False, lat=LAT, lon=LON)
        cfg.data["visitor"] = {"enabled": True, "token": TOKEN, "title": "Pick the lights!", "presets": []}
        cfg.save()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("STATION_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_station.js"), f"http://127.0.0.1:{srv.server_address[1]}/",
                              TOKEN, str(song), str(song48), str(long_song), *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=400, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out["errors"])
        self.assertEqual(out["overflow"], [], out["overflow"])
        self.assertEqual(out["small"], [], out["small"])
        self.assertEqual(out["steps"], ["card", "songs", "playlist", "settings", "on air", "sign", "visitor", "mic"], out["steps"])

        # --- the card before anything is set up: plain words, one way in
        card = out["card"]
        self.assertEqual(card["stat"], "Off air. Add songs to the playlist to start.")
        self.assertEqual(card["open"], "📻 Set up the radio station")
        self.assertTrue(card["nowHidden"])
        s0 = out["sheet0"]
        self.assertIn("No songs yet", s0["list"])
        self.assertTrue(s0["outVisible"])                  # three outputs: the picker shows
        self.assertEqual(s0["outs"][0], "The computer’s usual sound output")
        self.assertEqual(s0["look"], "concert-whole-band")
        self.assertTrue(s0["when"])                        # On air: Off hides the times

        # --- songs: studied by the real server, sound sent in parts
        songs = {s["id"]: s for s in ctl.songs.list()}
        self.assertEqual(sorted(s["name"] for s in songs.values()), ["Second Song", "Test Song"])
        first, second = out["added2"]["playlist"]
        self.assertEqual(songs[first]["name"], "Test Song")
        self.assertIn("Added “Test Song”", out["added1"]["note"])
        self.assertEqual(out["added1"]["playlist"], [first])
        parts = out["parts"]
        self.assertTrue(all(p["type"] == "audio/wav" and p["xrw"] == "lights" for p in parts), parts)
        p1 = [p for p in parts if p["id"] == first]
        self.assertEqual([p["part"] for p in p1], [0, 1])           # 4.2 MB: two parts of at most 4 MB
        self.assertEqual({p["parts"] for p in p1}, {2})
        self.assertEqual(p1[0]["bytes"], 4 << 20)
        w = out["wavs"][first]
        self.assertEqual((w["riff"], w["wave"], w["data"], w["fmt"], w["ch"], w["bits"], w["sr"]),
                         ("RIFF", "WAVE", "data", 1, 2, 16, 44100))
        self.assertEqual(w["byteRate"], 44100 * 4)
        self.assertEqual(w["bytes"], 44 + 24 * 44100 * 4)
        self.assertEqual((w["dataLen"], w["riffLen"]), (w["bytes"] - 44, w["bytes"] - 8))
        self.assertEqual(sum(p["bytes"] for p in p1), w["bytes"])
        self.assertGreater(w["peak"], 5000)                          # real sound, not silence
        # the 48 kHz song: its first part failed twice (one retry), so the song came without
        # its sound and said so; Add the audio sent it again, at its own 48 kHz
        p2 = [p for p in parts if p["id"] == second]
        self.assertEqual([p["part"] for p in p2[:2]], [0, 0])
        self.assertIn("didn’t reach the lights computer (disk full)", out["added2"]["note"])
        self.assertIn("Add the audio", out["added2"]["note"])
        self.assertTrue(out["added2"]["sound"])
        self.assertIn("has its sound now", out["sounded"]["note"])
        self.assertFalse(out["sounded"]["sound"])
        w2 = out["wavs"][second]
        self.assertEqual((w2["sr"], w2["ch"], w2["bytes"]), (48000, 2, 44 + 12 * 48000 * 4))

        # --- playlist: reorder, a "no" keeps the song, a "yes" takes it off (kept in the library)
        self.assertEqual(out["reordered"], [second, first])
        self.assertEqual(out["reorderNames"], ["Second Song", "Test Song"])
        self.assertEqual(out["keptOnNo"], 2)
        self.assertEqual(sum("off the playlist" in d for d in out["dialogs"]), 2)
        self.assertEqual(out["removed"]["playlist"], [second])
        self.assertEqual(out["removed"]["lib"], [first])
        self.assertEqual(out["addedBack"], [second, first])
        self.assertEqual(len(songs), 2)                              # nothing was forgotten

        # --- On air from sunset until 10 pm, every day
        sun = out["sunset"]
        self.assertEqual((sun["end"], sun["startHidden"], sun["label"], sun["days"]), ("22:00", True, "From sunset until", 7))
        modes = [p["schedule"] for p in out["stationPosts"] if "schedule" in p]
        self.assertEqual(modes[0], {"mode": "sunset", "start": "18:00", "end": "22:00", "days": [0, 1, 2, 3, 4, 5, 6]})
        self.assertEqual(modes[-1]["days"], [0, 1, 2, 3, 4, 5, 6])
        self.assertIn([1, 2, 3, 4, 5, 6], [m["days"] for m in modes])   # Monday off (0 = Monday)
        self.assertRegex(sun["line"], r"^Off air( until sunset( \w+)? \(\d{1,2}:\d\d [ap]m\)|: stopped\. Press ▶ to start again \(the station ends at 10:00 pm\)\.)$")
        _, want = sched.sun_times(date(2026, 12, 14), LAT, LON)      # the page's sunset is the schedule's
        from datetime import datetime
        got = datetime.fromisoformat(sun["sun"].replace("Z", "+00:00"))
        self.assertLess(abs((got - want).total_seconds()), 5)

        # --- frequency
        self.assertEqual(out["badFreq"]["posted"], 0)
        self.assertIn("87.5 to 108.0", out["badFreq"]["err"])
        self.assertEqual(out["evenFreq"]["field"], "88.0")
        self.assertEqual(out["evenFreq"]["posts"], 1)                      # Enter and the blur: one save
        self.assertEqual(out["evenFreq"]["toast"], "Saved as 88.0 FM")
        self.assertIn("can’t tune 88.0", out["evenFreq"]["warn"])
        self.assertIn("88.1 or 87.9", out["evenFreq"]["warn"])
        self.assertTrue(out["freqWarnAfter"])
        self.assertEqual(out["offRange"], ["-400", "400", "5"])            # the lights computer's own limits
        self.assertEqual(out["freq"], {"err": "", "card": "88.1 FM"})
        self.assertIn({"frequency": "88.1"}, out["stationPosts"])

        # --- on air
        self.assertEqual(out["cmds"][0], {"cmd": "play"})
        self.assertRegex(out["onAir"]["stat"], r"^On air: Second Song, 0:0[1-3] of 0:12$")
        self.assertEqual(out["onAir"]["btn"], "⏸ Pause")
        self.assertEqual(out["onAir"]["next"], "Next: Test Song")
        self.assertEqual(out["onAir"]["cur"], "🔊 Second Song")
        self.assertTrue(out["cardOn"]["air"])
        self.assertEqual((out["cardOn"]["freq"], out["cardOn"]["name"]), ("88.1 FM", "Second Song"))
        self.assertTrue(out["cardOn"]["stat"].startswith("On air: Second Song"))

        # --- the yard sign
        sign = out["sign"]
        self.assertEqual(sign["fm"], "Tune to 88.1 FM")
        self.assertTrue(sign["qr"])
        self.assertTrue(sign["printed"])
        self.assertIn("Sunset to 10:00 pm", sign["text"])
        self.assertIn("listen on your phone", sign["text"])

        # --- the visitor page: the FM frequency big; Listen on your phone stays in time
        self.assertEqual(out["visitor"]["freq"], "88.1 FM")
        self.assertEqual(out["visitor"]["now"], "Now playing: Long Song")
        self.assertEqual(out["visitor"]["btn"], "🎧 Listen on your phone instead")
        self.assertIn("audio?id=long-song", out["visAsked"])
        sync = out["sync"]
        self.assertGreater(sync["n"], 60, sync)                      # 20 s, 4 checks a second
        self.assertEqual(sync["paused"], 0, sync)
        self.assertLess(sync["max"], 150, sync)
        self.assertGreaterEqual(sync["stationFetches"], 4, sync)     # re-synced every 5 s
        self.assertIn("in time with the lights", out["visPlaying"])
        self.assertEqual(out["nudge"], {"late": 50, "text": "Phone sound moved 50 ms later."})
        self.assertEqual(out["visStopped"], {"on": False, "paused": True, "btn": "🎧 Listen on your phone instead"})

        # --- 🎤 Listen with
        mic = out["mic"]
        self.assertEqual(mic["options"], ["The usual microphone", "Microphone (USB)", "Line In (Realtek Audio)"])
        self.assertEqual(mic["value"], "default")
        self.assertIn("5–30 seconds behind", mic["note"])
        self.assertEqual(json.loads(out["micStored"]), {"id": "line-in", "label": "Line In (Realtek Audio)"})
        self.assertEqual(out["micUsed"], [{"exact": "line-in"}])
        self.assertEqual(out["micAfterReload"], "line-in")
        self.assertEqual(out["micFallback"]["asked"], ["gone", None])
        self.assertIn("Old USB mic", out["micFallback"]["note"])
        self.assertIn("usual microphone", out["micFallback"]["note"])


if __name__ == "__main__":
    unittest.main()
