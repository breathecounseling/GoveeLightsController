"""Ties everything together for the creator app: engine, presets, playlists,
schedule, and the Phase 1 diagnostics (which share the UDP socket)."""
from __future__ import annotations

import hashlib
import json
import math
import logging
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import addrun, calendar_builtin, calibrate, colororder, outhealth, thumbs
from . import evolve as evo
from . import live, livedata, shows, streetmap, tonight
from . import shows_builtin
from . import schedule as sched
from . import audio as _audio
from . import station as _station
from .audio import OFFSET_MS
from .audio import env as audio_env
from .bulbcheck import BulbCheck, clear_rehung, section_indices
from .cloud import CloudError, CloudKey, CloudRunOutput, GoveeCloud
from .config import Config, write_json
from .diag_server import App as DiagApp
from .effects_ext import strobe as _strobe
from .engine import Engine
from .layout import Layout
from .output import GoveeRazerOutput, MultiOutput, WledDdpOutput
from .scene import Scene

log = logging.getLogger(__name__)
PRESETS_DIR = Path(os.environ.get("GOVEE_PRESETS", Path(__file__).resolve().parent.parent / "presets"))
# Your own presets, and your favourites/tags for the built-ins, live here (gitignored), so
# `git pull` never finds local changes in the tracked presets/ folder.
USER_PRESETS_DIR = Path(os.environ.get("GOVEE_PRESETS_USER", Path(__file__).resolve().parent.parent / "user_presets"))
META = "_meta.json"                                # favourites/tags for built-ins; "_" can't start an id
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# The only colours a visitor can send (the page shows these; anything else is refused).
VISITOR_COLOURS = [("Red", "#ff1a1a"), ("Orange", "#ff6a00"), ("Gold", "#ffb000"), ("Green", "#00d040"),
                   ("Ice blue", "#00d8ff"), ("Blue", "#1a4dff"), ("Purple", "#a030ff"), ("Pink", "#ff2fa8")]
# Visitor moments: (seconds between two from one visitor, seconds between any two at all).
VISITOR_LIMITS = {"sparkle": (15.0, 3.0), "snow": (20.0, 4.0), "colour": (8.0, 1.5)}
# And for all of them together: at most this many moments in any window of this many seconds.
VISITOR_BUDGET = (4, 10.0)


# Windows opens a device, not a file, for these names (con.json is the console).
RESERVED = {"con", "prn", "aux", "nul", *(f"{d}{i}" for d in ("com", "lpt") for i in range(1, 10))}


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64] or "preset"
    return s + "-preset" if s in RESERVED else s



def _layout_sig(layout) -> str:
    """A fingerprint of everything about the house layout a preview tile depends on."""
    from .layout import Pixel
    h = hashlib.sha1()
    for p in layout.pixels:
        h.update(repr(tuple(getattr(p, a, None) for a in Pixel.__slots__)).encode())
    h.update(json.dumps([getattr(layout, "zone_specs", None), getattr(layout, "aliases", None),
                         sorted(getattr(layout, "dark", ()) or ())], sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]



class PresetStore:
    """Built-in presets (the tracked presets/ folder) overlaid by your own (user_presets/).
    A user preset with a built-in's id replaces it; favourites and tags for built-ins are
    kept in user_presets/_meta.json. Nothing here ever writes into the built-in folder.
    Given one folder that isn't the default presets/, it is used for both (tests, GOVEE_PRESETS)."""

    def __init__(self, folder: Path = PRESETS_DIR, user: Path | None = None):
        self.dir = Path(folder)
        if user is None:
            user = USER_PRESETS_DIR if self.dir.resolve() == PRESETS_DIR.resolve() else self.dir
        self.user = Path(user)
        self.user.mkdir(parents=True, exist_ok=True)
        self.broken: list[str] = []                # files list() couldn't read
        self._warned: set = set()
        self._meta_lock = threading.RLock()        # favourites and look speeds share _meta.json
        self.on_save = None                        # called (pid, scene) after a save: the controller's hook

    @property
    def split(self) -> bool:
        return self.user.resolve() != self.dir.resolve()

    def _check(self, pid: str):
        if not _ID.match(pid or "") or pid in RESERVED:
            raise ValueError(f"bad preset id {pid!r}")

    def _path(self, pid: str) -> Path:
        """Where a preset is read from: your copy if you have one, else the built-in."""
        self._check(pid)
        up = self.user / f"{pid}.json"
        return up if up.exists() or not self.split else self.dir / f"{pid}.json"

    def builtin(self, pid: str) -> bool:
        return self.split and _ID.match(pid or "") is not None and (self.dir / f"{pid}.json").exists()

    def own_copy(self, pid: str) -> bool:
        """A built-in you have your own version of (in user_presets/, same id): deleting
        that copy puts the original back."""
        return self.builtin(pid) and (self.user / f"{pid}.json").exists()

    def _meta(self) -> dict:
        try:
            m = json.loads((self.user / META).read_text(encoding="utf-8-sig"))
            return m if isinstance(m, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _apply_meta(pid: str, d: dict, meta: dict) -> dict:
        m = meta.get(pid)
        if isinstance(m, dict):
            for k in ("favorite", "tags"):
                if k in m:
                    d[k] = m[k]
        return d

    def list(self) -> list[dict]:
        files = {f.stem: f for f in sorted(self.dir.glob("*.json")) if not f.name.startswith("_")}
        if self.split:
            files.update({f.stem: f for f in sorted(self.user.glob("*.json")) if not f.name.startswith("_")})
        meta, out, broken = self._meta(), [], []
        for pid, f in sorted(files.items()):
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))    # -sig: a hand edit in Notepad
                if not isinstance(d, dict):
                    raise ValueError("not a preset")
            except (OSError, ValueError) as e:
                broken.append(f.name)
                if str(f) not in self._warned:
                    self._warned.add(str(f))
                    log.warning("preset %s can't be read (%s); it is left out of the app", f, e)
                continue
            if self.split and f.parent == self.dir:
                d = self._apply_meta(pid, d, meta)
            # "retired": a picture taken out of the built-in rotations (shows_builtin.RETIRED_PICTURES);
            # the app lists it under 'Old pictures'. It comes from the file, so a copy keeps it.
            # builtin: shipped in presets/ (Save makes "your version"; it can't be deleted);
            # overridden: a built-in you saved your own version of ("Restore the original" undoes it)
            builtin = self.builtin(pid)
            out.append({"id": pid, "name": d.get("name", pid), "tags": d.get("tags", []),
                        "favorite": bool(d.get("favorite")), "retired": d.get("retired") is True,
                        # "mine": the owner's own file (a look he saved, or his version of a built-in)
                        "mine": self.split and f.parent == self.user,
                        "mtime": f.stat().st_mtime, "builtin": builtin,
                        "overridden": builtin and f.parent == self.user,
                        # the Colours sheet's name for the same thing (Save as my version)
                        "own_copy": builtin and f.parent == self.user})
        self.broken = broken
        return sorted(out, key=lambda x: x["name"].lower())

    def _set_meta(self, pid: str, **kw):
        with self._meta_lock:
            meta = self._meta()
            meta.setdefault(pid, {}).update(kw)
            write_json(self.user / META, meta, indent=2)

    # Each look's own speed (the Play tab's "Speed of this look"), kept in _meta.json next to
    # the favourites, for built-ins and your own presets alike: never in a preset file.
    SPEED_MAX = 3.0

    @classmethod
    def check_speed(cls, v, strict: bool = False) -> float:
        """A valid speed (0..3, finite) or ValueError. strict (the phone's input): a JSON
        number only, not text that happens to read as one."""
        if strict and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ValueError(f"speed must be a number from 0 to {cls.SPEED_MAX:g}")
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = float("nan")
        if isinstance(v, bool) or not math.isfinite(f) or not 0.0 <= f <= cls.SPEED_MAX:
            raise ValueError(f"speed must be a number from 0 to {cls.SPEED_MAX:g}")
        return f

    def speed(self, pid: str) -> float:
        """The look's remembered speed; 1.0 if it has none (or a hand edit broke it)."""
        m = self._meta().get(pid)
        if isinstance(m, dict) and "speed" in m:
            try:
                return self.check_speed(m["speed"])
            except ValueError:
                pass
        return 1.0

    def speeds(self) -> dict[str, float]:
        out = {}
        for pid, m in self._meta().items():
            if isinstance(m, dict) and "speed" in m:
                try:
                    out[pid] = self.check_speed(m["speed"])
                except ValueError:
                    pass
        return out

    def has_speed(self, pid: str) -> bool:
        return pid in self.speeds()

    def set_speed(self, pid: str, v) -> float:
        """Remember a look's speed (1.0 forgets it: that is the default)."""
        self._check(pid)
        v = round(self.check_speed(v), 3)
        if not self._path(pid).exists():
            raise ValueError(f"no preset {pid!r}")
        with self._meta_lock:
            meta = self._meta()
            m = meta.get(pid) if isinstance(meta.get(pid), dict) else {}
            if v == 1.0:
                if "speed" not in m:
                    return v
                m.pop("speed", None)
            else:
                if m.get("speed") == v:
                    return v
                m["speed"] = v
            if m:
                meta[pid] = m
            else:
                meta.pop(pid, None)
            write_json(self.user / META, meta, indent=2)
        return v

    def set_meta(self, pid: str, favorite=None, tags=None):
        d = self.get(pid)
        if favorite is not None:
            d["favorite"] = bool(favorite)
        if tags is not None:
            d["tags"] = [str(t).strip() for t in tags if str(t).strip()]
        up = self.user / f"{pid}.json"
        if self.split and not up.exists():            # a built-in: never rewrite the tracked file
            self._set_meta(pid, **{k: d[k] for k in ("favorite", "tags") if k in d})
        else:
            write_json(up, d, indent=2)

    def get(self, pid: str) -> dict:
        path = self._path(pid)
        d = json.loads(path.read_text(encoding="utf-8-sig"))
        if self.split and path.parent == self.dir and isinstance(d, dict):
            d = self._apply_meta(pid, d, self._meta())
        return d

    def save(self, scene: dict, pid: str | None = None) -> str:
        Scene.from_dict(scene)                    # validate
        if not pid:
            base = pid = slug(scene.get("name", "preset"))
            k = 2
            # a new preset never takes an id already in use, built-in or yours: saving "My look"
            # twice gives my-look and my-look-2. Replacing one of yours is an explicit save with its id.
            while self.builtin(pid) or (self.user / f"{pid}.json").exists():
                pid = f"{base[:60]}-{k}"
                k += 1
        self._check(pid)
        write_json(self.user / f"{pid}.json", scene, indent=2)   # a built-in: your copy replaces it
        hook = self.on_save
        if hook is not None:
            try:
                hook(pid, scene)
            except Exception:  # noqa: BLE001 - the save itself has happened
                log.exception("after-save hook failed for %s", pid)
        return pid

    def delete(self, pid: str):
        self._check(pid)
        up = self.user / f"{pid}.json"
        if self.builtin(pid) and not up.exists():
            raise ValueError("built-in presets can't be deleted")
        up.unlink(missing_ok=True)
        if not self.builtin(pid) and self.has_speed(pid):
            self.set_speed_forget(pid)                 # gone for good: a new one of that name starts at 1x

    def set_speed_forget(self, pid: str):
        with self._meta_lock:
            meta = self._meta()
            m = meta.get(pid)
            if isinstance(m, dict) and m.pop("speed", None) is not None:
                if m:
                    meta[pid] = m
                else:
                    meta.pop(pid, None)
                write_json(self.user / META, meta, indent=2)


MIGRATED = ".migrated"


def migrate_presets(store: PresetStore, root: Path | None = None) -> list[str]:
    """One-time move of your own presets and favourites out of the git-tracked presets/
    folder (older versions saved them there), so `git pull` can update the built-ins.
    Untracked files move to user_presets/; a changed built-in becomes your copy there (or
    just a favourite/tags entry if that is all that changed) and the built-in is restored.
    Needs git; does nothing outside a git checkout or with a custom presets folder."""
    import shutil
    import subprocess
    if not store.split or (store.user / MIGRATED).exists():
        return []
    root = Path(root or store.dir.parent)
    if not (root / ".git").exists() or store.dir.resolve().parent != root.resolve():
        return []
    rel = store.dir.name

    def git(*args) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              encoding="utf-8", check=True, timeout=30).stdout
    moved = []
    try:
        untracked = [x for x in git("ls-files", "--others", "--exclude-standard", "-z", "--", rel + "/").split("\0") if x]
        changed = [x for x in git("diff", "HEAD", "--name-only", "-z", "--", rel + "/").split("\0") if x]
    except (OSError, subprocess.SubprocessError) as e:
        log.info("preset migration skipped: %s", e)
        return []
    for name in untracked:
        f = root / name
        if f.suffix != ".json" or f.parent.resolve() != store.dir.resolve():
            continue
        dest = store.user / f.name
        if dest.exists():
            log.warning("preset migration: %s is already in %s; left in place", f.name, store.user)
            continue
        shutil.move(str(f), str(dest))
        moved.append(f.stem)
    for name in changed:
        f = root / name
        if f.suffix != ".json" or f.parent.resolve() != store.dir.resolve():
            continue
        try:
            cur = json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else None
            orig = json.loads(git("show", f"HEAD:{name}"))
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.warning("preset migration: %s skipped (%s)", f.name, e)
            continue
        if isinstance(cur, dict) and isinstance(orig, dict):
            meta = {k: cur[k] for k in ("favorite", "tags") if cur.get(k) != orig.get(k) and k in cur}
            strip = lambda d: {k: v for k, v in d.items() if k not in ("favorite", "tags")}
            if strip(cur) != strip(orig):
                if (store.user / f.name).exists():
                    log.warning("preset migration: %s is already in %s; left in place", f.name, store.user)
                    continue
                write_json(store.user / f.name, cur, indent=2)       # your edit, kept as your copy
            elif meta:
                store._set_meta(f.stem, **meta)
        try:
            git("checkout", "HEAD", "--", name)                     # the built-in back as shipped
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("preset migration: couldn't restore %s (%s)", name, e)
            continue
        moved.append(f.stem)
    (store.user / MIGRATED).write_text("presets moved out of presets/ into this folder\n", encoding="utf-8")
    if moved:
        log.info("moved %d of your presets/favourites to %s: %s", len(moved), store.user, ", ".join(moved))
    return moved



STROBE_HOLD_RATE = 2.5        # flashes/s for a latched pad strobe (a tap's 3 s burst stays at 12)


def _app_version() -> str:
    """The git commit and date the app was started from ('' outside a git checkout)."""
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        out = subprocess.run(["git", "-C", root, "log", "-1", "--format=%h %cd", "--date=format-local:%b %d %H:%M"],
                             capture_output=True, text=True, timeout=3)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001 - no git, or it hung: just show nothing
        return ""

class Controller:
    CLOUD_THREAD = True                             # the cloud output's own thread (tests pump it by hand)

    def __init__(self, cfg: Config, bind_ip: str = "", presets: PresetStore | None = None):
        self.cfg = cfg
        # Govee cloud fallback (opt-in): the API key in its own owner-only file, next to the
        # config and never in it; the output exists only once a run is played through it
        self.cloud_key = CloudKey(os.environ.get("GOVEE_CLOUD", Path(cfg.path).with_name("govee_cloud.json")))
        self.cloud_api = GoveeCloud(lambda: self.cloud_key.key)
        self.cloud_out: CloudRunOutput | None = None
        self.diag = DiagApp(cfg, bind_ip)          # owns the UDP socket and per-device streamers
        self.lan = self.diag.lan
        self.presets = presets or PresetStore()
        self.lock = threading.RLock()
        self._pretend_bpm: float | None = None     # the tempo before Pretend music (put back after)
        self._pretend_set: float | None = None     # the tempo Pretend music set
        self.engine: Engine | None = None
        # preview tiles: drawn on one low-priority thread between the house's frames, and
        # kept per house layout and colours (thumbs.py)
        self._tiles = thumbs.Cache(400)
        self._tile_worker = thumbs.Tiles(lambda: self.engine, process=self.TILE_PROCESS)
        self._layout_sig = ""
        self._costs = thumbs.Cache(200)            # how heavy each look is (scene_cost)
        self._last_cost: float | None = None
        self.scene_dict: dict | None = None        # what is playing (for the editor)
        self.playing: dict | None = None           # {"kind": preset|scene|playlist, "name", "id"}
        # The look on the lights, for its own speed: {"key": "preset:<id>" | "draft" | "other",
        # "id": preset id or None, "speed": its speed}. A preset's speed is remembered in the
        # preset store; a draft's or a takeover's lives only as long as it plays.
        self.look: dict | None = None
        self.playlist: dict | None = None          # {"name", "order", "idx", "next_at", "fade"}
        self.override_until: datetime | None = None
        self.diag_active = False
        self.interrupt: dict | None = None          # celebration/countdown in progress
        self.map_state: dict | None = None
        self.weather: dict = {}
        self.games: dict = {}                       # "league:team" -> latest game info
        self._pending: list = []                    # delayed celebrations [(at, kind, colors)]
        self._last_td: dict = {}                    # "league:team" -> when its last touchdown was seen
        self._events_done: set = set()
        self._last_reminder = time.time()   # no "days to go" reminder the moment it starts
        self._busy_at = float("-inf")               # when a show/celebration was last on (reminders keep clear)
        self._forced_weather: dict = {}             # test overlays {kind: until}
        self.health: dict[str, dict] = {}           # per-device self-healing state
        self.outhealth = outhealth.OutputHealth()   # what reaches each box (More -> Output health)
        self.evolve: dict | None = None             # 'let it evolve' state
        self.vqueue: list[dict] = []                # visitor requests waiting
        self._vlast: dict[str, float] = {}          # visitor cooldowns by client
        self._vframe: tuple = (0.0, "")             # cached live frame for the visitor page
        self._vmoments: list[float] = []            # recent visitor moment times (all kinds, capped)
        self._vhold_until = 0.0                     # no new visitor pick before this: an owner feature's turn
        self._showtimes_done: set = set()
        self.dusk_intro: dict | None = None         # {"until", "program", "on"}: the dusk sky at lights-on
        self._dusk_done: str | None = None          # the evening window ("on" time) an intro already ran for
        self._scoreboard_at: float | None = None    # when the next in-game scoreboard is due
        self._sched_key = "unset"
        self.sched_status: dict = {}
        self.phone_only = False                     # the owner chose "show on phone only": taps don't light the house
        self.match_state: dict | None = None        # "Match the runs": a test colour over everything
        self._live_on_gen = 0                       # bumped by every "lights on" (the match test knows if it still owns them)
        self._stop = threading.Event()
        self.started = time.time()
        self.version = _app_version()                 # More -> App shows it: which update is running
        self.bulbcheck = BulbCheck(self, lambda: time.time())   # More -> Bulb check (takes over the lights for a while)
        self.colourtest = colororder.ColourTest(self, lambda: time.time())   # "Colours look wrong?" (the same way)
        self.presets.on_save = self._look_saved
        # songs analysed in the browser (Play -> Music), next to the config, never in git
        self.songs = _audio.SongStore(os.environ.get("GOVEE_SONGS", Path(cfg.path).resolve().parent / "user_songs"))
        # the radio station: the PC plays a playlist of those songs (their sound uploaded as
        # WAVs next to the maps) and the lights follow the sound card's own position
        self.uploads = _station.AudioUploads(self.songs)
        self.station_prev: dict | None = None       # what the house showed before the station went on air
        self._station_sched_on: bool | None = None  # the normal schedule's lights on, seen while the station plays
        self.station = _station.Station(
            self.songs, lambda: self.engine.audio if self.engine is not None else None,
            player=_station.make_player(), save=self._station_save,
            clock=lambda: time.monotonic() if hasattr(time, "monotonic") else time.time(),
            local_now=lambda: datetime.now().astimezone(), wall=lambda: self.engine.wall(),
            location=lambda: sched.location(self.cfg.data.get("schedule")),
            hooks={"on_air": self._station_on_air, "hand_back": self._station_hand_back,
                   "song": self._station_song},
            settings=self.cfg.data.get("station"), look_exists=self._look_exists)
        self._music_map_apply()
        self._forget_global_speed()
        self.build_engine()
        self.diag.scan()
        threading.Thread(target=self._tick_loop, name="controller", daemon=True).start()
        threading.Thread(target=self._live_loop, name="live-data", daemon=True).start()
        threading.Thread(target=self._health_loop, name="self-heal", daemon=True).start()
        threading.Thread(target=self.station.run, name="station", daemon=True).start()

    # --------------------------------------------------------- engine
    @property
    def ecfg(self) -> dict:
        return self.cfg.data.setdefault("engine", {})

    def build_engine(self):
        """(Re)build the virtual strip from config. Keeps the scene and live state."""
        livedata.set_home(sched.location(self.cfg.data.get("schedule")))   # the dusk sky follows the house
        with self.lock:
            old = self.engine
            was_live = bool(old and old.live)
            layout = Layout.from_config(self.cfg)
            refresh = float(self.ecfg.get("refresh_s", 1.0))
            cloud = {r.mac: self.cfg.devices[r.mac] for r in layout.runs
                     if self.cfg.devices[r.mac].get("kind", "govee") == "govee"
                     and (self.cfg.devices[r.mac].get("cloud") or {}).get("enabled")}
            govee = {r.mac: self.cfg.devices[r.mac] for r in layout.runs
                     if self.cfg.devices[r.mac].get("kind", "govee") == "govee" and r.mac not in cloud}
            wled = {r.mac: self.cfg.devices[r.mac] for r in layout.runs
                    if self.cfg.devices[r.mac].get("kind") == "wled"}
            out = GoveeRazerOutput(self.lan, govee, refresh_s=refresh, streamers=self.diag.streamers)
            out.health = self.outhealth
            others = {}
            if wled:
                w = WledDdpOutput(wled, refresh_s=refresh)
                w.health = self.outhealth
                others.update({k: w for k in wled})
            if cloud and self.cloud_out is None:
                self.cloud_out = CloudRunOutput(self.cloud_api, self.cloud_key, thread=self.CLOUD_THREAD)
            if self.cloud_out is not None:
                self.cloud_out.set_devices(cloud)          # one output for the app's lifetime
                others.update({k: self.cloud_out for k in cloud})
            if others:
                out = MultiOutput(out, others)
            if old:
                old.stop(release=False)
            e = Engine(layout, out, fps=float(self.ecfg.get("fps", 20)), gamma=float(self.ecfg.get("gamma", 1.0)),
                       brightness=float(self.ecfg.get("brightness", 1.0)))
            # the speed belongs to the look playing, not the config (see _forget_global_speed)
            e.master.update({k: v for k, v in (self.cfg.data.get("master") or {}).items() if k != "speed"})
            e.master["speed"] = float(old.master.get("speed", 1.0)) if old else 1.0
            e.dither = bool(self.ecfg.get("dither", True))
            e.governor.enabled = bool(self.ecfg.get("auto_fps", True))   # step down on a slow computer
            e.health = self.outhealth                # when each frame went out, for Output health
            if old:
                e.audio = old.audio                # a listening phone keeps its beat across a rebuild
                e.dim, e.blackout = old.dim, old.blackout   # late-night dim and Blackout stay as they were
            e.audio.offset = float(self.ecfg.get("audio_offset_ms", OFFSET_MS)) / 1000.0
            for k, v in self.music_offsets().items():
                e.audio.offsets[k] = v / 1000.0
            e.audio.offsets["station"] = (OFFSET_MS + float(self.station.settings()["offset_ms"])) / 1000.0
            self._layout_sig = _layout_sig(layout)   # tiles drawn for another layout never match
            if old and old.scene:
                e.set_scene(old.scene)
            if old and old.takeover is not None:   # a bulb check keeps running across a rebuild
                e.takeover, e.takeover_live = old.takeover, old.takeover_live
            e.start(live=False)
            self.engine = e
            if e.takeover is not None and e.takeover_live and not was_live:
                e.output.start()                   # a lights-off check or test still drives the boxes (new ones too)
            if was_live:
                # the same lights back on, not a new lights-on: a colour test that switched
                # them on still owns them, and "phone only" stays as it is
                e.set_live(True)

    def _borrowed_lights(self) -> bool:
        """The lights are on only for a colour test or a forced celebration: they go off
        again afterwards, so they count as off."""
        if not self.engine.live:
            return False
        ms = self.match_state
        if ms is not None and ms["took"] and self._live_on_gen == ms["gen"]:
            return True
        return self.interrupt is not None and not self.interrupt.get("live", True)

    def set_live(self, on: bool, manual: bool = True):
        if on:
            self._live_on_gen += 1
        if manual or on:
            self.phone_only = manual and not on       # Stop (lights off) is not "phone only"
        if manual:
            with self.lock:
                self._dusk_to_program(fade=8.0 if on else 0.0)   # a Live tap ends the dusk intro
            self._manual()
        if on and self.diag_active:
            if not manual:
                return            # the schedule never interrupts diagnostics
            self.exit_diag()
        if on and not any(d.get("ip") or (d.get("cloud") or {}).get("enabled")
                          for d in self.cfg.devices.values() if d.get("pixel_count")):
            raise ValueError("no devices with a known IP; scan first")
        if manual and self.interrupt is not None:
            with self.lock:
                if self.interrupt is not None:
                    if on:
                        self.interrupt["live"] = True     # don't switch off again when it ends
                    else:
                        self.interrupt = None             # Live off ends a show/celebration
        if not on:
            self._tests_stop("lights off")         # it may have switched the boxes on itself
            with self.lock:
                self.vqueue.clear()                   # lights off: waiting picks would play unseen later
                if self.match_state:
                    self.match_state["took"] = False  # lights off ends a colour test too
                    self._end_match()
        # a tap on Live always re-takes every box, in case the Govee app grabbed one
        self.engine.set_live(on, release=True, force=on and manual)

    def settings(self, b: dict):
        e = self.engine
        with self.cfg.lock:
            if "fps" in b:
                e.fps = self.ecfg["fps"] = max(1.0, min(60.0, float(b["fps"])))
            if "auto_fps" in b:
                e.governor.enabled = self.ecfg["auto_fps"] = bool(b["auto_fps"])
            if "gamma" in b:
                e.gamma = self.ecfg["gamma"] = max(0.5, min(3.0, float(b["gamma"])))
            if "brightness" in b:
                e.brightness = self.ecfg["brightness"] = max(0.0, min(1.0, float(b["brightness"])))
            if "dither" in b:
                e.dither = self.ecfg["dither"] = bool(b["dither"])
            if "self_heal" in b:
                self.ecfg["self_heal"] = bool(b["self_heal"])
            if "reenable_min" in b:
                self.ecfg["reenable_min"] = max(0.0, min(120.0, float(b["reenable_min"])))
            if "audio_offset_ms" in b:                 # Play -> Listen: Sync offset (the microphone's)
                v = float(b["audio_offset_ms"])
                if not math.isfinite(v):
                    raise ValueError("audio_offset_ms must be a number")
                v = self.ecfg["audio_offset_ms"] = round(max(_audio.OFFSET_MIN_MS, min(_audio.OFFSET_MAX_MS, v)))
                e.audio.offset = v / 1000.0
            self.cfg.save()

    TRY_DIM_MAX_S = 30.0

    def try_dim(self, level, seconds=10.0) -> dict:
        """Shows -> Late-night dimming -> "Try it now": the house at `level` (0.05..1) for a
        few seconds, then exactly as it was. The engine lets it lapse by itself (Engine.dim_try),
        so nothing has to undo it even if the phone closes; level None ends it now."""
        e = self.engine
        if level is None:
            e.dim_try = None
            return {"dim_try": None}
        lv, sec = float(level), float(seconds)
        if not (math.isfinite(lv) and math.isfinite(sec)):
            raise ValueError("level and seconds must be numbers")
        lv = max(0.05, min(1.0, lv))
        sec = max(1.0, min(self.TRY_DIM_MAX_S, sec))
        e.dim_try = (lv, e.dim_clock() + sec)
        return {"dim_try": {"level": lv, "left": sec}}

    def dim_try_view(self):
        e = self.engine
        tr = e.dim_try
        left = tr[1] - e.dim_clock() if tr else 0
        return {"level": tr[0], "left": round(left, 1)} if tr and left > 0 else None

    def set_master(self, b: dict):
        m = self.engine.master
        if "speed" in b:                          # older phones: the speed is now the look's own
            v = float(b["speed"])
            if not math.isfinite(v):
                raise ValueError("speed must be a number")
            v = max(0.0, min(PresetStore.SPEED_MAX, v))
            if self.look is not None:
                self.set_look_speed({"speed": v})
            else:
                m["speed"] = v
        with self.cfg.lock:
            if "hue" in b:
                m["hue"] = float(b["hue"]) % 1.0
            if "palette" in b:
                m["palette"] = str(b["palette"] or "")
            if "bpm" in b:
                m["bpm"] = max(20.0, min(300.0, float(b["bpm"])))
            # save only what was set here: the live master can hold the music's tempo
            # (Play -> Listen), which must not overwrite the owner's tap tempo in the config
            saved = self.cfg.data.setdefault("master", {})
            for k in ("hue", "palette", "bpm"):
                if k in b:
                    saved[k] = m[k]
            self.cfg.save()
        if "blackout" in b:
            self.engine.blackout = bool(b["blackout"])

    def note_remote(self, host: str):
        """Remember the https address the app was last opened at (the Cloudflare tunnel), so
        a phone on the plain-http home address can be pointed there (the microphone only
        works on a secure page)."""
        import re
        host = (host or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9.-]{1,253}(:\d{1,5})?", host):
            return
        url = "https://" + host
        with self.cfg.lock:                      # the whole read-modify-write (an HTTP thread)
            srv = self.cfg.data.setdefault("server", {})
            if srv.get("remote_url") != url:
                srv["remote_url"] = url
                self.cfg.save()

    def beat(self, b: dict, addr: str = "") -> dict:
        """An update from a phone listening to the music (Play -> Listen): loudness, bass,
        onsets and tempo. Its tempo becomes the master tempo (the one tap tempo sets; not
        saved to the config, the music changes song to song: set_master saves only the
        keys it is given) and effects see the music as ctx.audio for a couple of seconds
        (see goveelights/audio.py). Each phone is kept apart (its address and the "client"
        id it sends); effects follow the one that started first, and only that phone moves
        the master tempo. {"stop": true}: that phone stopped listening, let go of it."""
        e = self.engine
        cid = b.get("client", "")
        if not isinstance(cid, str) or len(cid) > 40 or not all(c.isalnum() or c in "-_" for c in cid):
            raise ValueError("client must be a short id")
        key = f"{addr}/{cid}"
        if b.get("stop") is True:
            e.audio.clear(key)
            return {"bpm": e.master.get("bpm")}
        r = e.audio.update(b, now=e.wall(), client=key)
        bpm = r["bpm"]
        song = e.audio.song_state(e.wall())
        st = e.audio.station_state(e.wall())
        if (bpm is not None and r["active"] and not r["dropped"] and not (song and song["driving"])   # a song leads
                and not (st and st["playing"])):                                                     # the station too
            bpm = max(20.0, min(300.0, bpm))
            if abs(bpm - float(e.master.get("bpm", 120.0))) >= 1.0:   # tiny wobbles don't retime anything
                e.master["bpm"] = float(round(bpm))
        return {"bpm": e.master.get("bpm")}

    def music_pretend(self, on: bool, bpm: float = 120.0) -> dict:
        """Create -> "Pretend music": a made-up song at `bpm` (120) for the lights to follow
        until it is turned off, a phone starts listening, or ten minutes pass. The master
        tempo follows it, so tempo-synced settings keep time with it too."""
        e = self.engine
        was_on = self._pretend_bpm is not None
        e.audio.pretend(bool(on), bpm, e.wall())
        if on:
            if not was_on:
                self._pretend_bpm = float(e.master.get("bpm", 120.0))   # the tempo it puts back
            e.master["bpm"] = self._pretend_set = float(round(max(30.0, min(300.0, float(bpm)))))
        else:
            self._pretend_over()
        return self.music_meter()

    def _pretend_over(self):
        """Pretend music has ended (turned off, ten minutes up, or a phone listening): the
        tempo it set goes back to the one before it, unless something else (a phone, tap
        tempo) has set a tempo meanwhile."""
        was, self._pretend_bpm = self._pretend_bpm, None
        if was is not None and self.engine.master.get("bpm") == self._pretend_set:
            self.engine.master["bpm"] = was

    def music_meter(self) -> dict:
        """Create's music meter: loudness, bass and the beat (0..1) of the music the lights
        hear right now, where it comes from, and whether "Pretend music" is on."""
        e = self.engine
        now = e.wall()
        a = e.audio.snapshot(now) or {}
        return {"level": round(float(a.get("level", 0.0)), 3), "bass": round(float(a.get("bass", 0.0)), 3),
                "beat": round(audio_env(float(a.get("beat_age", 99.0)), 0.18) * float(a.get("presence", 0.0)), 3),
                "presence": round(float(a.get("presence", 0.0)), 2), "source": a.get("source"),
                "bpm": e.master.get("bpm"), "pretend": e.audio.pretending(now)}

    # --------------------------------------------------------- music: songs, timing, the music map
    def music_offsets(self) -> dict:
        """"Lights early / late" per kind of source, ms (the microphone's is the older
        engine setting audio_offset_ms)."""
        saved = (self.cfg.data.get("music") or {}).get("offset_ms") or {}
        out = {"mic": round(float(self.ecfg.get("audio_offset_ms", OFFSET_MS)))}
        for k in ("pc", "song"):
            v = saved.get(k, OFFSET_MS)
            out[k] = round(float(v)) if isinstance(v, (int, float)) and math.isfinite(v) else round(OFFSET_MS)
        return out

    def music_settings(self, b: dict | None = None) -> dict:
        """GET (b None) or change the music settings: {"offset_ms": {mic, pc, song}} and
        {"map": the music map (see effects_ext.music_pro.check_map) | null for the default}.
        "try": true with a map shows it on the house without saving it (the Music map
        sheet while you choose); {"try": false} alone puts the saved one back."""
        from .effects_ext import music_pro
        if b is not None:
            if not isinstance(b, dict):
                raise ValueError("music settings must be an object")
            offs = b.get("offset_ms")
            if offs is not None:
                if not isinstance(offs, dict) or not offs or any(k not in _audio.KINDS for k in offs):
                    raise ValueError("offset_ms must be {mic, pc, song} in ms")
                clean = {}
                for k, v in offs.items():
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                        raise ValueError(f"the {k} offset must be a number of ms")
                    clean[k] = round(max(_audio.OFFSET_MIN_MS, min(_audio.OFFSET_MAX_MS, float(v))))
            if "map" in b:
                mp = None if b["map"] is None else music_pro.check_map(b["map"])
            if b.get("try") is True:
                if "map" not in b:
                    raise ValueError("nothing to try")
                music_pro.set_house_map(mp)
                return self.music_view()
            e = self.engine
            with self.cfg.lock:
                m = self.cfg.data.setdefault("music", {})
                if offs is not None:
                    for k, v in clean.items():
                        if k == "mic":
                            self.ecfg["audio_offset_ms"] = v
                        else:
                            m.setdefault("offset_ms", {})[k] = v
                        e.audio.offsets[k] = v / 1000.0
                if "map" in b:
                    if mp is None:
                        m.pop("map", None)
                    else:
                        m["map"] = mp
                self.cfg.save()
            self._music_map_apply()
        return self.music_view()

    def _music_map_apply(self):
        from .effects_ext import music_pro
        saved = (self.cfg.data.get("music") or {}).get("map")
        try:
            music_pro.set_house_map(music_pro.check_map(saved) if saved else None)
        except ValueError:
            log.warning("the saved music map is damaged; using the default")
            music_pro.set_house_map(None)

    def music_view(self) -> dict:
        from .effects_ext import music_pro
        saved = (self.cfg.data.get("music") or {}).get("map")
        names = [r.name for r in self.engine.layout.runs if r.pixels]
        return {"offset_ms": self.music_offsets(), "map": music_pro.current_map(), "saved": bool(saved),
                "default_map": music_pro.default_map(), "listen": music_pro.LISTEN, "moves": music_pro.MOVES,
                "parts": music_pro.parts_present(self.engine.layout), "runs": names,
                "playing_map": self._playing_music_map(), "song": self.engine.audio.song_state(self.engine.wall()),
                "station": self.engine.audio.station_state(self.engine.wall())}

    def _playing_music_map(self) -> bool:
        """Is a music map layer (following the house's map) on the lights now?"""
        for L in (self.scene_dict or {}).get("layers", []):
            if L.get("effect") == "music_map" and L.get("enabled", True) is not False \
                    and (L.get("params") or {}).get("follow", "my music map") == "my music map":
                return True
        return False

    def _look_hears_music(self) -> bool:
        """Does anything in the look playing follow the music: a Music effect, the Beat &
        loudness extra, or a setting that moves with the music? (The Music card offers a
        look that does when a song or Listen starts and nothing would.)"""
        from . import effects, modulation

        def moves(mods) -> bool:
            return any(isinstance(m, dict) and m.get("source", "lfo") in modulation.MUSIC for m in (mods or {}).values())
        for L in (self.scene_dict or {}).get("layers", []):
            if L.get("enabled", True) is False:
                continue
            ef = effects.EFFECTS.get(L.get("effect", ""))
            if ef is not None and ef.group == "Music" or moves(L.get("mod")):
                return True
            if any(x.get("enabled", True) is not False and (x.get("type") == "beat" or moves(x.get("mod")))
                   for x in L.get("fx") or [] if isinstance(x, dict)):
                return True
        return False

    def music_live(self) -> dict:
        """What each part of the house is hearing now (the Music map's meters), and the
        eight bands: from the music when there is some, else nothing (all 0)."""
        from .effects_ext import music_pro
        e = self.engine
        a = e.audio.snapshot(e.wall())
        return {"source": a.get("source") if a else None, "presence": round(a["presence"], 2) if a else 0.0,
                "parts": music_pro.meters(a), "bands": [round(v, 3) for v in a["bands"]] if a else [0.0] * 8,
                "song": e.audio.song_state(e.wall()), "station": e.audio.station_state(e.wall()),
                "basic": e.audio.basic(e.wall())}

    def song_save(self, b: dict) -> dict:
        return self.songs.save(b)

    def song_delete(self, sid) -> dict:
        if not isinstance(sid, str):
            raise ValueError("unknown song")
        st = self.engine.audio.song_state(self.engine.wall())
        if st and st["id"] == sid:
            self.engine.audio.song_stop()
        self.station.forget_song(sid)            # out of the playlist (and stopped if it plays)
        self.uploads.forget(sid)                 # its sound, if half-sent
        if not self.songs.delete(sid):
            raise ValueError("that song isn't saved here any more")
        return {"deleted": sid}

    def song_play(self, b: dict) -> dict:
        """The browser playing a song (Play -> Music): {id, pos, playing, rate, rtt?} every
        quarter second and on play / pause / seek; {"stop": true} lets go at once. While
        it plays the lights follow its song map and the master tempo is the song's."""
        e = self.engine
        if b.get("stop") is True:
            e.audio.song_stop()
            return {"song": None}
        sid = b.get("id")
        song = self.songs.get(sid if isinstance(sid, str) else "")
        rtt = b.get("rtt", 0)
        if isinstance(rtt, bool) or not isinstance(rtt, (int, float)) or not math.isfinite(rtt):
            raise ValueError("rtt must be a number")
        lag = min(0.5, max(0.0, float(rtt)) / 2000.0)
        e.audio.song_play(song, b.get("pos"), b.get("playing"), b.get("rate", 1.0), now=e.wall(), lag=lag)
        st = e.audio.station_state(e.wall())
        if b.get("playing") and song.bpm and not (st and st["playing"]):     # the station's song leads
            bpm = max(20.0, min(300.0, float(song.bpm)))
            if abs(bpm - float(e.master.get("bpm", 120.0))) >= 1.0:
                e.master["bpm"] = float(round(bpm))
        return {"song": e.audio.song_state(e.wall()), "bpm": e.master.get("bpm")}

    def music_calibrate(self, b: dict, addr: str = "") -> dict:
        """"Tap along": {source, taps, rtt?} -> sets that source's offset (see
        AudioState.calibrate) unless "save": false."""
        kind = b.get("source")
        rtt = b.get("rtt", 0)
        if isinstance(rtt, bool) or not isinstance(rtt, (int, float)) or not math.isfinite(rtt):
            raise ValueError("rtt must be a number")
        e = self.engine
        r = e.audio.calibrate(kind, b.get("taps"), now=e.wall(), lag=min(0.5, max(0.0, float(rtt)) / 2000.0))
        if b.get("save", True) is not False:
            if kind == "station":
                self.station.update({"offset_ms": r["offset_ms"]})
            else:
                self.music_settings({"offset_ms": {kind: r["offset_ms"]}})
        return r

    # --------------------------------------------------------- the radio station
    def _station_save(self, d: dict):
        with self.cfg.lock:
            self.cfg.data["station"] = d
            self.cfg.save()

    def _look_exists(self, pid: str) -> bool:
        try:
            self.presets.get(pid)
            return True
        except (KeyError, ValueError, OSError):
            return False

    def _station_on_air(self, look: str):
        """The station went on air: the house shows its look (the lights follow the songs)."""
        if self.diag_active or self.map_state:
            return                                    # mapping / diagnostics keep the lights
        with self.lock:
            if self.station_prev is None:
                self.station_prev = {"scene": self.scene_dict, "playing": self.playing, "live": self.engine.live}
            self.dusk_intro = None
        for pid in (look, _station.DEFAULT_LOOK):
            try:
                self.play_preset(pid, fade=2.0, manual=False)
                break
            except (KeyError, ValueError, OSError) as e:
                log.warning("station: the look %s can't play: %s", pid, e)
        try:
            self.set_live(True, manual=False)
        except ValueError as e:
            log.warning("station: lights on: %s", e)

    def _station_hand_back(self):
        """The station went off air: back to what the normal schedule says now (or, with
        no schedule, to what the house showed before)."""
        with self.lock:
            prev, self.station_prev = self.station_prev, None
        if self.diag_active or self.map_state:
            return
        if self.cfg.data.get("schedule", {}).get("enabled"):
            self.resume_schedule()
            self._schedule_tick()
            return
        if prev is None:
            return
        try:
            p = prev.get("playing") or {}
            if p.get("kind") == "preset" and p.get("id"):
                self.play_preset(p["id"], fade=2.0, manual=False)
            elif prev.get("scene"):
                self.play_scene(prev["scene"], p or None, fade=2.0, manual=False)
            if not prev.get("live"):
                self.stop(manual=False)
        except (KeyError, ValueError, OSError) as e:
            log.warning("station: putting the lights back: %s", e)

    def _station_song(self, song):
        """A station song started: the master tempo is the song's."""
        if song is not None and song.bpm:
            e = self.engine
            bpm = max(20.0, min(300.0, float(song.bpm)))
            if abs(bpm - float(e.master.get("bpm", 120.0))) >= 1.0:
                e.master["bpm"] = float(round(bpm))

    def station_view(self) -> dict:
        return self.station.view()

    def station_update(self, b) -> dict:
        return self.station.update(b)

    def station_cmd(self, b) -> dict:
        return self.station.command(b)

    def visitor_station(self) -> dict | None:
        """The radio station for the visitor page: the frequency, and the song on air
        (only once a station is set up)."""
        st = self.station.brief()
        if not st["set_up"]:
            return None
        now = st["now"]
        return {"frequency": st["frequency"], "on_air": st["on_air"],
                "now": ({k: now[k] for k in ("id", "name", "pos", "duration", "playing")} if now else None),
                "next": ({"id": st["next"]["id"], "name": st["next"]["name"]} if st["on_air"] and st["next"] else None)}

    def visitor_audio_ok(self, sid: str) -> bool:
        """A visitor may hear only the song on air now or the next one."""
        st = self.station.brief()
        return bool(st["on_air"]) and sid in {(st["now"] or {}).get("id"), (st["next"] or {}).get("id")} - {None}

    @property
    def user_palettes(self) -> dict:
        return self.cfg.data.setdefault("palettes", {})

    def thumbnail(self, scene_dict: dict, key=None, frames: int = 24, fps: float = 8.0, warm: bool = True) -> dict:
        """A short loop rendered by the real engine, for animated preset cards and picker tiles.

        It is drawn in the tile helper process (thumbs.py; without one, on a thread between the
        house's frames), so a picker full of tiles never makes the lights stutter. With a key, the
        result is kept (per house layout, user palettes and the master palette and hue) and
        the same tile asked for again, or by two phones at once, is drawn once. warm=False
        skips the few seconds of run-up that effects with memory (snow piling up, a tree
        lighting) get, for tiles that only need to show a look's colours (the Mix tab)."""
        m = self.engine.master
        look = {"palette": m.get("palette", ""), "hue": m.get("hue", 0.0)}     # previews match what plays
        if key is not None:
            key = (self._layout_sig, self._palettes_sig(), key, look["palette"], round(look["hue"], 3),
                   int(frames), float(fps), bool(warm))
            hit = self._tiles.get(key)
            if hit is not None:
                return hit
        pals = self.user_palettes
        Scene.from_dict(scene_dict, pals)          # a bad scene is refused here, with its own error
        spec = {"scene": scene_dict, "look": look, "frames": int(frames), "fps": float(fps), "warm": bool(warm)}
        res = self._tile_worker.run("tile", spec, self.engine.layout, self._layout_sig, pals, key=key)
        if key is not None:
            self._tiles.put(key, res)
        return res

    def _palettes_sig(self) -> str:
        pals = self.user_palettes
        if not pals:
            return ""
        return hashlib.sha1(json.dumps(pals, sort_keys=True, default=str).encode()).hexdigest()[:12]

    COST_FRAMES = 10
    TILE_PROCESS = True        # draw preview tiles in a helper process (thumbs.py); False: in this one

    def timeline(self) -> dict:
        """Where the playing scene's timeline is (Create's When strip): timeline_s, seconds
        since it started (within its length), and length_s (None: it doesn't loop)."""
        sc = self.engine.scene
        t = sc.timeline_t() if isinstance(sc, Scene) else None
        return {"timeline_s": None if t is None else round(t, 3),
                "length_s": sc.length_s if isinstance(sc, Scene) else None}

    def scene_cost(self, scene_dict: dict | None = None, measure: bool = True) -> dict:
        """How heavy a look is to draw: cost_ms is the CPU time one frame of it takes (the
        average of COST_FRAMES frames, timed in the tile helper so it never delays the house),
        budget_ms the time a frame has at the frame rate setting. Defaults to what is playing.
        A look not timed yet is timed in the background; until then cost_ms is the last look
        timed (None before any), so a meter in the editor doesn't flicker while you drag, and
        cost_fresh is False (True only when cost_ms is this exact look's own timing).
        measure=False only reads what is known (the 2-second status poll: it never starts
        a timing; the editor's /api/scene calls do)."""
        e = self.engine
        budget = round(1000.0 / max(1.0, float(e.fps)), 1) if e is not None else 50.0
        d = self.scene_dict if scene_dict is None else scene_dict
        if not d or e is None:
            return {"cost_ms": self._last_cost, "budget_ms": budget, "cost_fresh": False}
        try:
            k = (self._layout_sig, self._palettes_sig(),
                 hashlib.sha1(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest())
        except (TypeError, ValueError):
            return {"cost_ms": self._last_cost, "budget_ms": budget, "cost_fresh": False}
        got = self._costs.get(k)
        if got is not None:
            self._last_cost = got                 # the number shown while the next edit is timed
            return {"cost_ms": got, "budget_ms": budget, "cost_fresh": True}
        if measure:
            spec = {"scene": d, "n": self.COST_FRAMES,
                    "look": {"palette": e.master.get("palette", ""), "hue": e.master.get("hue", 0.0)}}

            def timed(ms):
                self._costs.put(k, ms)
                self._last_cost = ms
            self._tile_worker.submit("cost", spec, e.layout, self._layout_sig, self.user_palettes,
                                     key=("cost",) + k, then=timed, slot="cost")
        return {"cost_ms": self._last_cost, "budget_ms": budget, "cost_fresh": False}

    # -------------------------------------------------------- playback
    def _manual(self):
        """A manual action pauses the schedule until its next on/off change."""
        self.dusk_intro = None                    # the user took over: no switch to the program later
        if self.cfg.data.get("schedule", {}).get("enabled"):
            ev = sched.evaluate(datetime.now().astimezone(), self.cfg.data["schedule"])
            self.override_until = datetime.fromisoformat(ev["next_change"])

    # ----------------------------------------------- each look's own speed
    # Speed belongs to the look on the lights, not to the app: every saved look (preset)
    # remembers its own (PresetStore.speed, 1x unless set), and whatever starts it (a tap,
    # a playlist step, a show cue, the schedule, Tonight, a visitor's pick) plays it at that
    # speed. An evolve variation plays at its base preset's. An unsaved Create draft starts
    # at 1x and keeps what you set while you edit it; saving it carries that to the new
    # preset (_look_saved). A made-up takeover (countdown, scoreboard, celebration, the dusk
    # sky) plays at 1x. When a takeover ends, the look it put back plays at its own speed.
    @staticmethod
    def _preset_look(pid: str) -> dict:
        return {"key": f"preset:{pid}", "id": pid}

    @staticmethod
    def _other_look() -> dict:
        return {"key": "other", "id": None, "speed": 1.0}

    def _cue_look(self, cue: dict) -> dict:
        pid = None if cue.get("countdown_to") else cue.get("preset")
        return self._preset_look(str(pid)) if pid else self._other_look()

    def _is_preset(self, pid) -> bool:
        try:
            return bool(pid) and self.presets._path(str(pid)).exists()
        except ValueError:
            return False

    def _look_of(self, label: dict | None, continuous: bool = False) -> dict:
        """The look a play label stands for."""
        label = label or {}
        kind, pid = label.get("kind"), label.get("id")
        if kind in ("preset", "evolve") and pid:
            return self._preset_look(str(pid))
        if kind == "playlist" and label.get("item"):
            return self._preset_look(str(label["item"]))
        if kind == "scene":
            if pid and self._is_preset(pid):           # Create editing a saved look: that look's speed
                return self._preset_look(str(pid))
            cur = self.look
            if continuous and cur is not None and cur.get("key") == "draft":
                return cur                             # the same draft, edited: it keeps its speed
            return {"key": "draft", "id": None, "speed": 1.0}
        return self._other_look()

    def _back_look(self, look: dict | None, playing: dict | None = None) -> dict:
        """The look a takeover puts back (a preset's speed is read again when it starts)."""
        return look if look is not None else self._look_of(playing)

    def _enter_look(self, look: dict) -> float:
        """Make `look` the one on the lights and return its speed."""
        if look.get("id"):
            look = {**look, "speed": self.presets.speed(look["id"])}
        self.look = look
        return float(look.get("speed", 1.0))

    def look_view(self) -> dict | None:
        """For /api/status: the look on the lights and its speed."""
        lk = self.look
        if not lk:
            return None
        return {"key": lk.get("key"), "kind": str(lk.get("key") or "").split(":")[0], "id": lk.get("id"),
                "speed": round(float(self.engine.master.get("speed", 1.0)), 3), "remembered": bool(lk.get("id")) and self._is_preset(lk["id"])}

    def set_look_speed(self, b: dict) -> dict | None:
        """{"speed": 0..3} or {"reset": true} for the look on the lights (a preset's is
        remembered). "id": a given preset's instead, playing or not. "look": the look key
        the phone was showing; if another look has started since, only a preset named by
        it is changed, never the new look."""
        v = 1.0 if b.get("reset") else PresetStore.check_speed(b.get("speed"), strict=True)
        pid, want = b.get("id"), b.get("look")
        with self.lock:
            cur = self.look
            if pid:
                v = self.presets.set_speed(str(pid), v)
                if cur is not None and cur.get("id") == str(pid):
                    cur["speed"] = self.engine.master["speed"] = v
                return self.look_view()
            if want is not None and (cur is None or want != cur.get("key")):
                if str(want).startswith("preset:"):
                    self.presets.set_speed(str(want)[len("preset:"):], v)
                return self.look_view()
            if cur is None:
                raise ValueError("nothing is playing")
            if cur.get("id") and self._is_preset(cur["id"]):    # (deleted while playing: this time only)
                v = self.presets.set_speed(cur["id"], v)
            cur["speed"] = self.engine.master["speed"] = v
        return self.look_view()

    def _look_saved(self, pid: str, scene: dict):
        """PresetStore's after-save hook: saving the look on the lights under a new id (a
        Create draft, or Save as new) carries its speed to the saved preset."""
        with self.lock:
            cur = self.look
            if cur is None or cur.get("key") == f"preset:{pid}" or self.presets.has_speed(pid):
                return
            v = float(cur.get("speed", 1.0))
            try:
                same = Scene.from_dict(scene, self.user_palettes).to_dict().get("layers") == (self.scene_dict or {}).get("layers")
            except (ValueError, TypeError, KeyError):
                return
            if not same:
                return                                 # saved something other than what is playing
            if v != 1.0:
                self.presets.set_speed(pid, v)
            if cur.get("key") == "draft":
                self.look = {"key": f"preset:{pid}", "id": pid, "speed": v}

    def _forget_global_speed(self):
        """Upgrade: the old app had one Speed for everything, saved in the config. It is
        not carried over to every look: it goes back to 1x (each look has its own now)."""
        m = self.cfg.data.get("master")
        if not isinstance(m, dict) or "speed" not in m:
            return
        raw = m["speed"]
        try:
            old = float(raw)
        except (TypeError, ValueError):
            old = None
        if old == 1.0:
            return
        with self.cfg.lock:
            m["speed"] = 1.0
            try:
                self.cfg.save()
            except OSError as e:
                log.warning("could not save the speed reset (%s)", e)
        log.info("speed is per look now: the old app-wide speed (%r) is back to 1x", raw)

    def play_scene(self, d: dict, label: dict | None = None, fade: float = 0.0, manual: bool = True,
                   keep_playlist: bool = False, continuous: bool = False, from_start: bool = False):
        """from_start: a live edit (continuous) whose timeline starts again from 0 (Create ->
        When -> Play from the start); other edits keep the timeline where it is."""
        scene = Scene.from_dict(d, self.user_palettes)
        scene.from_start = bool(from_start)
        if manual:
            self._tests_stop("you picked something")
        with self.lock:
            if manual:
                self._manual()
                self.interrupt = None
            self.evolve = None                        # play_evolve sets it again right after
            if not keep_playlist:
                self.playlist = None
            self.scene_dict = scene.to_dict()
            self.playing = label or {"kind": "scene", "name": scene.name}
            look = self._look_of(self.playing, continuous)
            self.engine.set_scene(scene, fade, continuous=continuous, speed=self._enter_look(look))

    def play_preset(self, pid: str, fade: float = 1.0, manual: bool = True, keep_playlist: bool = False):
        d = self.presets.get(pid)
        self.play_scene(d, {"kind": "preset", "id": pid, "name": d.get("name", pid)}, fade, manual, keep_playlist)

    def try_colours(self, d: dict, pid: str) -> bool:
        """Play -> Colours: while the house shows preset `pid`, swap in the edited copy without
        restarting it (snow piles and the like stay). Nothing else changes: it still reads as
        that preset, the schedule is not paused, and sending the original back undoes it.
        Inside a playlist the change holds until the playlist moves on; for an evolving look the
        next variations grow from the edited one (its base). False (and nothing done) when the
        house is showing something else."""
        scene = Scene.from_dict(d, self.user_palettes)          # a bad scene fails before any check
        with self.lock:
            p = self.playing or {}
            kind = p.get("kind")
            on = (p.get("id") == pid if kind in ("preset", "evolve")
                  else p.get("item") == pid if kind == "playlist" else False)
            if (not pid or not on or self.interrupt or self.map_state or self.diag_active
                    or (kind == "evolve") != bool(self.evolve) or (kind == "playlist") != bool(self.playlist)):
                return False
            if self.evolve:
                self.evolve["base"] = json.loads(json.dumps(d))
            self.scene_dict = scene.to_dict()
            self.engine.set_scene(scene, 0, continuous=True)
        return True

    def play_evolve(self, pid: str, minutes: float = 3.0, amount: float = 0.2, manual: bool = True,
                    fade: float | None = None):
        """Play a preset, then keep crossfading into fresh variations of it."""
        base = self.presets.get(pid)
        self.play_preset(pid, fade=1.5 if fade is None else fade, manual=manual)
        with self.lock:
            self.evolve = {"id": pid, "base": base, "step": 0, "minutes": max(0.25, float(minutes)),
                           "amount": max(0.02, min(0.6, float(amount))),
                           "next_at": time.time() + max(0.25, float(minutes)) * 60}
            self.playing = {"kind": "evolve", "id": pid, "name": base.get("name", pid)}

    def _evolve_tick(self, now: float):
        ev = self.evolve
        if not ev or self.interrupt or self.map_state or now < ev["next_at"]:
            return
        ev["step"] += 1
        ev["next_at"] = now + ev["minutes"] * 60
        d = evo.variation(ev["base"], ev["step"], ev["amount"], ev["id"])
        try:
            scene = Scene.from_dict(d, self.user_palettes)
        except ValueError as e:
            log.warning("evolve step failed: %s", e)
            return
        self.scene_dict = scene.to_dict()
        look = self._preset_look(ev["id"])        # a variation plays at its base preset's speed
        self.engine.set_scene(scene, 8.0, continuous=True, speed=self._enter_look(look))   # keep snow piles, tree, etc.
        self.playing = {"kind": "evolve", "id": ev["id"], "name": ev["base"].get("name", ev["id"])}

    def play_playlist(self, name: str, manual: bool = True, fade: float | None = None):
        pl = self.cfg.data.get("playlists", {}).get(name)
        if not pl or not pl.get("items"):
            raise ValueError(f"playlist {name!r} is empty or missing")
        order = list(range(len(pl["items"])))
        if pl.get("shuffle"):
            random.shuffle(order)
        if manual:
            self._tests_stop("you picked something")
        with self.lock:
            if manual:
                self._manual()
                self.interrupt = None                 # as play_scene: the owner's pick ends a show/celebration
            self.evolve = None
            self.playlist = {"name": name, "order": order, "idx": -1, "next_at": 0.0, "fade": float(pl.get("fade", 2))}
            self._advance(first=True, fade=fade)

    def _advance(self, first=False, fade: float | None = None):
        pl_cfg = self.cfg.data.get("playlists", {}).get(self.playlist["name"])
        if not pl_cfg or not pl_cfg.get("items"):
            self.playlist = None
            return
        st = self.playlist
        st["idx"] = (st["idx"] + 1) % len(st["order"])
        if st["idx"] >= len(pl_cfg["items"]):
            st["idx"] = 0
        item = pl_cfg["items"][st["order"][st["idx"]] % len(pl_cfg["items"])]
        st["next_at"] = time.time() + max(0.1, float(item.get("minutes", 5))) * 60
        try:
            self.play_preset(item["preset"], fade=(fade or 0) if first else st["fade"], manual=False, keep_playlist=True)
        except (OSError, ValueError, KeyError) as e:
            log.warning("playlist item %s failed: %s", item, e)
        self.playing = {"kind": "playlist", "name": st["name"], "item": item.get("preset"),
                        "item_name": (self.playing or {}).get("name")}

    def run_program(self, prog: dict | None, manual: bool = False, fade: float | None = None,
                    live: bool = True):
        """fade: seconds to crossfade from what is playing (None: each kind's usual).
        live=False: only set up the program, leave the lights as they are."""
        if not prog:
            self.stop(manual=manual)
            return
        if prog.get("playlist"):
            self.play_playlist(prog["playlist"], manual=manual, fade=fade)
        elif prog.get("evolve"):
            self.play_evolve(prog["evolve"], float(prog.get("minutes", 3)), manual=manual, fade=fade)
        elif prog.get("preset"):
            self.play_preset(prog["preset"], fade=1.0 if fade is None else fade, manual=manual)
        if live:
            self.set_live(True, manual=manual)

    def stop(self, manual: bool = True, release: bool = True):
        self._tests_stop("stop")
        with self.lock:
            if manual:
                self._manual()
                self.phone_only = False               # lights off: the next tap lights the house again
            self.playlist, self.playing, self.evolve = None, None, None
            self.interrupt = None                     # Stop really stops shows and celebrations too
            self.vqueue.clear()                       # the visitors who asked are long gone by next time
            self.engine.set_scene(None)
            self.look = None
            self.engine.set_live(False, release=release)

    # ---------------------------------------------------- interruptions
    def start_interrupt(self, d: dict, seconds: float, label: str, force_live: bool = False,
                        fade: float = 0.3, transition: str = "crossfade", resume_show: bool = False,
                        look: str | None = None, only: str | None = None) -> bool:
        """Play a scene for a while (celebration, countdown), then put back what was playing.
        resume_show: a running show is paused, not ended, and picks up again afterwards.
        look: the preset id it plays (a show cue, a visitor's pick), which then plays at its
        own speed; None: a made-up scene (countdown, scoreboard), which plays at 1x."""
        with self.lock:
            if self.diag_active or self.map_state:
                return False
            ms = self.match_state
            if ms is not None and ms["took"] and self._live_on_gen == ms["gen"] and not force_live:
                return False                          # the lights are only on for a colour test
            if not self.engine.live and not force_live:
                return False
            sc = Scene.from_dict(d, self.user_palettes)     # a bad scene leaves no state behind
            # lights that are only on for the colour test count as off: they go off again afterwards
            was_live = self.engine.live and not (ms is not None and ms["took"] and self._live_on_gen == ms["gen"])
            if ms is not None:                        # a show or celebration ends the colour test
                ms["took"] = ms["took"] and not force_live
                self._end_match()
            if self.interrupt is None:
                self.interrupt = {"scene": self.scene_dict, "playing": self.playing, "live": was_live,
                                  "look": self.look}
            it = self.interrupt
            if resume_show and it.get("show"):
                # what the show had on the lights, for a part-only cue to go back over
                it["resume"] = {"show": it["show"], "label": it.get("label"), "at": time.time(),
                                "under": (self.engine.scene, float(self.engine.master.get("speed", 1.0)))}
            elif not resume_show:
                it.pop("resume", None)                # anything else replaces a paused show for good
            self.interrupt["until"] = time.time() + seconds
            self.interrupt["label"] = label
            for k in ("show", "visitor", "scoreboard", "event"):
                self.interrupt.pop(k, None)
            self.engine.set_scene(sc, fade, transition=transition, only=only,
                                  speed=self._enter_look(self._preset_look(look) if look else self._other_look()))
            self.playing = {"kind": "event", "name": label}
            if force_live:
                self.set_live(True, manual=False)
            log.info("interrupt: %s for %.0f s", label, seconds)
            return True

    def end_interrupt(self):
        with self.lock:
            st, self.interrupt = self.interrupt, None
            if not st:
                return
            if st.get("resume") and self._resume_show(st):
                return
            back = self._back_look(st.get("look"), st.get("playing")) if st["scene"] else None
            self.engine.set_scene(Scene.from_dict(st["scene"], self.user_palettes) if st["scene"] else None, 1.5,
                                  speed=self._enter_look(back) if back else None)
            if back is None:
                self.look = None
            self.playing = st["playing"]
            if not st["live"]:
                if self._schedule_on_pending():
                    self._schedule_tick()             # the schedule's lights-on came during it: stay on
                else:
                    self.vqueue.clear()
                    self.engine.set_live(False, release=True)

    def _resume_show(self, st: dict) -> bool:
        """Back into the show a celebration paused, at the cue it had reached."""
        rs = st["resume"]
        show = dict(rs["show"])
        cues = self._show_cues(self.show_def(show["name"]))
        if not cues or show.get("idx", 0) >= len(cues):
            return False
        now = time.time()
        if show.get("next_at"):
            show["next_at"] += max(0.0, now - rs["at"])     # the cue gets the rest of its time
        cue = cues[show["idx"]]
        try:
            sc = Scene.from_dict(self._cue_scene(cue, show, now), self.user_palettes)
        except (OSError, ValueError, KeyError, TypeError):
            return False
        self.interrupt = {"scene": st["scene"], "playing": st["playing"], "live": st["live"],
                          "label": rs.get("label") or f"Show: {show['name']}", "show": show, "look": st.get("look")}
        self.interrupt["until"] = self._show_until(show, cues)
        only = self._cue_only(cue)
        self.engine.set_scene(sc, 1.5, transition=cue.get("transition", "crossfade"), only=only,
                              speed=self._enter_look(self._cue_look(cue)), under=rs.get("under") if only else None)
        self.playing = {"kind": "event", "name": self.interrupt["label"]}
        log.info("show %s resumes after the interruption", show["name"])
        return True

    def _schedule_on_pending(self) -> bool:
        """The schedule wants the lights on with a program it hasn't applied yet (its
        on-change arrived while an interrupt held it back)."""
        sch = self.cfg.data.get("schedule", {})
        if not sch.get("enabled") or self.diag_active or self.map_state:
            return False
        now = datetime.now().astimezone()
        if self.override_until and now < self.override_until:
            return False
        try:
            ev = sched.evaluate(now, sch)
        except (TypeError, ValueError, KeyError):
            return False
        return bool(ev.get("active")) and json.dumps(ev["program"], sort_keys=True) != self._sched_key

    # ----------------------------------------------------------- shows
    ANCHOR_WINDOW = 20 * 60          # a clock-pinned countdown cue is honoured this long before its time
    OWNS_AFTER = 10 * 60             # lights-off waits for a show pinned to a moment until this long after it

    def show_def(self, name: str) -> dict | None:
        """A user show, or else the built-in one of that name (the user's copy wins)."""
        sh = (self.cfg.data.get("shows") or {}).get(name)
        return sh if isinstance(sh, dict) else shows_builtin.BUILTIN_SHOWS.get(name)

    def shows_list(self) -> list[dict]:
        """Built-in shows first, then the user's; one entry per name."""
        user = self.cfg.data.get("shows") or {}
        names = list(shows_builtin.BUILTIN_SHOWS) + [n for n in user if n not in shows_builtin.BUILTIN_SHOWS]
        out = []
        for name in names:
            sh = self.show_def(name) or {}
            cues = self._show_cues(sh)
            mine = isinstance(user.get(name), dict)
            out.append({"name": name, "builtin": not mine, "overrides_builtin": mine and name in shows_builtin.BUILTIN_SHOWS,
                        "cues": len(cues), "seconds": round(sum(self._cue_secs(c) for c in cues)),
                        "loop": sh.get("end") == "loop", "description": str(sh.get("description", ""))})
        return out

    def copy_show(self, name: str, new_name: str = "") -> str:
        """Copy a show (built-in or user) into the user's shows, to edit."""
        src = self.show_def(name)
        if not src:
            raise ValueError(f"no show called {name!r}")
        user = self.cfg.data.get("shows") or {}
        new_name = str(new_name or "").strip()[:80]
        if not new_name:
            new_name, k = f"{name} (copy)", 2
            while new_name in user or new_name in shows_builtin.BUILTIN_SHOWS:
                new_name, k = f"{name} (copy {k})", k + 1
        elif new_name in user and new_name != name:
            raise ValueError(f"there is already a show called {new_name!r}")
        d = json.loads(json.dumps(src))
        d.pop("builtin", None)
        with self.cfg.lock:
            self.cfg.data["shows"] = {**user, new_name: d}
            self.cfg.save()
        return new_name

    @staticmethod
    def _show_cues(show: dict | None) -> list[dict]:
        return [c for c in (show or {}).get("cues", []) if shows_builtin.cue_ok(c)]

    @staticmethod
    def _cue_only(cue: dict) -> str | None:
        """A cue's "only": the part of the house it plays on (the rest keeps what was on);
        None: the whole house."""
        v = cue.get("only")
        return v if isinstance(v, str) and v and v != "all" else None

    @staticmethod
    def _cue_secs(cue: dict) -> float:
        try:
            secs = max(1.0, float(cue.get("seconds", 20)))
        except (TypeError, ValueError):
            secs = 20.0
        if cue.get("countdown_to"):
            secs = float(int(max(3, min(99, secs))))     # what the countdown scene can show (and plays)
        return secs

    def _show_anchor(self, cues: list[dict], now: float) -> tuple[float | None, int | None]:
        """(unix time, cue index) of a countdown cue pinned to the clock, if that time is near."""
        j = next((k for k, c in enumerate(cues) if c.get("countdown_to")), None)
        if j is None:
            return None, None
        try:
            hm = sched._hm(str(cues[j]["countdown_to"]))
        except (ValueError, AttributeError):
            return None, j
        nowd = datetime.fromtimestamp(now).astimezone()
        at = nowd.replace(hour=hm.hour, minute=hm.minute, second=0, microsecond=0)
        if at.timestamp() <= now:
            at = datetime.fromtimestamp(at.timestamp() + 86400).astimezone().replace(
                hour=hm.hour, minute=hm.minute, second=0, microsecond=0)
        left = at.timestamp() - now
        return (at.timestamp() if 0 < left <= self.ANCHOR_WINDOW else None), j

    def _cue_scene(self, cue: dict, st: dict | None = None, now: float | None = None) -> dict:
        if cue.get("countdown_to"):
            secs = int(self._cue_secs(cue))
            target = (st or {}).get("anchor") or (now or time.time()) + secs
            return shows.countdown_scene(target, secs, min(10, secs))
        return self.presets.get(cue["preset"])

    def _cue_end(self, st: dict, cues: list[dict], idx: int, now: float) -> float:
        """When cue idx (starting now) gives way to the next one."""
        if idx == st.get("anchor_idx") and st.get("anchor"):
            return st["anchor"]                       # a pinned countdown ends exactly on time
        prev = st.get("next_at")
        secs = self._cue_secs(cues[idx])
        if prev and 0 <= now - prev < 2:              # chain from the planned time: no drift over a show
            return prev + secs
        return now + secs

    def _show_until(self, st: dict, cues: list[dict]) -> float:
        rest = sum(self._cue_secs(c) for c in cues[st["idx"] + 1:])
        if st["loop"]:
            return float(st.get("stop_at") or 10 ** 12)
        return st["next_at"] + rest + 3

    def play_show(self, name: str, manual: bool = True, force_live: bool | None = None, start: int = 0) -> bool:
        """start: the cue to begin at (0: the first; Shows -> "▶ from this cue")."""
        show = self.show_def(name)
        cues = self._show_cues(show)
        if not cues:
            raise ValueError(f"show {name!r} has no cues")
        if isinstance(start, bool) or not isinstance(start, int) or not 0 <= start < len(cues):
            raise ValueError(f"show {name!r} has no cue {start + 1 if isinstance(start, int) else start!r}"
                             f" (it has {len(cues)})")
        if manual:
            self._tests_stop("you picked something")
            with self.lock:
                self._dusk_to_program(swap_only=True)    # the show returns to the program, not the dusk sky
            self._manual()
        now = time.time()
        anchor, aidx = self._show_anchor(cues, now)
        if start and aidx is not None and start > aidx:
            anchor = None                             # started past the countdown: no moment to keep
        st = {"name": name, "idx": start, "loop": (show or {}).get("end") == "loop", "anchor": anchor,
              "anchor_idx": aidx, "owns": anchor, "next_at": None}
        first = cues[start]
        with self.lock:
            ok = self.start_interrupt(self._cue_scene(first, st, now), 10 ** 12, f"Show: {name}",
                                      force_live=manual if force_live is None else force_live,
                                      fade=float(first.get("fade", 1.5)),
                                      transition=first.get("transition", "crossfade"),
                                      look=self._cue_look(first).get("id"), only=self._cue_only(first))
            if ok:
                st["next_at"] = self._cue_end(st, cues, start, now)
                self.interrupt["show"] = st
                self.interrupt["until"] = self._show_until(st, cues)
        return ok

    def _show_tick(self, now: float):
        it = self.interrupt
        st = it and it.get("show")
        if not st:
            return
        cues = self._show_cues(self.show_def(st["name"]))
        if not cues:
            self.end_interrupt()
            return
        a, j = st.get("anchor"), st.get("anchor_idx")
        pinned = a is not None and j is not None and j < len(cues)
        jump = pinned and st["idx"] < j and now >= a - self._cue_secs(cues[j])
        if not jump and now < st["next_at"]:
            return
        if jump:
            nxt = j                                   # the clock says it's time for the countdown
        else:
            nxt = st["idx"] + 1
            if pinned and nxt == j and now < a - self._cue_secs(cues[j]) - 1:
                nxt = 0                               # early: play the build-up again until it's time
            elif nxt >= len(cues):
                if not st["loop"]:
                    self.end_interrupt()
                    return
                nxt = 0
        if pinned and nxt > j:
            st["anchor"] = None                       # the moment has passed; later loops are ordinary
        cue = cues[nxt]
        try:
            sc = Scene.from_dict(self._cue_scene(cue, st, now), self.user_palettes)
            self.engine.set_scene(sc, float(cue.get("fade", 1.5)), transition=cue.get("transition", "crossfade"),
                                  speed=self._enter_look(self._cue_look(cue)), only=self._cue_only(cue))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("show cue %s failed: %s", cue, e)
        st["next_at"] = self._cue_end(st, cues, nxt, now)
        st["idx"] = nxt
        it["until"] = self._show_until(st, cues)

    def _pinned(self, now: float) -> bool:
        """Something pinned to a moment is on (an event countdown/party, or a show that owns
        its countdown, from the build-up to the finale): a celebration waits for it."""
        it = self.interrupt or {}
        if it.get("event"):
            return True
        owns = (it.get("show") or {}).get("owns")
        return bool(owns) and owns - self.ANCHOR_WINDOW <= now < owns + self.OWNS_AFTER

    WIN_HOLD_S = 3600.0          # a win while the lights are off waits this long for lights-on
    EXTRA_POINT_S = 300.0        # a 1-2 point update this soon after our touchdown is its extra point

    def _pending_tick(self, now: float, force_live: bool = False):
        """Start the delayed celebrations that are due. A running show pauses for one and
        then carries on; a pinned moment (New Year's) holds them until it is over."""
        for item in list(self._pending):
            if now < item[0]:
                continue
            with self.lock:
                if self._pinned(now):
                    return
                self._pending.remove(item)
                _, kind, colors = item
                d, secs = shows.celebration(kind, colors)
                if (not self.start_interrupt(d, secs, d["name"], force_live=force_live, resume_show=True)
                        and kind == "win" and not self.engine.live and now - item[0] < self.WIN_HOLD_S):
                    self._pending.append(item)        # a win in daylight: celebrate it at lights-on

    def _show_owns(self, ts: float) -> bool:
        """A running show has its own countdown pinned to (about) this moment."""
        st = (self.interrupt or {}).get("show") or {}
        return bool(st.get("owns")) and abs(st["owns"] - ts) < 300

    def _showtimes_tick(self):
        now = datetime.now().astimezone()
        mins = now.hour * 60 + now.minute
        for k, stt in enumerate(self.cfg.data.get("showtimes", [])):
            if not stt.get("enabled", True):
                continue
            try:
                a = sched._hm(stt.get("from", "17:00"))
                b = sched._hm(stt.get("to", "22:00"))
            except ValueError:
                continue
            lo, hi = a.hour * 60 + a.minute, b.hour * 60 + b.minute
            # the after-midnight part of a window that crosses midnight belongs to the evening it began
            night = now - timedelta(days=1) if lo > hi and mins <= hi else now
            if not sched.showtime_on_night(stt, night.date()):   # optional date(s) "MM-DD", else weekdays
                continue
            every = max(5, int(stt.get("every", 60)))
            inside = lo <= mins <= hi if lo <= hi else (mins >= lo or mins <= hi)     # may cross midnight
            key = (k, now.date().isoformat(), mins)
            if not inside or ((mins - lo) % 1440) % every:
                if not self._showtime_late(stt, lo, hi, mins):
                    continue
                key = (k, now.date().isoformat(), lo)    # its first slot tonight, started late
            if key in self._showtimes_done:
                continue
            if stt.get("only_when_on", True) and not self.engine.live:
                continue                            # the schedule may switch them on later this minute
            it = self.interrupt
            if it and not (it.get("scoreboard") or it.get("visitor")):
                continue                            # a countdown or celebration: try again next tick this minute
            if self.bulbcheck.active or self.colourtest.active:
                self._tests_stop("a show is due")    # showtime wins: the house is the show's
            try:
                # only_when_on false: switch the lights on for it (and off again afterwards).
                # A scoreboard or visitor pick stands aside (queued picks resume after the show).
                if self.play_show(stt["show"], manual=False, force_live=not stt.get("only_when_on", True)):
                    self._showtimes_done.add(key)
                    self._limit_forced_loop(now, b)
            except (KeyError, ValueError, TypeError, OSError) as e:
                self._showtimes_done.add(key)
                log.warning("showtime failed: %s", e)

    def _showtime_late(self, stt: dict, lo: int, hi: int, mins: int) -> bool:
        """A loop show due earlier this evening (e.g. Santa's coming at 5:15 pm) that never
        started: the controller was restarted after its minute, or a long celebration
        covered it. It plays for what is left of the evening rather than not at all.
        Also a one-shot show whose countdown is pinned to a moment still ahead (New Year's
        Eve at 11:55 pm, the PC restarted at 11:57): its build-up repeats until the
        countdown, so midnight still gets the show."""
        if lo == hi and mins > lo:
            sh = self.show_def(str(stt.get("show", "")))
            now = time.time()
            anchor, _ = self._show_anchor(self._show_cues(sh), now)
            slot = datetime.fromtimestamp(now).astimezone().replace(hour=lo // 60, minute=lo % 60, second=0,
                                                                     microsecond=0).timestamp()
            if anchor is not None and 0 < anchor - slot <= self.ANCHOR_WINDOW:
                return True
        if not stt.get("only_when_on", True) or lo > hi or mins <= lo or not self.engine.live:
            return False
        if self.cfg.data.get("schedule", {}).get("enabled") and not (self.sched_status or {}).get("active"):
            return False                                  # lights on by hand after lights-off
        return (self.show_def(str(stt.get("show", ""))) or {}).get("end") == "loop"

    def _limit_forced_loop(self, now: datetime, to):
        """A loop show that a showtime switched the lights on for would otherwise run
        forever (the schedule never sees a change while the lights are meant to be off):
        it stops at the end of the showtime's 'to' minute, after at least one full pass."""
        with self.lock:
            it = self.interrupt
            st = (it or {}).get("show")
            if not st or not st.get("loop") or it.get("live"):
                return
            end = now.replace(hour=to.hour, minute=to.minute, second=0, microsecond=0)
            if end < now - timedelta(minutes=1):
                end += timedelta(days=1)                  # a window that crosses midnight
            cues = self._show_cues(self.show_def(st["name"]))
            st["stop_at"] = max(end.timestamp() + 60, time.time() + sum(self._cue_secs(c) for c in cues))
            it["until"] = self._show_until(st, cues)

    # ------------------------------------------------------------- pad
    def pad(self, action: str, on: bool | None = None, color: str = "#ff2000") -> str:
        """Momentary performance effects layered over whatever is playing."""
        e, now = self.engine, time.time()
        S = lambda d: Scene.from_dict(d)  # noqa: E731
        if action == "blackout":
            e.blackout = bool(on) if on is not None else not e.blackout
            return "blackout" if e.blackout else "lights back"
        if action == "white":                     # colour-matching aid: every run plain white
            if on is False:
                e.overlays.pop("pad:white", None)
            else:
                e.overlays["pad:white"] = (S({"layers": [{"effect": "solid", "params": {"color": "#ffffff"}}]}),
                                           "normal", 1.0, now + 120, now, 0)
            return "white test"
        if action == "hue":
            e.hue_sweep = (now, 4.0)
            return "hue sweep"
        hold = on is not None
        if hold and on is False:
            e.overlays.pop("pad:" + action, None)
            return "off"
        until = now + (3600 if hold else {"flash": 1.5, "strobe": 3, "sparkle": 5, "fireworks": 8,
                                           "wash": 3, "comet": 4}.get(action, 3))
        spec = {
            "flash": ({"layers": [{"effect": "solid", "params": {"color": "#ffffff"}}]}, "add", 1.0, 0.35),
            # a tap is a 3 s burst; a latched strobe flashes slowly (STROBE_HOLD_RATE): a whole
            # house flashing 3-30 times a second for minutes is a seizure risk and distracts drivers
            "strobe": ({"layers": [{"effect": "solid", "params": {"color": "#ffffff"},
                                    "fx": [{"type": "strobe", "params": {"rate": STROBE_HOLD_RATE if hold else 12,
                                                                         "duty": 0.35}}]}]}, "add", 1.0, 0),
            "sparkle": ({"layers": [{"effect": "sparkle", "params": {"rate": 40, "decay": 0.2}}]}, "add", 1.0, 0),
            "fireworks": ({"layers": [{"effect": "bursts", "params": {"interval": 0.4, "life": 1.5}}]}, "lighten", 1.0, 0),
            "wash": ({"layers": [{"effect": "solid", "params": {"color": color}}]}, "normal", 0.9, 1.2),
            "comet": ({"layers": [{"effect": "comet", "params": {"speed": 80, "count": 3, "tail": 25}}]}, "add", 1.0, 0),
        }.get(action)
        if not spec:
            raise ValueError(f"unknown pad action {action}")
        d, mode, op, decay = spec
        e.overlays["pad:" + action] = (S(d), mode, op, until, now, decay)
        return action

    # ------------------------------------------------- match the runs
    MATCH_HOLD = 180.0                          # a test colour lasts this long without a tap or a ping (3 min)

    def calibrations(self) -> dict[str, dict]:
        return {r.mac: calibrate.read(self.cfg.devices.get(r.mac, {})) for r in self.engine.layout.runs}

    def _set_cal(self, mac: str, c: dict) -> dict:
        """Store one run's calibration and apply it at once (no engine rebuild). Call with
        self.cfg.lock held."""
        c = calibrate.write(self.cfg.device(mac), c)
        r = self.engine.layout.run(mac)
        if r is not None:
            calibrate.apply_to_run(r, c)
        return c

    def calibrate(self, b: dict) -> dict:
        """POST /api/calibrate. {mac, brightness?, gain?, gamma?, fade?}: set fields;
        {mac, nudge: warmer|cooler|brighter|dimmer|even|less-even}: one tap;
        {mac, reset: true}: this run back to normal; {reset: "all"}: every run.
        Returns every run's calibration (mac -> calibration)."""
        return self.calibrate_with_note(b)[0]

    def calibrate_with_note(self, b: dict) -> tuple[dict[str, dict], str]:
        """calibrate(), plus a short message for the owner when a tap did something they
        might not expect (empty otherwise)."""
        note = ""
        with self.cfg.lock:
            cals = self.calibrations()
            if b.get("reset") == "all":
                for m in cals:
                    self._set_cal(m, dict(calibrate.IDENTITY))
            else:
                mac = str(b.get("mac", ""))
                if mac not in cals:
                    raise ValueError("unknown run")
                if b.get("reset"):
                    self._set_cal(mac, dict(calibrate.IDENTITY))
                elif b.get("nudge"):
                    names = {r.mac: r.name for r in self.engine.layout.runs}
                    note = calibrate.nudge_note(cals, mac, str(b["nudge"]), names)
                    for m, c in calibrate.nudge(cals, mac, str(b["nudge"])).items():
                        self._set_cal(m, c)
                else:
                    c = dict(cals[mac])
                    for k in ("brightness", "gamma", "fade", "floor"):
                        if k in b:
                            c[k] = b[k]
                    if "gain" in b:
                        g = b["gain"]
                        if not isinstance(g, (list, tuple)) or len(g) != 3:
                            raise ValueError("gain needs three numbers (red, green, blue)")
                        c["gain"] = list(g)
                    self._set_cal(mac, c)
            self.cfg.save()
        return self.calibrations(), note

    def _tests_stop(self, why: str):
        """End the Bulb check and the colour order test (whichever is on the lights)."""
        self.bulbcheck.stop(why)
        self.colourtest.stop(why)

    def set_color_order(self, mac: str, order: str) -> dict:
        """More -> Match the runs: set a run's colour order directly (for people who know
        their wiring). Takes effect on the next frame; nothing else changes."""
        o = colororder.check(order)
        with self.cfg.lock:
            if mac not in self.cfg.devices or self.engine.layout.run(mac) is None:
                raise ValueError("that run isn't in the show")
            d = self.cfg.devices[mac]
            changed = colororder.of(d) != o
            colororder.set_order(d, o)
            self.cfg.save()
        log.info("colour order of %s set to %s", self.cfg.devices[mac].get("name", mac), o)
        note = colororder.NUDGE_NOTE if changed and colororder.tuned(d) else ""
        return {"mac": mac, "order": o, "label": colororder.label(o), "say": colororder.say(o), "note": note}

    def match(self, action: str, color: str | None = None) -> dict:
        """POST /api/match: one test colour on every run at once, over whatever is playing.
        It is an overlay, so the scene underneath keeps running and ending the test brings
        back exactly what was on. action: start | color | ping | stop. If the lights were
        off, the test switches them on, and off again afterwards (unless something else
        switched them on meanwhile). Never during a show, diagnostics or camera mapping;
        a show or celebration starting ends it, and so does a phone that stops pinging."""
        e, now = self.engine, time.time()
        with self.lock:
            st = self.match_state
            if action == "stop":
                self._end_match()
                return {"on": False}
            if action == "ping":                      # the phone still has the card open
                if not st:
                    return {"on": False}
                action, color = "color", st["color"]
            if action not in ("start", "color"):
                raise ValueError(f"unknown action {action}")
            if self.diag_active:
                raise ValueError("Diagnostics is using the lights. Close it first.")
            if self.map_state:
                raise ValueError("Camera mapping is using the lights. Finish it first.")
            if self.bulbcheck.active:                  # its takeover owns the boxes (and would hide the colour)
                raise ValueError(f"{self.bulbcheck.what()} is using the lights. Tap Done first.")
            if self.colourtest.active:                 # the same: it owns the boxes
                raise ValueError("The colour order test is using the lights. Tap Done first.")
            if st is None and (self.interrupt or {}).get("show"):
                raise ValueError("A show is playing. Try again when it ends.")
            key = color if color in calibrate.SWATCHES else (st or {}).get("color", "warm")
            if st is None:
                if not e.live and not any(d.get("ip") or (d.get("cloud") or {}).get("enabled")
                                          for d in self.cfg.devices.values() if d.get("pixel_count")):
                    raise ValueError("no devices with a known IP; scan first")
                took = not e.live
                st = self.match_state = {"took": took, "gen": self._live_on_gen, "interrupt": self.interrupt,
                                         "color": key, "until": now + self.MATCH_HOLD}
                switch_on = took
            else:
                switch_on = False
            st.update(color=key, until=now + self.MATCH_HOLD)
            w = e.wall()
            e.overlays["match"] = (Scene.from_dict(calibrate.swatch_scene(key)),
                                   "normal", 1.0, w + self.MATCH_HOLD + 5, w, 0)   # the engine's clock
            res = {"on": True, "color": key, "took_lights": st["took"], "blackout": e.blackout}
        if switch_on:
            # Switching the boxes on takes a second or so each: done outside the lock (as
            # set_live does) so status polls and the once-a-second tick don't wait on it.
            e.set_live(True)                          # the engine only: the schedule and the scene stay as they are
            with self.lock:
                if self.match_state is not st and st["took"] and self._live_on_gen == st["gen"] and e.live:
                    e.set_live(False, release=True)   # the test was stopped while the lights came on
        return res

    def _end_match(self):
        """Call with self.lock held."""
        st, self.match_state = self.match_state, None
        self.engine.overlays.pop("match", None)
        if st and st["took"] and self._live_on_gen == st["gen"] and self.engine.live:
            self.engine.set_live(False, release=True)  # the lights were off before the test

    def _match_tick(self, now: float):
        st = self.match_state
        if not st:
            return
        if (now >= st["until"] or self.diag_active or self.map_state
                or (self.interrupt is not None and (self.interrupt is not st["interrupt"]
                                                    or self.interrupt.get("show")))):
            self._end_match()                          # the phone went away, or a show / celebration began
        elif "match" not in self.engine.overlays:      # an engine rebuild drops overlays
            self.match("color", st["color"])

    # --------------------------------------------------------- visitors
    @property
    def vcfg(self) -> dict:
        return self.cfg.data.setdefault("visitor", {})

    def _visitor_on(self) -> bool:
        return bool(self.engine.live and not self.engine.blackout)     # a pick never switches the house on

    def visitor_state(self, client: str = "") -> dict:
        v = self.vcfg
        names = {p["id"]: p["name"] for p in self.presets.list()}
        it = self.interrupt or {}
        cur = it.get("visitor") if it else None
        you = None
        if client:                      # only this visitor's own pick: nothing about anyone else
            client = client[:64]
            if cur and cur.get("client") == client:
                you = {"playing": True, "name": cur.get("name")}
            else:
                pos = next((k for k, r in enumerate(self.vqueue) if r.get("client") == client), None)
                if pos is not None:
                    wait = pos * float(v.get("seconds", 60))
                    left = max(0.0, it["until"] - time.time()) if it and it.get("until") else 0.0
                    you = {"position": pos + 1, "name": names.get(self.vqueue[pos]["id"], "")}
                    if left > 6 * 3600:               # a looping show: no end time to count to
                        you.update(wait=None, after_show=True)
                    else:
                        you.update(wait=round(wait + left), after_show=bool(it) and not cur)
        on = self._visitor_on()
        return {"title": v.get("title") or "Pick the lights!", "message": v.get("message", ""),
                "on": on, "seconds": round(float(v.get("seconds", 60))),
                "next_on": None if on else self._visitor_next_on(),
                "presets": [{"id": i, "name": names[i]} for i in v.get("presets", []) if i in names],
                "queue": len(self.vqueue), "sparkle": bool(v.get("sparkle", True)),
                "snow": bool(v.get("snow", True)),
                "colours": [{"name": n, "hex": h} for n, h in VISITOR_COLOURS] if v.get("colours", True) else [],
                "now": cur.get("name") if cur else None, "you": you,
                "busy": bool(it) and not it.get("visitor"), "playing": self._visitor_playing(names),
                "station": self.visitor_station()}

    def _visitor_next_on(self) -> str | None:
        """When the schedule turns the lights on next ("at 4:36 pm", "tomorrow at 4:36 pm"), if it will."""
        ss = self.sched_status or {}
        if not self.cfg.data.get("schedule", {}).get("enabled") or ss.get("active") or not ss.get("on"):
            return None
        try:
            t = datetime.fromisoformat(ss["on"]).astimezone()
        except (TypeError, ValueError):
            return None
        today = datetime.now().astimezone().date()
        if t.date() == today:
            return "at " + tonight.fmt_time(t)
        if t.date() == today + timedelta(days=1):
            return "tomorrow at " + tonight.fmt_time(t)
        return None

    def _visitor_playing(self, names: dict) -> str | None:
        """What's on, for the visitor page, but only names the visitor may see anyway: a
        preset on their list (also inside a playlist) or a built-in show."""
        it = self.interrupt or {}
        show = (it.get("show") or {}).get("name")
        if show:
            return show if show in shows_builtin.BUILTIN_SHOWS else None
        if it:
            return None
        pl = self.playing or {}
        listed = {names[i] for i in self.vcfg.get("presets", []) if i in names}
        for n in (names.get(pl.get("item") or ""), pl.get("name")):
            if n and n in listed:
                return n
        return None

    def visitor_frame(self) -> str:
        """The house's current colours for the visitor page's little live view (cached
        briefly, so many phones polling cost one conversion; empty while it's off)."""
        now = time.time()
        c = self._vframe
        if now - c[0] > 0.2 or now < c[0]:
            c = self._vframe = (now, self.frame_hex() if self._visitor_on() else "")
        return c[1]

    def _vprune(self, now: float):
        if len(self._vlast) > 2000:
            keep = max(float(self.vcfg.get("cooldown", 60)), 30.0)   # longer than any fx limit
            self._vlast = {k: t for k, t in self._vlast.items() if now - t < keep}

    def visitor_pick(self, pid: str, client: str) -> dict:
        with self.lock:
            return self._visitor_pick(pid, client[:64])

    def _visitor_pick(self, pid: str, client: str) -> dict:
        v, now = self.vcfg, time.time()
        self._vprune(now)
        if pid not in v.get("presets", []):
            raise ValueError("that one isn't available")
        if not self._visitor_on():                       # it would only wait, unseen, and expire
            raise ValueError("The lights are off right now. Come back this evening!")
        cd = float(v.get("cooldown", 60))
        if now - self._vlast.get(client, 0) < cd:
            raise ValueError(f"You can pick again in {int(cd - (now - self._vlast[client]))} s")
        if len(self.vqueue) >= int(v.get("max_queue", 5)):
            raise ValueError("Lots of requests right now. Try again in a minute!")
        it = self.interrupt
        busy = bool(it) and not it.get("visitor")        # a show/celebration: picks wait for it to end
        if busy and it["until"] - now > 6 * 3600:        # a looping show never ends on its own
            raise ValueError("A light show is on right now. Try again after it!")
        self._vlast[client] = now
        pos = len(self.vqueue) + 1
        wait = (pos - 1) * float(v.get("seconds", 60))
        if it:
            wait += max(0.0, it["until"] - now)
        # A pick still waiting well past its expected turn is stale (its visitor has left).
        self.vqueue.append({"id": pid, "client": client, "expires": now + wait + self.VISITOR_STALE})
        return {"position": pos, "wait": round(wait), "busy": busy}

    def visitor_sparkle(self, client: str) -> str:
        with self.lock:
            return self._visitor_fx("sparkle", client[:64])

    def visitor_snow(self, client: str) -> str:
        with self.lock:
            return self._visitor_fx("snow", client[:64])

    def visitor_colour(self, hexcol: str, client: str) -> str:
        with self.lock:
            return self._visitor_fx("colour", client[:64], hexcol)

    def _visitor_fx(self, kind: str, client: str, hexcol: str = "") -> str:
        """A visitor's moment on the house, as an overlay on whatever is playing. Rate
        limited per visitor and for everyone together, and only fixed looks: the one
        thing a visitor's request carries into a scene is a colour from VISITOR_COLOURS."""
        now = time.time()
        self._vprune(now)
        if not self.vcfg.get({"colour": "colours"}.get(kind, kind), True):
            raise ValueError("not available")
        if kind == "colour":
            hexcol = str(hexcol or "").strip().lower()[:16]
            if hexcol not in {h for _, h in VISITOR_COLOURS}:
                raise ValueError("not available")
        per, every = VISITOR_LIMITS[kind]
        if now - self._vlast.get(f"{kind}:{client}", 0) < per or now - self._vlast.get(f"{kind}:*", 0) < every:
            raise ValueError("Give it a few seconds!")
        if not self.engine.live or self.engine.blackout or self.map_state or self.diag_active:
            raise ValueError("The lights are off right now.")
        it = self.interrupt or {}
        if it and not it.get("visitor"):     # a show, countdown, scoreboard or celebration: hands off
            raise ValueError("A show is on right now: try again after it!")
        n, win = VISITOR_BUDGET
        self._vmoments = [m for m in self._vmoments if 0 <= now - m < win][-n:]
        if len(self._vmoments) >= n:
            raise ValueError("Lots of fun at once! Give it a few seconds.")
        self._vmoments.append(now)
        self._vlast[f"{kind}:{client}"] = self._vlast[f"{kind}:*"] = now
        if kind == "sparkle":
            return self.pad("sparkle")
        seed = int(now * 10) % 9999
        if kind == "snow":
            secs, slots = 6.0, 2
            d = {"layers": [{"effect": "flurry", "params": {"repeat": False, "seconds": secs, "seed": seed}}]}
        else:
            secs, slots = 4.0, 3
            d = {"layers": [{"effect": "colour_ripple",
                             "params": {"repeat": False, "seconds": secs, "color": hexcol, "seed": seed}}]}
        # A few can overlap: each kind takes a free slot, or else the one ending soonest,
        # so a new one never cuts off a running one while a slot is free. Newest on top.
        ov = self.engine.overlays

        def ends(s):
            o = ov.get(f"visit:{kind}{s}")
            return o[3] if o and len(o) > 3 and o[3] > now else 0.0
        key = f"visit:{kind}{min(range(slots), key=ends)}"
        ov.pop(key, None)
        if kind == "snow":          # the scene dims a little so white flakes show over white lights
            self._visitor_veil(now, secs)
        ov[key] = (Scene.from_dict(d), "over", 1.0, now + secs + 0.2, now, 0)
        return kind

    def _visitor_veil(self, now: float, secs: float):
        """One shared dim for every flurry: a new one extends the veil that's on (so
        overlapping flurries never dim the scene below the intended half)."""
        ov, vk, et = self.engine.overlays, "visit:veil", self.engine.now()
        cur = ov.get(vk)
        if cur and len(cur) > 3 and cur[3] > now and hasattr(cur[0], "veil_t0"):
            lay = cur[0].layers[0]
            lay.resolved["seconds"] = max(float(lay.resolved["seconds"]), et - cur[0].veil_t0 + secs)
            ov[vk] = cur[:3] + (max(cur[3], now + secs + 0.2),) + cur[4:]
            return
        sc = Scene.from_dict({"layers": [{"effect": "veil", "params": {"seconds": secs, "depth": 0.5}}]})
        sc.veil_t0 = et
        ov.pop(vk, None)
        ov[vk] = (sc, "multiply", 1.0, now + secs + 0.2, now, 0)

    VISITOR_STALE = 10 * 60.0       # a queued pick this long past its expected turn is dropped
    VISITOR_HOLD = 15.0             # an owner feature blocked by a visitor pick gets this long a turn

    def _visitor_hold(self):
        """An owner feature (schedule, scoreboard, dusk handoff) is waiting only for a
        visitor pick to end: don't start the next pick until it has had its turn."""
        if (self.interrupt or {}).get("visitor"):
            self._vhold_until = time.time() + self.VISITOR_HOLD

    def _visitor_tick(self):
        now = time.time()
        self.vqueue[:] = [r for r in self.vqueue if r.get("expires", now + 1) > now]
        if not self.vqueue or not self.engine.live or self.engine.blackout or self.map_state or self.diag_active:
            return
        if self.match_state or self.bulbcheck.active or self.colourtest.active:   # a test is on the lights: picks wait
            return
        it = self.interrupt
        if it and not it.get("visitor"):            # a show, countdown or celebration is on: wait
            return
        if it and now < it["until"]:
            return
        if not it and now < self._vhold_until:      # the owner's schedule/scoreboard goes first
            return
        req = self.vqueue[0]
        try:
            d = self.presets.get(req["id"])
        except (OSError, ValueError):
            self.vqueue.pop(0)                         # preset deleted: drop the request
            return
        d = _strobe.make_safe(d)                       # a visitor's pick never carries the fast-strobe override
        try:
            ok = self.start_interrupt(d, float(self.vcfg.get("seconds", 60)), f"Visitor pick: {d.get('name')}",
                                      fade=1.5, look=req["id"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("visitor pick %s failed: %s", req.get("id"), e)
            self.vqueue.pop(0)                         # a preset that won't build: drop the request
            return
        if ok:
            self.vqueue.pop(0)
            self.interrupt["visitor"] = {"name": d.get("name"), "id": req["id"], "client": req.get("client")}

    # ------------------------------------------------------ self-healing
    def _health_loop(self):
        """Every 20 s while live, ask each box for its status. A box that vanished and
        came back (power blip), or whose state changed behind our back (Govee app,
        colour command), gets realtime re-enabled and its frame resent."""
        while not self._stop.wait(float(self.ecfg.get("heal_interval", 20.0))):
            try:
                e = self.engine
                if (not self.ecfg.get("self_heal", True) or not e.live or self.diag_active or self.map_state):
                    for h in self.health.values():
                        h["base"] = None
                    continue
                now = time.time()
                for mac, dev in list(e.output.devices.items()):
                    if not dev.get("ip"):
                        continue
                    h = self.health.setdefault(mac, {"miss": 0, "base": None, "pending": 0, "reasserts": [],
                                                     "last_enable": now, "seen": None, "paused": False})
                    st = self.lan.status(dev["ip"], timeout=1.5)
                    retried = st is None
                    if st is None:
                        # A box busy with 20 frames a second sometimes drops or delays one
                        # status reply. Ask once more before calling it gone: a box that is
                        # really rebooting misses both, a lost reply does not (and re-taking a
                        # box that never left makes the lights hitch).
                        st = self.lan.status(dev["ip"], timeout=2.5)
                    oh = getattr(self, "outhealth", None)
                    if oh is not None:
                        oh.poll(mac, st is not None, (st or {}).get("latency_ms"), retried, st)
                    if st is None:
                        h["miss"] += 1
                        continue
                    h["seen"] = now
                    # Only power and brightness: the colour a box reports moves with the show
                    # on some firmware, so comparing it re-took boxes that never left.
                    sig = (st.get("onOff"), st.get("brightness"))
                    # Any missed poll then a reply counts: a box that reboots between two
                    # polls comes back in its own mode with the same status signature.
                    back = h["miss"] >= 1
                    h["miss"] = 0
                    if h["base"] is None and not back:
                        h["base"] = sig
                        continue
                    changed = sig != h["base"] or st.get("onOff") == 0
                    h["pending"] = h["pending"] + 1 if changed else 0
                    periodic = float(self.ecfg.get("reenable_min", 0))
                    due = periodic > 0 and now - h["last_enable"] > periodic * 60
                    if back or h["pending"] >= 2 or due:
                        self._reassert(mac, "came back online" if back else "periodic" if due else "state changed")
            except Exception:  # noqa: BLE001
                log.exception("self-heal loop failed")

    def _reassert(self, mac: str, why: str):
        h, now = self.health[mac], time.time()
        h["reasserts"] = [t for t in h["reasserts"] if now - t < 900]
        if h["reasserts"] and now - h["reasserts"][-1] < 120:
            return
        if len(h["reasserts"]) >= 5:                # status keeps changing on its own: stop poking it
            if not h["paused"]:
                log.warning("self-heal paused for %s: its status keeps changing", mac)
            h["paused"] = True
            return
        h["paused"] = False
        log.info("self-heal: re-enabling realtime on %s (%s)", self.cfg.devices.get(mac, {}).get("name", mac), why)
        e = self.engine
        out = e.output
        # The status poll took a while: the lights may have been released since. Hold
        # the live lock so set_live(False) can't release the box mid-enable either.
        with getattr(e, "_live_lock", None) or threading.Lock():
            if not e.live or self.diag_active or self.map_state:
                return
            try:
                out._streamer(mac).enable()
                out._last.pop(mac, None)            # force the current frame to be resent
            except OSError as ex:
                log.warning("self-heal failed for %s: %s", mac, ex)
                return
        h["reasserts"].append(now)
        h["last_enable"] = now
        h["base"], h["pending"] = None, 0

    # ---------------------------------------------------------- events
    @property
    def events(self) -> list:
        ev = self.cfg.data.get("events")
        return shows.DEFAULT_EVENTS if ev is None else ev

    REMINDER_GAP = 180.0             # a 'days to go' reminder waits this long after a show, celebration, ...

    def _events_tick(self):
        now = datetime.now().astimezone()
        if not self.engine.live:
            self._last_reminder = time.time()     # the first reminder comes one interval after lights-on
        if self.interrupt is not None and not self.interrupt.get("reminder"):
            self._busy_at = time.time()           # not straight after a show: the house gets a breather
        for ev in self.events:
            if not ev.get("enabled", True):
                continue
            try:
                at = shows.next_occurrence(ev, now)
            except (KeyError, ValueError):
                continue
            key = (ev.get("name"), at.isoformat())
            secs = (at - now).total_seconds()
            if self._show_owns(at.timestamp()):        # e.g. the New Year's show counts down itself
                # Only what the show has actually reached is done: if a celebration (or
                # anything else) cuts the show off before then, the event still happens.
                st = self.interrupt["show"]
                j = st.get("anchor_idx")
                if j is not None and st.get("idx", 0) >= j:
                    self._events_done.add(("cd",) + key)
                if secs <= 0.5:
                    self._events_done.add(("party",) + key)
                continue
            cd = float(ev.get("countdown", 0))
            if cd > 0 and 0 < secs <= cd and ("cd",) + key not in self._events_done:
                self._events_done.add(("cd",) + key)
                if self.start_interrupt(shows.countdown_scene(at.timestamp(), int(cd), int(ev.get("digits", 10))),
                                        secs + 0.5, f"{ev.get('name')} countdown",
                                        force_live=ev.get("lights_on", True)):
                    self.interrupt["event"] = True     # pinned to a moment: lights-off time waits for it
            elif -2 < secs <= 0.5 and ("party",) + key not in self._events_done and float(ev.get("minutes", 0)) > 0:
                self._events_done.add(("party",) + key)
                cel = ev.get("celebrate", "fireworks")
                try:
                    d = self.presets.get(cel)
                except (OSError, ValueError):
                    d, cel = shows.celebration("win", ["#ffd700", "#ffffff"])[0], None
                d = _strobe.make_safe(d)                # celebrations keep Safe strobe on
                if self.start_interrupt(d, float(ev["minutes"]) * 60, ev.get("name", "Celebration"),
                                        force_live=ev.get("lights_on", True), look=cel):
                    self.interrupt["event"] = True
            # "days to go" reminders while the lights are on
            days = (at.date() - now.date()).days
            if (ev.get("reminders") and self.engine.live and not self.interrupt
                    and 0 < days <= int(ev.get("remind_from_days", 30))
                    and time.time() - self._last_reminder > float(ev.get("remind_every_min", 15)) * 60
                    and not 0 <= time.time() - self._busy_at < self.REMINDER_GAP):
                self._last_reminder = time.time()
                if self.start_interrupt(shows.days_scene(days), 8,
                                        f"{days} {'day' if days == 1 else 'days'} to {ev.get('name')}"):
                    self.interrupt["reminder"] = True

    # ------------------------------------------------------- live data
    def _live_loop(self):
        last_weather = 0.0
        next_game = {}
        while not self._stop.wait(2.0):
            try:
                now = time.time()
                w = self.cfg.data.get("weather", {})
                if w.get("enabled") and (now - last_weather > 600 or now < last_weather):
                    last_weather = now
                    sch = self.cfg.data.get("schedule", {})
                    try:
                        where = sched.location(sch)
                        if where is None:
                            raise ValueError("set your location first (Shows → Schedule)")
                        self.weather = {**live.parse_weather(live.fetch_json(live.weather_url(*where))), "at": now}
                    except Exception as e:  # noqa: BLE001
                        self.weather = {**self.weather, "error": str(e)}
                self._apply_weather()
                g = self.cfg.data.get("game", {})
                if g.get("enabled"):
                    for t in g.get("teams", []):
                        key = f"{t.get('league')}:{t.get('team')}"
                        # (a next poll further off than the longest wait: the clock was set back)
                        if now >= next_game.get(key, 0) or next_game[key] - now > 1800:
                            next_game[key] = now + self._poll_game(t, key)
                            # for the scoreboard text effect, held back like the celebrations
                            livedata.update_game(key, self.games.get(key), g.get("delay", 30))
                self._pending_tick(now, force_live=bool(g.get("when_lights_off")))
                with self.lock:
                    self._scoreboard_tick(now)
            except Exception:  # noqa: BLE001
                log.exception("live data loop failed")

    def _poll_game(self, t: dict, key: str) -> float:
        """Check one team; returns seconds until the next check."""
        league, team = t.get("league", "nfl"), t.get("team", "")
        try:
            game = live.find_game(live.fetch_json(live.scoreboard_url(league)), team)
        except Exception as e:  # noqa: BLE001
            prev = self.games.get(key) or {}
            self.games[key] = {**prev, "error": str(e)}
            return 30 if prev.get("state") == "in" else 300       # one blip mid-game: retry soon
        prev = self.games.get(key)
        now = time.time()
        self.games[key] = {**game, "polled": now} if game else {"state": "none", "team": team}
        if not game:
            return 1800
        delay = float(self.cfg.data.get("game", {}).get("delay", 30))
        kick = livedata._kickoff(game)
        # "pre" too: a score already on the board at the first poll after kickoff counts
        if prev and prev.get("id") == game["id"] and prev.get("state") in ("pre", "in", "post"):
            delta = game["score"] - int(prev.get("score") or 0)
            if delta > 0 and game["state"] == "in":
                kind = live.classify(league, delta)
                after_td = now - self._last_td.get(key, float("-inf")) <= self.EXTRA_POINT_S
                if not (kind == "score" and delta <= 2 and after_td and league in ("nfl", "college-football")):
                    if kind == "touchdown":           # (the kick or two-point try after it is part of it)
                        self._last_td[key] = now
                    self._pending.append((now + delay, kind, game["colors"]))
            # a win, unless it is old news (the PC slept through the game and woke a day later)
            if (prev.get("state") == "in" and game["state"] == "post" and game["score"] > game["opp_score"]
                    and (kick is None or now - kick <= livedata.KICKOFF_MAX)):
                self._pending.append((now + delay, "win", game["colors"]))
        if game["state"] == "in":
            return 15
        if game["state"] == "pre" and kick is not None and -600 <= now - kick < 3 * 3600:
            return 60                                 # kickoff is close (or late): don't miss the start
        return 300

    SCOREBOARD_FRESH = 120.0        # an in-progress game polled longer ago than this is not shown

    def _scoreboard_tick(self, now: float):
        """While a followed team is playing and the lights are on, show the score on the
        zigzag every game.scoreboard_every minutes for scoreboard_seconds. Waits for (never
        cuts off) shows, celebrations, visitors and countdowns; scoring celebrations still
        cut in over it."""
        g = self.cfg.data.get("game") or {}
        try:
            every = float(g.get("scoreboard_every") or 0) * 60
            secs = max(5.0, min(300.0, float(g.get("scoreboard_seconds") or 20)))
            delay = max(0.0, min(600.0, float(g.get("delay", 30))))
        except (TypeError, ValueError):
            return
        teams = {f"{t.get('league')}:{t.get('team')}" for t in g.get("teams", []) if isinstance(t, dict)}
        game = next((v for k, v in self.games.items()
                     if k in teams and isinstance(v, dict) and v.get("state") == "in" and "error" not in v
                     and now - float(v.get("polled") or 0) < self.SCOREBOARD_FRESH), None)
        if every <= 0 or not g.get("enabled") or game is None:
            if not (every > 0 and g.get("enabled") and any(
                    k in teams and isinstance(v, dict) and v.get("state") == "in" and "error" in v
                    for k, v in self.games.items())):
                self._scoreboard_at = None            # a failed poll mid-game keeps the cadence
            return
        every = max(60.0, every)
        if self._scoreboard_at is None:
            # the first one once the (broadcast-delayed) score has reached the text effect
            self._scoreboard_at = now + min(every, delay + 10)
            return
        if now < self._scoreboard_at:
            return
        e = self.engine
        if (not e.live or e.blackout or self.interrupt is not None or self.map_state or self.diag_active
                or self._pending):
            self._visitor_hold()
            return                                    # busy: try again in a moment
        if self.start_interrupt(shows.scoreboard_scene(game), secs, f"Scoreboard: {game.get('team', '')}".strip(),
                                fade=1.0):
            self.interrupt["scoreboard"] = True
            self._scoreboard_at = now + max(every, secs + 30)

    WEATHER_STALE = 45 * 60.0       # conditions older than this (fetches failing) are not shown

    def _apply_weather(self):
        w = self.cfg.data.get("weather", {})
        now = time.time()
        forced = {k for k, until in self._forced_weather.items() if until > now}
        cond = self.weather if w.get("enabled") else {}
        if now - float(cond.get("at") or 0) > self.WEATHER_STALE:
            cond = {}                                 # fetches failing for a while: drop old snow/storm/wind
        want = {}
        if (w.get("snow", True) and cond.get("snow")) or "snow" in forced:
            want["snow"] = ({"layers": [{"effect": "snowfall", "params": {"density": 0.8}}]}, "lighten", 1.0)
        if (w.get("rain") and cond.get("rain")) or "rain" in forced:
            want["rain"] = ({"layers": [{"effect": "rain"}]}, "lighten", 0.8)
        if (w.get("storm", True) and cond.get("storm")) or "storm" in forced:
            want["storm"] = ({"layers": [{"effect": "lightning", "params": {"interval": 7}}]}, "add", 1.0)
        wind = max(float(cond.get("wind_mph") or 0), float(cond.get("gust_mph") or 0) * 0.7)
        if "wind" in forced:
            wind = 35
        if w.get("wind", True) and wind >= 12 or "wind" in forced:
            depth = min(0.6, (wind - 8) / 40)
            want["wind"] = ({"layers": [{"effect": "solid", "params": {"color": "#ffffff"},
                                         "fx": [{"type": "shimmer", "params": {"depth": depth, "rate": 1 + wind / 8}}]}]},
                            "multiply", 1.0)
        ov = self.engine.overlays
        for k in ("snow", "rain", "storm", "wind"):      # only our own keys: pad hits live here too
            if k in ov and k not in want:
                ov.pop(k, None)
        for k, (d, mode, op) in want.items():
            if k not in ov or getattr(ov[k][0], "_spec", None) != d:
                sc = Scene.from_dict(d)
                sc._spec = d
                ov[k] = (sc, mode, op)

    def test_live(self, kind: str):
        if kind in ("snow", "rain", "storm", "wind"):
            self._forced_weather[kind] = time.time() + 60
            self._apply_weather()
            return f"{kind} overlay for 60 s"
        if kind in ("touchdown", "field goal", "score", "win"):
            g = next(iter(self.games.values()), {}) or {}
            d, secs = shows.celebration(kind, g.get("colors") or ["#fc4c02", "#0a2343"])
            self.start_interrupt(d, min(secs, 20), d["name"], force_live=True)
            return d["name"]
        if kind == "countdown":
            self.start_interrupt(shows.countdown_scene(time.time() + 12, 12, 10), 15, "Countdown test", force_live=True)
            return "countdown"
        if kind == "days":
            self.start_interrupt(shows.days_scene(24), 8, "Days to go test", force_live=True)
            return "days to go"
        raise ValueError(f"unknown test {kind}")

    # --------------------------------------------------------- mapping
    def map_start(self, level: float = 0.35) -> dict:
        from .effects import MAP_BITS, MAP_OFF, MAP_ON, MAP_SLOT, map_cycle
        self._tests_stop("camera mapping")
        with self.lock:
            if self.map_state is None:
                ms = self.match_state
                lit = self.engine.live and not (ms is not None and ms["took"] and self._live_on_gen == ms["gen"])
                if ms is not None:                 # mapping ends the colour test; it keeps the lights
                    ms["took"] = False
                    self._end_match()
                it, self.interrupt = self.interrupt, None
                base = it or {"scene": self.scene_dict, "playing": self.playing, "live": lit}
                self.map_state = {"scene": base["scene"], "playing": base["playing"], "live": base["live"],
                                  "look": base.get("look") if it else self.look, "blackout": self.engine.blackout}
            self.engine.master["speed"] = 1.0
            self.look = self._other_look()
            self.engine.blackout = False
            for k in [k for k in self.engine.overlays if k.startswith(("visit:", "pad:"))]:
                self.engine.overlays.pop(k, None)      # nothing timed may spoil the capture
            self.engine.set_scene(Scene.from_dict({"layers": [{"effect": "mapcode",
                                                               "params": {"level": max(0.05, min(1.0, float(level)))}}]}))
            self.playing = {"kind": "event", "name": "Camera mapping pattern"}
            self._live_on_gen += 1                     # a lights-on of its own
        self.engine.set_live(True, release=True, force=True)     # every box must show the pattern
        return {"on": MAP_ON, "off": MAP_OFF, "slot": MAP_SLOT, "bits": MAP_BITS, "cycle": map_cycle(),
                "n": self.engine.layout.n}

    def map_stop(self):
        with self.lock:
            st, self.map_state = self.map_state, None
            if not st:
                return
            back = self._back_look(st.get("look"), st.get("playing")) if st["scene"] else None
            self.engine.master["speed"] = self._enter_look(back) if back else 1.0
            if back is None:
                self.look = None
            self.engine.blackout = st["blackout"]
            self.engine.set_scene(Scene.from_dict(st["scene"], self.user_palettes) if st["scene"] else None)
            self.playing = st["playing"]
            if not st["live"]:
                self.engine.set_live(False, release=True)

    def map_apply(self, points: list, target: str = "all", section: dict | None = None) -> dict:
        """section {"mac", "from", "to"} (physical bulbs, inclusive): re-map just a re-hung
        part of one run; the rest of the house anchors it and keeps its shape."""
        L = self.engine.layout
        only = None if target in ("all", "", None) else L.indices(target)
        moved = None
        if section:
            only, moved = section_indices(L, str(section["mac"]), int(section["from"]), int(section["to"]))
        measured = shows.fit_mapping(L, points, only, moved=moved)
        geo = shows.merged_geometry(L, measured)
        with self.cfg.lock:
            Controller._undo_reset(self.cfg)                        # undo steps back this apply only
            marks = {m: json.dumps(d["rehung"]) for m, d in self.cfg.devices.items() if "rehung" in d}
            for mac, knots in geo.items():
                d = self.cfg.devices[mac]
                r = L.run(mac)
                seen = streetmap.ranges_of(sorted(p.local for p in r.pixels if p.i in measured)) if r else []
                d["camera_mapped_prev"] = d.get("camera_mapped")
                was = streetmap.camera_ranges(d, r)
                d["camera_mapped"] = streetmap.merge_ranges(was + seen)    # what the camera has seen, for Map from the street
                d["geometry_prev"] = d.get("geometry", [])
                d["geometry"] = knots
                if d.pop("geometry_guess", None):          # measured now, not a placeholder
                    d["geometry_guess_prev"] = True
            clear_rehung(self.cfg, L, measured)     # re-hung sections the camera has now seen
            for m, was in marks.items():            # undo brings back the marks this cleared
                d = self.cfg.devices[m]
                if json.dumps(d.get("rehung")) != was:
                    d["rehung_prev"] = json.loads(was)
            self.cfg.save()
        self.build_engine()
        return {"mapped": len(measured), "runs": [self.cfg.devices[m].get("name") for m in geo]}

    @staticmethod
    def _undo_reset(cfg):
        """Forget the previous map's undo (call with cfg.lock held): one Undo steps back
        the last map, camera or street."""
        for d in cfg.devices.values():
            for k in ("geometry_prev", "rehung_prev", "aspect_prev", "camera_mapped_prev", "geometry_guess_prev"):
                d.pop(k, None)
        sm = cfg.data.get(streetmap.KEY)
        if isinstance(sm, dict):
            sm.pop("undo", None)

    def map_undo(self) -> int:
        """Undo last (camera or street map): the shapes, re-hung marks, zigzag row gap,
        camera record and zone edges the last map changed."""
        n = 0
        with self.cfg.lock:
            for d in self.cfg.devices.values():
                if "geometry_prev" in d:
                    d["geometry"], n = d.pop("geometry_prev"), n + 1
                    if d.pop("geometry_guess_prev", None):
                        d["geometry_guess"] = True
                if "rehung_prev" in d:
                    d["rehung"] = d.pop("rehung_prev")
                if "aspect_prev" in d:
                    a = d.pop("aspect_prev")
                    if a is None:
                        d.pop("aspect", None)
                    else:
                        d["aspect"] = a
                    n = n or 1
                if "camera_mapped_prev" in d:
                    c = d.pop("camera_mapped_prev")
                    if c is None:
                        d.pop("camera_mapped", None)
                    else:
                        d["camera_mapped"] = c
            sm = self.cfg.data.get(streetmap.KEY)
            u = sm.pop("undo", None) if isinstance(sm, dict) else None
            if isinstance(u, dict):
                if isinstance(u.get("zones"), list):            # (an undo saved before zone_moves)
                    self.cfg.data["zones"] = u["zones"]
                for mv in u.get("zone_moves") or []:            # only the edges the map moved, if still there
                    z = next((z for z in self.cfg.data.get("zones") or []
                              if isinstance(z, dict) and z.get("name") == mv.get("zone")), None)
                    parts = z.get("parts") if z else None
                    i = mv.get("part")
                    if isinstance(parts, list) and isinstance(i, int) and i < len(parts) and \
                            isinstance(parts[i], dict) and parts[i].get(mv.get("edge")) == mv.get("new"):
                        parts[i][mv["edge"]] = mv["old"]
                if isinstance(u.get("applied"), dict):
                    sm["applied"] = u["applied"]
                n = n or 1
            self.cfg.save()
        self.build_engine()
        return n

    # ------------------------------------------------- map from the street
    def street_view(self) -> dict:
        """More -> Map from the street: landmarks, marks, measurements, photos, how good the
        map is and a before / after drawing (see streetmap.py)."""
        L = self.engine.layout
        with self.cfg.lock:
            streetmap.landmarks(self.cfg, L)            # the run's corners are frozen on first look
            snap = streetmap.Snapshot(self.cfg)
        key = (snap.key, id(L))
        cached = getattr(self, "_street_cache", None)
        if cached and cached[0] == key:
            v = dict(cached[1])
        else:                                           # worked out on a copy, outside the lock
            v = streetmap.view(snap, L)
            self._street_cache = (key, v)
            v = dict(v)
        w = self.bulbcheck.view()
        v["walk"] = w if w and w.get("purpose") == "street" else None
        v["busy"] = (self.bulbcheck.what() if self.bulbcheck.active and not v["walk"] else
                     "The colour order test" if self.colourtest.active else None)
        return v

    def _street_lit(self, mac: str) -> list[int]:
        m = streetmap.state(self.cfg)["marks"].get(mac) or {}
        return sorted(int(b) for b in m.values())

    def street_walk(self, action: str, mac: str | None = None, at=None, by=None) -> dict | None:
        """The marker: start on a run (at a bulb), step it, go to a bulb, stop."""
        bc = self.bulbcheck
        if action == "stop":
            if bc.active and (bc.st or {}).get("purpose") == "street":
                bc.stop("done")
            return None
        if action == "start":
            if not mac:
                raise ValueError("pick a run")
            with self.cfg.lock:
                lit = self._street_lit(mac)
            return bc.start(str(mac), "find", at=at, purpose="street", lit=lit)
        if not bc.active or (bc.st or {}).get("purpose") != "street":
            raise ValueError("the marker isn't on (it goes off by itself after a few minutes without a tap)")
        if action == "step":
            return bc.act("step", by=int(by or 1))
        if action == "goto":
            return bc.act("goto", at=int(at or 0))
        raise ValueError(f"unknown step {action!r}")

    def street_mark(self, landmark: str, bulb=None, clear: bool = False) -> dict:
        """Mark a landmark at a bulb (default: the bulb the marker is on), or clear it."""
        L = self.engine.layout
        st = self.bulbcheck.st if self.bulbcheck.active else None
        if bulb is None and not clear:
            v = self.bulbcheck.view()
            if not v or v.get("purpose") != "street" or v.get("bulb") is None:
                raise ValueError("light a bulb with the marker first, or type its number")
            if str(landmark).split("#")[0] != v["mac"]:
                raise ValueError("that landmark is on another run: walk that run")
            bulb = v["bulb"]
        with self.cfg.lock:
            lm = streetmap.set_mark(self.cfg, L, str(landmark), None if clear else int(bulb))
            if st is not None and st.get("purpose") == "street" and st.get("mac") == lm["mac"]:
                st["lit"] = self._street_lit(lm["mac"])
                st["touched"] = self.bulbcheck.clock()
        return {"landmark": lm["id"], "name": lm["name"], "bulb": None if clear else int(bulb)}

    def street_measures(self, values: dict) -> list[str]:
        with self.cfg.lock:
            return streetmap.set_measures(self.cfg, self.engine.layout, values)

    def street_photo(self, pid: str, w: int, h: int, taps) -> dict | None:
        with self.cfg.lock:
            return streetmap.set_photo(self.cfg, pid, w, h, taps, self.engine.layout)

    def street_reset(self, what: str = "marks") -> None:
        """Clear the marks (and with "all" the tape and photos too); "drawing" starts the
        landmarks over from the house's current shape."""
        with self.cfg.lock:
            sm = streetmap.state(self.cfg)
            if what in ("marks", "all", "drawing"):
                sm["marks"], sm["cleared"] = {}, {}
            if what == "all":
                sm["measures"], sm["photos"] = {}, []
            if what == "drawing":
                sm["outline"], sm["applied"] = {}, {}
            self.cfg.save()
        st = self.bulbcheck.st
        if st is not None and st.get("purpose") == "street":
            st["lit"] = []

    def street_apply(self, zones: bool = True) -> dict:
        """'Use this map': write the fitted shapes (and the zigzag's row gap, and zone edges
        that follow a moved landmark). Undo last steps back."""
        L = self.engine.layout
        with self.cfg.lock:
            f = streetmap.fit(self.cfg, L)
            if not any(f["used"][k] for k in ("marks", "measures", "taps")):
                raise ValueError("mark a landmark, add a measurement or tap a photo first")
            p = streetmap.plan(self.cfg, L, f)
            Controller._undo_reset(self.cfg)
            sm = streetmap.state(self.cfg)
            undo = {}
            for mac, knots in p["geometry"].items():
                d = self.cfg.devices[mac]
                r = L.run(mac)
                cr = streetmap.camera_ranges(d, r)
                if cr and "camera_mapped" not in d:             # keep the record: the shape gets sparse
                    d["camera_mapped_prev"] = None
                    d["camera_mapped"] = cr
                d["geometry_prev"] = d.get("geometry", [])
                d["geometry"] = knots
                if d.pop("geometry_guess", None):
                    d["geometry_guess_prev"] = True
            a = p["aspect"]
            if a and a["mac"] in self.cfg.devices and a["new"] != a["old"]:
                d = self.cfg.devices[a["mac"]]
                d["aspect_prev"] = d.get("aspect")
                d["aspect"] = a["new"]
            moved, done = [], []
            if zones and p["zones"]:
                for mv in p["zones"]:
                    z = next((z for z in self.cfg.data.get("zones") or []
                              if isinstance(z, dict) and z.get("name") == mv["zone"]), None)
                    parts = z.get("parts") if z else None
                    pt = parts[mv["part"]] if isinstance(parts, list) and mv["part"] < len(parts) else None
                    if isinstance(pt, dict) and pt.get(mv["edge"], -1) == mv["old"]:
                        pt[mv["edge"]] = mv["new"]
                        done.append(mv)
                        if mv["zone"] not in moved:
                            moved.append(mv["zone"])
            undo["zone_moves"] = done                    # Undo puts back only these edges
            undo["applied"] = dict(sm["applied"])
            for lid, b in f["bulbs"].items():           # where every corner sits now (zone edges follow them)
                sm["applied"][lid] = b
            sm["undo"] = undo
            self.cfg.save()
        self.build_engine()
        log.info("street map applied: %s", ", ".join(L.run(m).name for m in p["geometry"]) or "no shape changes")
        return {"runs": [L.run(m).name for m in p["geometry"]], "zones": moved,
                "aspect": a["new"] if a and a["new"] != a["old"] else None}

    # ------------------------------------------------------------ WLED
    def add_wled(self, address: str, name: str = "") -> dict:
        """Add a WLED controller by IP (optionally ip:port for its web UI). Its bulb count
        and name come from WLED's own JSON API."""
        host, _, port = address.strip().partition(":")
        import ipaddress
        ipaddress.ip_address(host)                       # must be an IP address
        url = f"http://{host}:{int(port or 80)}/json/info"
        try:
            info = live.fetch_json(url, timeout=4)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"couldn't reach WLED at {address}: {e}") from None
        count = int((info.get("leds") or {}).get("count") or 0)
        if count <= 0:
            raise ValueError("that doesn't look like a WLED controller (no LED count)")
        dev_id = "wled:" + (info.get("mac") or host)
        with self.cfg.lock:
            d = self.cfg.devices.setdefault(dev_id, {})
            d.update({"kind": "wled", "ip": host, "pixel_count": count, "sku": "WLED",
                      "name": name or d.get("name") or info.get("name") or "WLED",
                      "order": d.get("order", len(self.cfg.devices)), "firmware": {"wled": info.get("ver", "")}})
            for k, v in (("hidden", []), ("geometry", []), ("landmarks", []), ("diag", {})):
                d.setdefault(k, v)
            self.cfg.save()
        self.build_engine()
        return {"id": dev_id, "name": d["name"], "count": count}

    # ------------------------------------------------- the fourth run (add a run)
    def fourth_state(self) -> dict:
        """More -> Fourth run: the boxes not in the show yet, where a run can go, the
        zones it can join, and the cloud fallback (never the key itself)."""
        L = self.engine.layout
        zones = [z.get("name") for z in self.cfg.data.get("zones") or [] if isinstance(z, dict) and z.get("name")]
        return {"boxes": addrun.candidates(self.cfg, L), "locations": addrun.locations(),
                "zones": zones, "suggest": {k: addrun.suggest_zone(zones, k) for k in addrun.LOCATIONS},
                "runs": [{"id": r.mac, "name": r.name} for r in L.runs if not self.cfg.devices[r.mac].get("added_run")],
                "suggest_follow": {k: addrun.suggest_follow(L, zones, k) for k in addrun.LOCATIONS},
                "tip": self._tip_info(L), "cloud": self.cloud_state()}

    def _tip_info(self, L) -> dict:
        """For "Top of the Peak": the zigzag it would continue and the zones it would join
        (as they are now, without any Tip), and the default rows."""
        base = L
        added = [r.mac for r in L.runs if r.extends]
        if added:
            from .layout import Layout
            base = Layout(addrun.copy_runs(L, set(added)))
        host = addrun.zigzag_host(base)
        zones = [z for z in self.cfg.data.get("zones") or [] if isinstance(z, dict) and z.get("name")]
        clean = [dict(z, parts=[pt for pt in z.get("parts") or [] if not (isinstance(pt, dict) and pt.get("run") in
                 {self.cfg.devices.get(m, {}).get("name") for m in added} | set(added))]) for z in zones]
        return {"host": host.name if host else None, "zones": addrun.gable_zones(clean, host) if host else [],
                "rows": list(addrun.TIP_ROWS), "visible": addrun.TIP_VISIBLE}

    def cloud_state(self) -> dict:
        st = {"key_set": self.cloud_key.present, "key": self.cloud_key.masked()}
        if self.cloud_out is not None:
            st.update(self.cloud_out.status())
        return st

    def cloud_set_key(self, key: str) -> dict:
        self.cloud_key.set(key)
        if self.cloud_out is not None:
            self.cloud_out.key_changed()
        return self.cloud_state()

    def cloud_clear_key(self) -> dict:
        self.cloud_key.clear()
        return self.cloud_state()

    def cloud_devices(self) -> list[dict]:
        """Your Govee account's lights (one cloud request), each matched to a box here."""
        devs = self.cloud_api.devices()
        for d in devs:
            d["matches"] = d["device"] if d["device"] in self.cfg.devices else None
        return devs

    def cloud_check(self, mac: str) -> dict | None:
        """The cloud part of "Is it answering now?" (only with a key saved)."""
        if not self.cloud_key.present:
            return None
        d = self.cfg.device(mac)
        c = d.get("cloud") or {}
        sku, dev = c.get("sku"), c.get("device")
        try:
            if not dev:
                hit = next((x for x in self.cloud_api.devices() if x["device"] == mac), None)
                if not hit:
                    return {"step": "Govee cloud", "ok": False,
                            "say": "not found in your Govee account under this box's id (pick it by name when adding)"}
                sku, dev = hit["sku"], hit["device"]
            st = self.cloud_api.state(sku, dev)
        except CloudError as e:
            return {"step": "Govee cloud", "ok": False, "say": str(e)}
        on = st.get("online")
        return {"step": "Govee cloud", "ok": bool(on) if on is not None else None,
                "say": "online in your Govee account" if on else
                "Govee says it is offline" if on is False else "found in your Govee account"}

    def answer_check(self, mac: str) -> dict:
        return addrun.answer_check(self, mac)

    def add_run(self, b: dict) -> dict:
        res = addrun.add_run(self.cfg, self.engine.layout, str(b["mac"]), b.get("count"), str(b.get("where", "")),
                             str(b.get("name") or ""), b.get("join") or None, str(b.get("output") or "lan"),
                             b.get("cloud") if isinstance(b.get("cloud"), dict) else None,
                             str(b["follows"]) if b.get("follows") else None,
                             visible=b.get("visible"), flip=bool(b.get("flip")), rows=b.get("rows"))
        self.build_engine()
        return res

    def run_to_peak_top(self, mac: str) -> dict:
        """Fourth run card: "Make it the top of the Peak" for a run added as "Somewhere else"."""
        res = addrun.to_peak_top(self.cfg, self.engine.layout, mac)
        self.build_engine()
        return res

    def run_house_shape(self, mac: str) -> dict:
        """Fourth run card: put an unplaced run back where the house layout file has it."""
        res = addrun.use_house_shape(self.cfg, mac)
        self.build_engine()
        return res

    def remove_run(self, mac: str) -> str:
        nm = addrun.remove_run(self.cfg, mac)
        self.build_engine()
        addrun.release(self, mac)
        return nm

    def blink_run(self, mac: str) -> str:
        """Blink one run (and nothing else) so the owner can see which it is."""
        e = self.engine
        r = e.layout.run(mac)
        d = self.cfg.device(mac)
        if self.cloud_out is not None and r and (d.get("cloud") or {}).get("enabled"):
            self.cloud_out.blink(mac)
            return "flashing white through the Govee cloud (give it a few seconds)"
        if r and e.takeover is not None:
            raise ValueError("The bulb check is using the lights. Finish it first.")
        if e.live and r:
            now = time.time()
            e.overlays["pad:blink"] = (Scene.from_dict({"layers": [{"effect": "solid", "target": r.name,
                                                                    "params": {"color": "#ffffff"},
                                                                    "fx": [{"type": "strobe", "params": {"rate": 2, "duty": 0.5}}]}]}),
                                       "add", 1.0, now + 4, now, 0)
            return "blinking white for 4 seconds"
        if not d.get("ip"):
            raise ValueError("it has no address yet")
        n = int(d.get("pixel_count") or d.get("estimated_count") or 1)

        def run():
            try:
                s = self.diag.rt(mac)
                for _ in range(4):
                    s.show([(255, 255, 255)] * n)
                    time.sleep(0.5)
                    s.show([(0, 0, 0)] * n)
                    time.sleep(0.5)
                addrun.release(self, mac)
            except (OSError, ValueError) as ex:
                log.warning("blink %s failed: %s", mac, ex)
        threading.Thread(target=run, daemon=True).start()
        return "blinking white"

    def remove_device(self, dev_id: str):
        with self.cfg.lock:
            self.cfg.devices.pop(dev_id, None)
            self.cfg.save()
        self.build_engine()

    # ------------------------------------------------------ diagnostics
    def enter_diag(self):
        self._tests_stop("diagnostics")
        if not self.diag_active:
            self.diag_active = True
            with self.lock:
                self.vqueue.clear()
                # lights on only for a colour test or a forced celebration were off
                self._diag_was_live = self.engine.live and not self._borrowed_lights()
            self.engine.set_live(False, release=False)

    def exit_diag(self):
        if self.diag_active:
            self.diag_active = False
            self.diag.release_all()
            self.build_engine()          # counts / landmarks may have changed
            if getattr(self, "_diag_was_live", False):
                self.set_live(True, manual=False)          # back to how it was before diagnostics
            self._sched_key = "unset"    # let the schedule re-apply

    def resume_schedule(self):
        self.override_until = None
        self._sched_key = "unset"

    # --------------------------------------------------------- ticking
    def _tick_loop(self):
        last_sched = last_scan = 0.0
        while not self._stop.wait(1.0):
            try:
                now = time.time()
                try:
                    self._tick_once(now)
                except Exception:  # noqa: BLE001
                    log.exception("controller tick failed")     # never let it starve the schedule
                if now - last_sched >= 10 or now < last_sched:      # (or the clock was set back)
                    last_sched = now
                    self._schedule_tick()
                if now - last_scan >= 300 or now < last_scan:
                    last_scan = now
                    self.diag.scan()          # pick up DHCP address changes
            except Exception:  # noqa: BLE001
                log.exception("controller tick failed")

    def _tick_once(self, now: float):
        """The once-a-second work (the tests drive this with a fake clock)."""
        last, self._last_tick = getattr(self, "_last_tick", None), now
        with self.lock:
            if last is not None and now < last - 5:
                self._clock_back(last - now)
            self._show_tick(now)
            if self.interrupt and now >= self.interrupt["until"]:
                self.end_interrupt()
            self._visitor_tick()
            self._dusk_tick(now)
            if self.playlist and (self.interrupt or self.map_state):
                self.playlist["next_at"] += 1.0          # hold the playlist while interrupted
            elif self.playlist and now >= self.playlist["next_at"]:
                self._advance()
            self._evolve_tick(now)
            self._match_tick(now)
            if self._pretend_bpm is not None and not self.engine.audio.pretending(self.engine.wall()):
                self._pretend_over()                     # ten minutes up, or a phone started listening
        self.bulbcheck.tick(now)
        self.colourtest.tick(now)
        self._events_tick()
        self._showtimes_tick()

    def _clock_back(self, d: float):
        """The PC's clock was set back d seconds (a time sync fixing a fast clock): the
        'in N seconds' timers move back with it, or each would wait d seconds longer (a
        celebration holding the house for an hour). Clock moments (a countdown pinned to
        midnight, a loop show's stop time) stay. Call with self.lock held."""
        log.warning("the PC clock went back %.0f s: timers follow it", d)
        for st in (self.playlist, self.evolve):
            if st and st.get("next_at"):
                st["next_at"] -= d
        if self.dusk_intro:
            self.dusk_intro["until"] -= d
        def shift_show(show):
            # a countdown cue pinned to midnight ends on the clock moment, not in N seconds
            if show.get("next_at") and not (show.get("anchor") and show.get("idx") == show.get("anchor_idx")):
                show["next_at"] -= d

        it = self.interrupt
        if it:
            show = it.get("show")
            if show:
                shift_show(show)
                it["until"] = self._show_until(show, self._show_cues(self.show_def(show["name"])))
            elif not it.get("event"):                # an event countdown or party is pinned to its moment
                it["until"] -= d
            rs = it.get("resume")
            if rs:
                rs["at"] -= d
                if isinstance(rs.get("show"), dict):  # the paused show's only copy while a celebration plays
                    shift_show(rs["show"])
        self._pending = [(at - d,) + tuple(rest) for at, *rest in self._pending]
        if self._scoreboard_at is not None:
            self._scoreboard_at -= d
        self._vhold_until -= d
        self._last_reminder -= d
        self._busy_at -= d
        for r in self.vqueue:
            if "expires" in r:
                r["expires"] -= d
        ov = self.engine.overlays
        for k, o in list(ov.items()):          # a pad hit or a visitor's sparkle: (scene, blend, op, until, start, ...)
            if len(o) > 4 and isinstance(o[3], (int, float)) and isinstance(o[4], (int, float)):
                ov[k] = o[:3] + (o[3] - d, o[4] - d) + o[5:]
        sweep = self.engine.hue_sweep
        if sweep:
            self.engine.hue_sweep = (sweep[0] - d, sweep[1])

    def _schedule_tick(self):
        sch = self.cfg.data.get("schedule", {})
        livedata.set_home(sched.location(sch))     # a location set in the app reaches the dusk sky
        now = datetime.now().astimezone()
        ev = sched.evaluate(now, sch)
        self.sched_status = ev
        self.engine.dim = float(ev.get("dim", 1.0)) if sch.get("enabled") else 1.0
        self.uploads.sweep()                       # a song's sound left half-sent for an hour: gone
        if not sch.get("enabled") or self.diag_active or self.map_state:
            self._station_sched_on = None
            return
        if self.station.on_air:
            # the radio station has the house; it hands back when it goes off air. One started
            # by hand ends when the normal schedule turns the lights off (it never runs all night)
            was, self._station_sched_on = self._station_sched_on, bool(ev.get("active"))
            if was and not self._station_sched_on and not self.station.by_window:
                self.station.end_soon("the lights' schedule turned the lights off")
            return
        self._station_sched_on = None
        if self.override_until:
            if now < self.override_until:
                return
            self.override_until = None
            self._sched_key = "unset"
        key = json.dumps(ev["program"], sort_keys=True) if ev["active"] else None
        if key == self._sched_key:
            return
        if self.interrupt is not None:
            if key is not None:
                self._visitor_hold()
                return            # let the show/celebration finish; switch programs afterwards
            owns = ((self.interrupt or {}).get("show") or {}).get("owns")
            if owns and now.timestamp() < owns + self.OWNS_AFTER or self.interrupt.get("event"):
                return            # a show or event pinned to a moment (New Year's) finishes even after lights-off
            with self.lock:
                self.interrupt = None             # lights-off time beats any show still running
        self._sched_key = key
        log.info("schedule: %s", f"on ({ev['rule']}: {ev['program']})" if key else "off")
        with self.lock:
            di, self.dusk_intro = self.dusk_intro, None
        left = self._dusk_intro_left(now, ev, sch) if key else 0.0
        if left > 0 and di and di.get("on") == ev["on"]:
            with self.lock:                       # re-applied mid-intro (e.g. a schedule save): keep the sky
                di["program"] = ev["program"]
                self.dusk_intro = di
            return
        if left > 0 and ev.get("on") == self._dusk_done:
            left = 0.0                            # this evening's intro already ran (or the owner ended it)
        try:
            if left > 0 and self._start_dusk_intro(ev["program"], left, sch, ev.get("on")):
                return
            self.run_program(ev["program"] if ev["active"] else None, manual=False)
        except (OSError, ValueError) as e:
            log.warning("schedule action failed: %s", e)

    # ------------------------------------------------------ dusk intro
    def _dusk_intro_left(self, now: datetime, ev: dict, sch: dict) -> float:
        """Seconds of the dusk intro still to play: schedule.dusk_intro_minutes from the
        moment the evening window opened, when it opens around sunset. After a restart
        mid-window only what is left of it plays."""
        try:
            mins = max(0.0, min(120.0, float(sch.get("dusk_intro_minutes") or 0)))
            if mins <= 0 or not ev.get("active") or ev.get("rule") == "morning":
                return 0.0
            on = datetime.fromisoformat(ev["on"])
            where = sched.location(sch)
            if where is None:
                return 0.0                        # no location: no sunset to start from
            _, sunset = sched.sun_times(on.date(), *where)
        except (TypeError, ValueError, KeyError):
            return 0.0
        if sunset is None or abs((on - sunset).total_seconds()) > 90 * 60:
            return 0.0                            # lights on at a fixed time far from sunset
        left = mins * 60 - (now - on).total_seconds()
        return left if 30 < left <= mins * 60 + 60 else 0.0

    def _start_dusk_intro(self, prog: dict, left: float, sch: dict, on: str | None = None) -> bool:
        params = {"clouds": 0.4, "sun_glow": 0.7, "stars": 0.12}
        where = sched.location(sch)
        if where is not None:                 # else the dusk effect uses its own best guess
            params = {"lat": max(-89.0, min(89.0, where[0])), "lon": max(-180.0, min(180.0, where[1])), **params}
        d = {"name": "Dusk intro", "layers": [{"effect": "dusk", "target": "all", "params": params}]}
        try:
            with self.lock:
                self.play_scene(d, {"kind": "dusk-intro", "name": "Dusk to night"}, fade=3.0, manual=False)
                self.dusk_intro = {"until": time.time() + left, "program": prog, "on": on}
                self._dusk_done = on
        except ValueError as e:                   # e.g. the dusk effect is missing: straight to the program
            log.warning("dusk intro failed: %s", e)
            return False
        self.set_live(True, manual=False)
        log.info("schedule: dusk intro for %.0f s, then %s", left, prog)
        return True

    def _dusk_to_program(self, fade: float = 8.0, swap_only: bool = False):
        """A manual action during the dusk intro: the scheduled program takes the intro's
        place, so whatever comes next (a show, a Live tap) returns to the program and not
        to the dusk sky. swap_only: set the program up but keep the house showing what it
        shows now (the caller is about to replace it). Call with self.lock held."""
        di = self.dusk_intro
        if not di:
            return
        self.dusk_intro = None
        shown, playing, it = self.engine.scene, self.playing, self.interrupt
        shown_look, shown_speed = self.look, float(self.engine.master.get("speed", 1.0))
        try:
            self.run_program(di["program"], manual=False, fade=fade, live=False)
        except (OSError, ValueError) as e:
            log.warning("program after the dusk intro failed: %s", e)
            return
        if it is not None:                        # something plays over the intro: it now returns to the program
            it["scene"], it["playing"], it["look"] = self.scene_dict, self.playing, self.look
            self.playing, self.look = playing, shown_look
            self.engine.set_scene(shown, 0, speed=shown_speed)
        elif swap_only:
            # The program's look is set up behind it. For a moment self.look is the program's
            # while master still holds the dusk sky's speed; the only caller (play_show) holds
            # the lock and calls start_interrupt straight after, which stores this look and
            # sets the cue's speed, so nothing sees the mismatch.
            self.engine.set_scene(shown, 0, speed=shown_speed)

    def _dusk_tick(self, now: float):
        di = self.dusk_intro
        if not di or now < di["until"]:
            return
        if self.interrupt is not None or self.map_state or self.diag_active:
            self._visitor_hold()
            return                                # let the show/celebration finish first
        self.dusk_intro = None
        try:
            self.run_program(di["program"], manual=False, fade=8.0)
        except (OSError, ValueError) as e:
            log.warning("program after the dusk intro failed: %s", e)

    # ------------------------------------------------- tonight + calendar
    def tonight(self, password_set: bool | None = None) -> dict:
        """The plan and readiness checks for the next (or current) evening. Cached state only."""
        return tonight.build(self, datetime.now().astimezone(), password_set)

    def _calendar(self) -> tuple[list[str], dict]:
        ids = [p["id"] for p in self.presets.list()]
        teams = (self.cfg.data.get("game") or {}).get("teams") or []
        return ids, calendar_builtin.build(ids, [s["name"] for s in self.shows_list()], teams,
                                           today=datetime.now().astimezone().date())

    def calendar_preview(self) -> dict:
        """What "Use the holiday calendar" would add, in date order from today."""
        ids, cal = self._calendar()
        cfg = self.cfg.data
        sch = cfg.get("schedule") or {}
        today = datetime.now().astimezone().date()
        names = tonight.Names({p["id"]: p["name"] for p in self.presets.list()},
                              {**(cfg.get("playlists") or {}), **cal["playlists"]})
        rules = []
        # only the rule that wins today is "now" (first match wins; a later overlapping one doesn't apply)
        win = next((k for k, r in enumerate(cal["rules"]) if "program" in r and sched.rule_matches(r, today)), None)
        for k, r in enumerate(cal["rules"]):
            rng = calendar_builtin.next_range(r, today)
            rules.append({"name": r["name"], "from": r["from"], "to": r["to"], "days": r.get("days"),
                          "dates": calendar_builtin.fmt_range(rng, r.get("days")),
                          "start": rng[0].isoformat() if rng else "", "now": k == win,
                          "program": r["program"], "program_name": names.program(r["program"]),
                          "program_detail": names.program_detail(r["program"]),
                          "about": cal["notes"].get(r["name"], ""), "off_time": r.get("off_time"), "priority": k})
        rules.sort(key=lambda x: (x["start"] or "9999", x["priority"]))
        merged, _, fitted = calendar_builtin.merge(cal, sch, cfg.get("playlists") or {}, [], ids)
        sts = []
        for spec, st in zip(cal["showtimes"], fitted):     # the times "Add" will install (moved after lights-on)
            about = cal["notes"].get("show:" + st["show"], "")
            when = tonight.fmt_time(datetime.combine(today, sched._hm(st["from"])))
            if st["from"] != spec["from"]:
                was = tonight.fmt_time(datetime.combine(today, sched._hm(spec["from"])))
                about = (about.replace(was, when) + f" (moved from {was}: your lights come on after it)").strip()
            if st.get("date"):
                dates = calendar_builtin.fmt_range(calendar_builtin.next_range(
                    {"from": st["date"], "to": st["date"]}, today))
            elif st.get("dates") or st.get("season"):
                dates = calendar_builtin.fmt_dates(calendar_builtin.season_dates(st["season"], today)
                                                   if st.get("season") else st["dates"], today)
                if st.get("from") != st.get("to"):
                    when += "–" + tonight.fmt_time(datetime.combine(today, sched._hm(st["to"])))
            else:
                dates = "every day"
            sts.append({"show": st["show"], "date": st.get("date", ""), "time": when, "dates": dates,
                        "about": about, "forced": not st.get("only_when_on", True)})
        return {"rules": rules, "showtimes": sts, "skipped": cal["skipped"],
                "playlists": {n: names.program_detail({"playlist": n}) for n in cal["playlists"]},
                "shadows": calendar_builtin.shadows(sch, cal, today),
                "installed": calendar_builtin.installed(sch), "schedule_enabled": bool(sch.get("enabled")),
                "default": names.program(sch.get("default")), "default_after": names.program(merged.get("default")),
                "default_changes": merged.get("default") != sch.get("default")}

    def calendar_apply(self, disable=None, enable: bool = False) -> dict:
        """Merge the calendar into the schedule (replacing an earlier copy of it)."""
        from .app_server import validate_schedule, validate_showtimes
        ids, cal = self._calendar()
        disable = [int(k) for k in (disable or []) if isinstance(k, (int, float)) and not isinstance(k, bool)]
        with self.cfg.lock:
            d = self.cfg.data
            sch, pls, sts = calendar_builtin.merge(cal, d.get("schedule") or {}, d.get("playlists") or {},
                                                  d.get("showtimes") or [], ids, disable)
            if enable:
                sch["enabled"] = True
            validate_schedule(sch)
            validate_showtimes(sts)
            d["schedule"], d["playlists"], d["showtimes"] = sch, pls, sts
            self.cfg.save()
        self.resume_schedule()
        log.info("holiday calendar: %d rules, %d showtimes, %d skipped", len(cal["rules"]),
                 len(cal["showtimes"]), len(cal["skipped"]))
        return {"rules": len(cal["rules"]), "showtimes": len(cal["showtimes"]), "playlists": len(cal["playlists"]),
                "skipped": cal["skipped"]}

    def calendar_remove(self) -> dict:
        """Take the calendar out again; rules it switched off come back on."""
        with self.cfg.lock:
            d = self.cfg.data
            sch, pls, sts = calendar_builtin.strip(d.get("schedule") or {}, d.get("playlists") or {},
                                                   d.get("showtimes") or [])
            back = calendar_builtin.reenable(sch)
            d["schedule"], d["playlists"], d["showtimes"] = sch, pls, sts
            self.cfg.save()
        self.resume_schedule()
        return {"reenabled": back}

    # ---------------------------------------------------------- status
    def strobe_safe(self) -> int:
        """"Make it safe": take the fast-strobe override off the look on the house, now (the
        saved look keeps its own setting). Returns how many strobe layers changed."""
        with self.lock:
            n = _strobe.make_safe_live(_strobe.on_the_house(self.engine))   # the look, a cue on a part, a fade, overlays
            if self.scene_dict:
                self.scene_dict = _strobe.make_safe(self.scene_dict)
        return n

    def status(self) -> dict:
        e = self.engine
        cost = self.scene_cost(measure=False)
        sch = self.cfg.data.get("schedule", {})
        it, evs, health, di = self.interrupt, self.evolve, dict(self.health), self.dusk_intro
        pl = None
        if self.playlist:
            pl = {"name": self.playlist["name"], "next_in": max(0, round(self.playlist["next_at"] - time.time()))}
        return {
            "live": e.live, "phone_only": self.phone_only and not e.live,
            "version": getattr(self, "version", ""), "started": round(self.started),
            "playing": self.playing, "playlist": pl, "diag_active": self.diag_active,
            "fps": e.fps, "gamma": e.gamma, "brightness": e.brightness, "stats": e.stats,
            "governor": e.governor.state(e.fps),
            "scene_cost": cost,                    # how heavy the look playing is (scene_cost)
            "audio_offset_ms": round(e.audio.offset * 1000),
            "master": e.master, "blackout": e.blackout, "dither": e.dither,
            "look": self.look_view(),
            "evolve": ({"next_in": max(0, round(evs["next_at"] - time.time())), "step": evs["step"]} if evs else None),
            "interrupt": ({"label": it.get("label"), "left": max(0, round(it["until"] - time.time()))} if it else None),
            "mapping": bool(self.map_state), "weather": self.weather, "overlays": list(e.overlays),
            "bulb_check": self.bulbcheck.view(),
            "colour_test": self.colourtest.view(),
            "games": self.games, "dim": round(e.dim, 2), "dim_try": self.dim_try_view(),
            "match": ({"color": (self.match_state or {}).get("color")} if self.match_state else None),
            "show": ((it or {}).get("show") or {}).get("name"),
            "dusk_intro": ({"left": max(0, round(di["until"] - time.time())), "then": di["program"]} if di else None),
            "visitor_queue": len(self.vqueue),
            "remote_url": self.cfg.data.get("server", {}).get("remote_url", ""),
            "station": self.station.brief(),
            "music": round((e.audio.snapshot(e.wall()) or {}).get("presence", 0.0), 2),
            "pretend": e.audio.pretending(e.wall()),
            "timeline": self.timeline(),           # where the playing scene's timeline is (Create -> When)
            "look_music": self._look_hears_music(),
            "strobe_fast": bool(_strobe.fast_layers(_strobe.on_the_house(e), _strobe.house_bpm(e))),   # an overridden fast strobe is on the house
            "health": {self.cfg.devices.get(m, {}).get("name", m): {
                "ok": h["miss"] == 0, "reasserts_15min": len([t for t in h["reasserts"] if time.time() - t < 900]),
                "paused": h["paused"]} for m, h in health.items()},
            "schedule": {"enabled": bool(sch.get("enabled")), **self.sched_status,
                         "override_until": self.override_until.isoformat(timespec="minutes") if self.override_until else None},
            "runs": [{"name": r.name, "mac": r.mac, "count": r.count, "visible": len(r.pixels), "trim": r.trim,
                      "cal": calibrate.read(self.cfg.devices.get(r.mac, {})),
                      "kind": self.cfg.devices.get(r.mac, {}).get("kind", "govee"),
                      "cloud": bool((self.cfg.devices.get(r.mac, {}).get("cloud") or {}).get("enabled")),
                      "added": bool(self.cfg.devices.get(r.mac, {}).get("added_run")),
                      "color_order": colororder.of(self.cfg.devices.get(r.mac)),
                      "ip": self.cfg.devices[r.mac].get("ip")} for r in e.layout.runs],
            "devices_without_count": [d.get("name") for d in self.cfg.devices.values() if not d.get("pixel_count")],
            "cloud": self.cloud_state() if self.cloud_out is not None else None,
            "output": self.output_health(),
        }

    # --------------------------------------------------- output health
    def output_health(self) -> dict:
        """More -> Output health (and /api/status "output"): the frame pacing for the whole
        house and one plain-words verdict per box (outhealth.py)."""
        e = self.engine
        oh = self.outhealth
        # Status checks count while they are recent: at least 10 minutes, or three heal
        # intervals if it was set slower (an old miss must not keep a box red forever).
        oh.poll_window_s = max(outhealth.POLL_WINDOW_S, 3 * float(self.ecfg.get("heal_interval", 20.0) or 20.0))
        gov = e.governor.state(e.fps)
        pace = oh.pacing()
        lvl, say = outhealth.pacing_verdict(pace, e.fps, gov, e.live)
        now = time.time()
        boxes = []
        for r in e.layout.runs:
            d = self.cfg.devices.get(r.mac, {})
            kind = "cloud" if (d.get("cloud") or {}).get("enabled") else d.get("kind", "govee")
            h = self.health.get(r.mac) or {}
            re15 = len([t for t in h.get("reasserts", []) if now - t < 900])
            b = oh.box(r.mac)
            blvl, bsay = outhealth.verdict(r.name, b, e.live, re15, bool(h.get("paused")), kind)
            boxes.append({"name": r.name, "kind": kind, "level": blvl, "say": bsay, "reasserts_15min": re15,
                          "sku": d.get("sku") or "", "ip": outhealth.mask_ip(d.get("ip")), **b})
        return {"live": e.live, "pacing": {**pace, "level": lvl, "say": say},
                "fps": gov["fps"], "configured_fps": gov["configured_fps"], "slowed": gov["slowed"],
                "reason": gov["reason"], "cost_ms": gov["cost_ms"], "budget_ms": gov["budget_ms"],
                "checks": bool(self.ecfg.get("self_heal", True)), "boxes": boxes}

    def report(self) -> str:
        """The Diagnostics report (More -> Output health -> Copy diagnostics report): plain
        text to paste into a message or a bug report. Nothing private: IPs and MACs are cut
        to their last part, no location, password, API key or remote address."""
        import platform
        e = self.engine
        o = self.output_health()
        lines = [f"Lights diagnostics report, {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                 f"App update {getattr(self, 'version', '') or 'unknown'}, up {outhealth.fmt_secs(time.time() - self.started)}; "
                 f"{platform.system() or 'unknown system'} {platform.machine()}, Python {platform.python_version()}"]
        p = self.playing or {}
        lines.append(f"Lights: {'live' if e.live else 'off (preview only)'}; playing: "
                     f"{p.get('name') or 'nothing'}{' (' + p['kind'] + ')' if p.get('kind') else ''}"
                     f"{'; BLACKOUT on' if e.blackout else ''}{'; diagnostics open' if self.diag_active else ''}"
                     f"{'; camera mapping running' if self.map_state else ''}")
        lines.append(f"Frame rate: {o['fps']:g} fps (set {o['configured_fps']:g}; automatic slow-down "
                     f"{'on' if e.governor.enabled else 'off'}); a frame takes {o['cost_ms']} ms of {o['budget_ms']} ms"
                     + (f"; slowed: {o['reason']}" if o["slowed"] else ""))
        lines.append(f"Output: gamma {e.gamma:g}, brightness {round(e.brightness * 100)}%, late-night dim "
                     f"{round(e.dim * 100)}%, smooth dim fades {'on' if e.dither else 'off'}, self-healing "
                     f"{'on' if self.ecfg.get('self_heal', True) else 'off'}, periodic re-enable "
                     + (f"every {self.ecfg.get('reenable_min'):g} min" if self.ecfg.get('reenable_min') else "off"))
        pc = o["pacing"]
        lines.append(f"Pacing: {pc['say']}" + (f" ({pc['rounds']} frames in the last minute, {pc['late']} late)"
                                                if pc.get("interval_ms") is not None else ""))
        lines.append("")
        lines.append("Boxes:")
        for b in o["boxes"]:
            lines.append(f"  [{b['level']}] {b['say']}")
            det = [f"{b['kind']}{' ' + b['sku'] if b['sku'] else ''}", f"IP {b['ip']}"]
            if b["kind"] != "cloud":
                det.append(f"last minute: {b['sent']} frames sent, {b['skipped']} unchanged, {b['errors']} errors"
                           + (f", {b['rejected']} refused" if b["rejected"] else ""))
            if b["polls"]:
                det.append(f"status checks: {b['answered']}/{b['polls']} answered"
                           + (f", {b['latency_ms']} ms average, {b['latency_max_ms']} ms slowest" if b["latency_ms"] is not None else ""))
            if b["signal"] is not None:
                det.append(f"Wi-Fi {b['signal']} dBm")
            det.append(f"re-taken {b['reasserts_15min']}x in 15 min")
            if b["last_error"]:
                det.append(f"last error: {b['last_error']}")
            if b.get("last_reject"):
                det.append(f"last refused frame: {b['last_reject']}")
            lines.append("      " + "; ".join(det))
        lines.append("")
        lines.append("Runs (bulbs lit / on the box, broken marks, colour order, calibration):")
        for r in e.layout.runs:
            d = self.cfg.devices.get(r.mac, {})
            c = calibrate.read(d)
            dead = len(getattr(r, "dead", ()) or ())
            lines.append(f"  {r.name} ({outhealth.mask_mac(r.mac)}): {len(r.pixels)}/{r.count} bulbs"
                         f"{f', {dead} marked broken' if dead else ''}; colour order {colororder.label(colororder.of(d))}; "
                         + calibrate.describe(c))
        if self.cfg.devices and any(not d.get("pixel_count") for d in self.cfg.devices.values()):
            lines.append("  Not in the show (no bulb count): " + ", ".join(
                str(d.get("name") or outhealth.mask_mac(m)) for m, d in self.cfg.devices.items() if not d.get("pixel_count")))
        return "\n".join(lines) + "\n"

    def layout_info(self) -> dict:
        L = self.engine.layout
        return {"runs": [r.name for r in L.runs], "targets": L.target_names(), "zones": L.zones,
                "runs_idx": {r.name: [p.i for p in r.pixels] for r in L.runs},
                # the bulbs the engine really lights for each target (the Peak's include the
                # Tip that continues it), so the Create screen highlights exactly those
                "target_idx": {n: L.layer_indices(n) for n in L.target_names()},
                "extends": {r.name: [e.name for e in L.extensions(r)] for r in L.runs if L.extensions(r)},
                "pixels": [[round(p.x, 2), round(p.y, 2), L.runs.index(L.run(p.mac))] for p in L.pixels],
                # what the preview draws: every bulb, an unmapped run's line below the house too
                "bounds": [min([p.x for p in L.pixels] or [L.minx]), min([p.y for p in L.pixels] or [L.miny]),
                           max([p.x for p in L.pixels] or [L.maxx]), max([p.y for p in L.pixels] or [L.maxy])]}

    def frame_hex(self) -> str:
        return "".join(f"{int(c[0] * 255 + .5):02x}{int(c[1] * 255 + .5):02x}{int(c[2] * 255 + .5):02x}"
                       for c in getattr(self.engine, "preview_colors", None) or self.engine.last_colors)

    def shutdown(self):
        self._stop.set()
        try:
            self.station.shutdown()                 # the sound card let go
        except Exception:                           # noqa: BLE001
            log.exception("station shutdown failed")
        self._tile_worker.close()                 # the preview-tile helper process goes too
        try:
            self.engine.stop(release=True)
        finally:
            self.diag.release_all()
            if self.cloud_out is not None:
                self.cloud_out.close()              # sends the cloud run's power-off
