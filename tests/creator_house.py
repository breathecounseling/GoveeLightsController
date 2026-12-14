"""A controller on the owner's house (layouts/house.json plus the Tip on top of the Peak),
driving fake boxes (tools/fake_govee.py), with an app server on a free port: for the
Create-screen browser tests (tests/test_creator_editor_ui.py). Run it directly to keep one
up by hand while working on the editor: python3 tests/creator_house.py [PORT]."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OWNER = ROOT / "layouts" / "house.json"
TIP = "AA:BB:CC:DD:EE:FF:00:03"            # tools/fake_govee.py names device 4 like this


def start(cleanup, port: int = 0, base: int | None = None, prepare=None):
    """Start the fakes, the controller and the server; `cleanup(fn, *args)` registers
    teardown (unittest's addCleanup, or a list for a script). `prepare(cfg)`, if given,
    changes the config before the controller starts. Returns (url, ctl, tmp)."""
    from goveelights import addrun
    from goveelights import controller as C
    from goveelights.app_server import Server, make_handler
    from goveelights.auth import Auth
    from goveelights.config import Config
    base = base or 40 + (os.getpid() * 7) % 180
    house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
    macs = ",".join([m for m, _ in house] + [TIP])
    fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts", "96,108,108,108",
                             "--quiet", "--base", str(base), "--macs", macs],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    cleanup(fake.stdout.close)
    cleanup(fake.wait, 5)
    cleanup(fake.terminate)
    line = fake.stdout.readline()
    if "fake devices" not in line:
        raise RuntimeError("fake boxes did not start: " + line)
    tmp = Path(tempfile.mkdtemp())
    cleanup(shutil.rmtree, tmp, True)
    cfg = Config(tmp / "govee_config.json")
    cfg.import_layout(OWNER, create_missing=True)
    for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
        d["ip"] = f"127.0.0.{base + k}"
        d["sku"] = "H805A"
    cfg.upsert_discovered({"device": TIP, "sku": "H705E", "ip": f"127.0.0.{base + 3}",
                           "source_ip": f"127.0.0.{base + 3}", "wifiVersionSoft": "1.02.03"})
    cfg.devices[TIP]["pixel_count"] = 108
    cfg.data["schedule"]["enabled"] = False
    cfg.data.setdefault("game", {})["teams"] = [{"league": "nfl", "team": "DEN"}]     # the owner's team
    if prepare is not None:
        prepare(cfg)
    cfg.save()
    from goveelights.layout import Layout
    addrun.add_run(cfg, Layout.from_config(cfg), TIP, 108, "peak top", name="Tip")
    ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
    cleanup(ctl.shutdown)
    srv = Server(("127.0.0.1", port), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    cleanup(srv.server_close)
    cleanup(srv.shutdown)
    return f"http://127.0.0.1:{srv.server_address[1]}/", ctl, tmp


if __name__ == "__main__":
    import time
    done = []
    url, ctl, tmp = start(lambda fn, *a: done.append((fn, a)), int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(url, flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for fn, a in reversed(done):
            try:
                fn(*a)
            except Exception:
                pass
