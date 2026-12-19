"""Creator app server: python -m goveelights (or start.bat)."""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .auth import COOKIE, Auth
from .color import hex_to_rgb
from .config import Config, make_private
from .controller import Controller, PresetStore, migrate_presets
from .diag_server import Server, build_report, lan_ips
from .effects import EFFECTS, GROUP_ORDER
from .fx import FX
from .modulation import SHAPES, SOURCES
from .palettes import BUILTIN, all_palettes, categories
from .scene import BLEND_INFO, BLENDS
from .team_colours import team_palettes
from . import addrun, calendar_builtin, colororder, effect_blurbs
from .cloud import CloudError
from . import firstrun
from . import tonight
from . import schedule as sched
from . import station as station_mod
from . import shows_builtin
from . import winconsole

log = logging.getLogger("goveelights")
WEB = Path(__file__).resolve().parent / "web"


CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
PUBLIC = {"/login", "/api/login", "/api/auth"}

# The installable-app files (manifest + icons): served to anyone, with no login, because they
# hold nothing private (a name, two colours and a picture of a house) and the phone fetches
# them on its own, sometimes without the session cookie. They are cached for a while; the
# pages and every /api reply stay no-store, so an installed app never shows a stale screen.
STATIC = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json", 3600),
    "/icons/icon.svg": ("icons/icon.svg", "image/svg+xml", 604800),
    "/icons/icon-192.png": ("icons/icon-192.png", "image/png", 604800),
    "/icons/icon-512.png": ("icons/icon-512.png", "image/png", 604800),
    "/icons/apple-touch-icon.png": ("icons/apple-touch-icon.png", "image/png", 604800),
    "/apple-touch-icon.png": ("icons/apple-touch-icon.png", "image/png", 604800),   # iOS asks here too
    "/apple-touch-icon-precomposed.png": ("icons/apple-touch-icon.png", "image/png", 604800),
    "/favicon.ico": ("icons/icon-192.png", "image/png", 604800),        # browsers ask without a link
}
REMOTE_GUIDE = Path(__file__).resolve().parent.parent / "REMOTE.md"
STATION_GUIDE = Path(__file__).resolve().parent.parent / "docs" / "FM_STATION.md"
FM_GUIDE = STATION_GUIDE

# The app's pages and its larger, unchanging-between-visits replies (the effect list, the
# layout, presets, preview tiles) go out gzipped and with an ETag, marked "private,
# no-cache": the phone keeps a copy but asks every time, and the answer is a tiny "not
# modified" when nothing changed. So a repeat open is a few kB instead of most of a MB, and
# the page is never stale (an app.html edit changes its ETag: mtime and size).
SONG_LIMIT = 8_500_000                   # POST /api/song: a song map (audio.SONG_MAX_BYTES, as sent)
STREAM_FPS = 20.0                        # the phone's live preview: at most this many frames a second
REVALIDATE = "private, no-cache"
GZIP_MIN = 1024                         # smaller replies aren't worth compressing
_TEXT = ("text/", "application/json", "application/manifest+json", "image/svg+xml")
_PAGES: dict = {}                        # path -> ((mtime_ns, size), (body, gzipped, etag))


_HEX: dict = {}                          # one hex string per engine frame, shared by every open stream


def _frame_hex(ctl_engine) -> str:
    """The engine's preview colours as hex, worked out once per frame however many phones watch."""
    e = ctl_engine
    seq = getattr(e, "frame_seq", None)
    hit = _HEX.get("v")
    if hit is not None and seq is not None and hit[0] is e and hit[1] == seq:
        return hit[2]
    h = "".join(f"{int(c[0] * 255 + .5):02x}{int(c[1] * 255 + .5):02x}{int(c[2] * 255 + .5):02x}"
                for c in getattr(e, "preview_colors", None) or e.last_colors)
    if seq is not None:
        _HEX["v"] = (e, seq, h)
    return h


def _effect_entry(e) -> dict:
    """An effect for the picker, everything about it. "about" only when it differs from the
    description (the page falls back to the description)."""
    d = {**e.to_dict(), "blurb": effect_blurbs.blurb(e.name, e.description),
         "words": effect_blurbs.keywords(e.name), "whole_house": e.name in effect_blurbs.WHOLE_HOUSE,
         "start": effect_blurbs.start_rank(e.name)}
    about = effect_blurbs.about(e.description)
    if about != e.description:
        d["about"] = about
    return d


# The long words about the effects and extras: what only Create's editor, the effect picker
# and the settings' help (i) show. The app's first open takes the list without them
# (/api/effects?part=core) and asks for these (?part=text) when Create first needs them, so
# the first open stays light however many effects there are; plain /api/effects has both.
_TEXT_KEYS = ("description", "about", "blurb", "words")


def _split_entry(d: dict) -> tuple[dict, dict]:
    """(the entry without its long words, the long words: the entry's own and each setting's
    help by name)."""
    core = {k: v for k, v in d.items() if k not in _TEXT_KEYS}
    core["params"] = [{k: v for k, v in p.items() if k != "help"} for p in d.get("params", [])]
    text = {k: d[k] for k in _TEXT_KEYS if d.get(k) not in (None, "")}
    helps = {p["name"]: p["help"] for p in d.get("params", []) if p.get("help")}
    if helps:
        text["help"] = helps
    return core, text


def effects_reply(part: str = "") -> dict:
    """/api/effects: everything ("" or anything else), "core" (no long words) or "text" (only
    them, by effect and extra name, and the blend modes' explanations)."""
    effects = [_effect_entry(e) for e in EFFECTS.values()]
    fx = [f.to_dict() for f in FX.values()]
    if part == "text":
        return {"effects": {d["name"]: _split_entry(d)[1] for d in effects},
                "fx": {d["name"]: _split_entry(d)[1] for d in fx}, "blend_info": BLEND_INFO}
    rest = {"blends": BLENDS, "group_order": GROUP_ORDER, "shapes": SHAPES, "mod_sources": SOURCES}
    if part == "core":
        return {"effects": [_split_entry(d)[0] for d in effects], "fx": [_split_entry(d)[0] for d in fx], **rest}
    return {"effects": effects, "fx": fx, "blend_info": BLEND_INFO, **rest}


def _page(p: Path):
    """(body, gzipped body, ETag) for a file of the app, re-read only when it changes."""
    st = p.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _PAGES.get(p)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    body = p.read_bytes()
    tag = hashlib.sha1(f"{p.name}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:20]
    val = (body, gzip.compress(body, 9, mtime=0), f'W/"{tag}"')     # once per change: squeeze it
    _PAGES[p] = (stamp, val)
    return val


def _check_hm(v, what: str):
    if not isinstance(v, str):
        raise ValueError(f"{what} must be a time like 18:30")
    try:
        sched._hm(v)
    except (ValueError, TypeError):
        raise ValueError(f"{what} must be a time like 18:30") from None


_MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)    # 02-29 allowed (leap years)


def _check_mmdd(v, what: str):
    try:
        ok = (isinstance(v, str) and len(v) == 5 and v[2] == "-" and 1 <= int(v[:2]) <= 12
              and 1 <= int(v[3:]) <= _MONTH_DAYS[int(v[:2]) - 1])
    except ValueError:
        ok = False
    if not ok:
        raise ValueError(f"{what} must be a date like 12-31")


def validate_showtimes(val) -> None:
    """Reject anything the controller's showtime check couldn't digest (a bad entry would
    otherwise raise every second inside the tick loop and starve the schedule)."""
    if not isinstance(val, list):
        raise ValueError("showtimes must be a list")
    for k, st in enumerate(val, 1):
        w = f"showtime {k}"
        if not isinstance(st, dict):
            raise ValueError(f"{w} must be an object")
        if not isinstance(st.get("show"), str) or not st["show"]:
            raise ValueError(f"{w}: pick a show")
        for f in ("from", "to"):
            if f in st:
                _check_hm(st[f], f"{w}: '{f}'")
        if "every" in st:
            e = st["every"]
            if isinstance(e, bool) or not isinstance(e, (int, float)) or not 5 <= e <= 1440 or int(e) != e:
                raise ValueError(f"{w}: 'every' must be a whole number of minutes, 5 to 1440")
        days = st.get("days")
        if days is not None and (not isinstance(days, list) or
                                 not all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in days)):
            raise ValueError(f"{w}: 'days' must be a list of weekdays 0 (Mon) to 6 (Sun)")
        for f in ("date", "dates"):
            d = st.get(f)
            if d is None or d == "" or d == []:
                continue
            for x in ([d] if isinstance(d, str) else d if isinstance(d, list) else [None]):
                _check_mmdd(x, f"{w}: '{f}'")
        season = st.get("season")
        if season is not None and season != []:
            if not isinstance(season, list) or not all(isinstance(sp, list) and len(sp) == 2 for sp in season):
                raise ValueError(f"{w}: 'season' must be a list of [from, to] dates")
            for sp in season:
                for x in sp:
                    try:
                        sched.resolve_date(x, 2028)
                    except (AttributeError, KeyError, ValueError):
                        raise ValueError(f"{w}: 'season' dates must be MM-DD or a holiday like thanksgiving+1") from None


def validate_shows(val) -> None:
    if not isinstance(val, dict):
        raise ValueError("shows must be an object")
    for name, sh in val.items():
        if not isinstance(sh, dict):
            raise ValueError(f"show '{name}' must be an object")
        cues = sh.get("cues", [])
        if not isinstance(cues, list) or not all(isinstance(c, dict) for c in cues):
            raise ValueError(f"show '{name}': cues must be a list of objects")
        for k, c in enumerate(cues):
            if "only" in c and c["only"] is not None and not isinstance(c["only"], str):
                raise ValueError(f"show '{name}', cue {k + 1}: 'only on' must be a part of the house's name")


def validate_schedule(sch) -> None:
    """Evaluate a schedule over the coming year: a value it can't handle (an emptied time
    box, a bad latitude, rules: null...) would otherwise fail on every schedule tick."""
    from datetime import datetime, timedelta
    if not isinstance(sch, dict):
        raise ValueError("schedule must be an object")
    if (sch.get("lat") is not None or sch.get("lon") is not None) and sched.location(sch) is None:
        raise ValueError("schedule not saved: latitude and longitude must both be numbers "
                         "(latitude -90..90, longitude -180..180)")
    start =datetime.now().astimezone().replace(hour=0, minute=30, second=0, microsecond=0)
    try:
        for day in range(367):
            for hour in (0, 12, 20):
                sched.evaluate(start + timedelta(days=day, hours=hour), sch)
    except Exception as e:                  # noqa: BLE001 - any failure means the schedule is unusable
        raise ValueError(f"schedule not saved, a value is invalid ({type(e).__name__}: {e})") from None


def _studio_for(ctl):
    """The hologram fan studio, made on first use (clips go next to the config)."""
    from .hologram.studio import Studio
    cfg = getattr(ctl, "cfg", None)
    base = Path(cfg.path).resolve().parent if cfg is not None and getattr(cfg, "path", None) else Path.cwd()
    return Studio(base / "hologram_clips")


_FILE_TYPES = {".gif": "image/gif", ".mp4": "video/mp4", ".zip": "application/zip", ".png": "image/png",
               ".json": "application/json", ".rgb": "application/octet-stream"}



def _guide_inline(text: str) -> str:
    """Escape one line of Markdown, then turn `code`, **bold**, *italic* and links into tags.
    Links to a heading in the guide stay links; links to other files just name the file."""
    import html
    import re
    parts = re.split(r"(`[^`]*`)", text)
    out = []
    for part in parts:
        if len(part) >= 2 and part.startswith("`") and part.endswith("`"):
            out.append("<code>" + html.escape(part[1:-1]) + "</code>")
            continue
        t = html.escape(part, quote=False)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)

        def link(m):
            label, href = m.group(1), m.group(2)
            if re.fullmatch(r"#[a-z0-9-]+", href):
                return f'<a href="{href}">{label}</a>'
            return f"{label} ({href})"
        t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, t)
        out.append(t)
    return "".join(out)


def _guide_slug(title: str) -> str:
    """GitHub's heading anchors: lower case, punctuation dropped, spaces to hyphens."""
    import re
    return re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")


def render_guide(md: str) -> str:
    """A small Markdown subset to HTML for the /guide/remote page (headings, paragraphs whose
    hard line breaks are joined, bullet and numbered lists, code blocks, and the comparison
    table shown as one card per row so it fits a phone). Everything is escaped first."""
    import html
    import re
    out: list = []
    para: list = []        # [indent, css class, prefix, lines]
    lines = md.splitlines()
    i = 0

    def flush():
        if para:
            indent, cls, prefix, words = para
            style = f' style="margin-left:{indent * 0.45:.2f}em"' if indent else ""
            out.append(f'<p{cls}{style}>{prefix}{_guide_inline(" ".join(words))}</p>')
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if not stripped:
            flush()
        elif stripped.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i][indent:] if lines[i][:indent].strip() == "" else lines[i])
                i += 1
            style = f' style="margin-left:{indent * 0.45:.2f}em"' if indent else ""
            out.append(f"<pre{style}><code>" + html.escape("\n".join(code)) + "</code></pre>")
        elif m := re.match(r"(#{1,4})\s+(.*)", stripped):
            flush()
            n = len(m.group(1))
            out.append(f'<h{n} id="{_guide_slug(m.group(2))}">{_guide_inline(m.group(2))}</h{n}>')
        elif re.fullmatch(r"-{3,}", stripped):
            flush()
            out.append("<hr>")
        elif stripped.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            i -= 1
            head, body = (rows[0], rows[1:]) if rows else ([], [])
            for row in body:
                bits = []
                for k, c in enumerate(row):
                    label = head[k] if k < len(head) else ""
                    if not c:
                        continue
                    if not label:                          # the row's name column
                        bits.append(f"<p><b>{_guide_inline(c.strip('*'))}</b></p>")
                    else:
                        sep = " " if label.endswith("?") else ": "
                        bits.append(f"<p>{_guide_inline(label)}{sep}{_guide_inline(c)}</p>")
                out.append('<div class="card">' + "".join(bits) + "</div>")
        elif m := re.match(r"([*-]|\d+\.)\s+(.*)", stripped):
            flush()
            mark = m.group(1)
            prefix = "&bull;&nbsp; " if mark in "*-" else f"{mark}&nbsp; "
            para.extend([indent, ' class="li"', prefix, [m.group(2)]])
        elif para:
            para[3].append(stripped)
        else:
            para.extend([indent if indent >= 2 else 0, "", "", [stripped]])
        i += 1
    flush()
    return "\n".join(out)


def make_handler(ctl: Controller, on_quit, auth: Auth):
    studio_box: list = []
    studio_lock = threading.Lock()

    def studio():
        # made on first use (the import stays off the startup path), under a lock: two
        # phones asking at once must share one studio, or quit could miss a running job
        with studio_lock:
            if not studio_box:
                studio_box.append(_studio_for(ctl))
            return studio_box[0]

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        studio_box = None          # set below: lets the server stop a running clip job on quit
        timeout = 30          # a client that goes quiet mid-request can't hold a thread forever

        def log_message(self, fmt, *a):
            log.debug("%s " + fmt, self.address_string(), *a)

        def _sec_headers(self):
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP)

        def _gzip_ok(self) -> bool:
            for part in (self.headers.get("Accept-Encoding") or "").lower().split(","):
                name, *prm = part.split(";")
                if name.strip() != "gzip":
                    continue
                for x in prm:
                    k, _, v = x.strip().partition("=")
                    if k == "q":
                        try:
                            return float(v) > 0
                        except ValueError:
                            return False
                return True
            return False

        def _send(self, code, body: bytes, ctype="application/json", headers=None, cache="no-store",
                  etag: str | None = None, gz: bytes | None = None):
            """etag: answer If-None-Match with 304 (use with cache=REVALIDATE). gz: the body
            already gzipped. Text over GZIP_MIN goes gzipped to a browser that takes it."""
            text = ctype.startswith(_TEXT) or "javascript" in ctype
            if etag and code == 200:
                inm = self.headers.get("If-None-Match") or ""
                if inm.strip() == "*" or etag in [t.strip() for t in inm.split(",")]:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", cache)
                    self.send_header("Vary", "Accept-Encoding")
                    self._sec_headers()
                    try:
                        self.end_headers()
                    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                        self.close_connection = True
                    return
            enc = None
            if text and len(body) >= GZIP_MIN and self._gzip_ok():
                body, enc = (gz if gz is not None else gzip.compress(body, 5, mtime=0)), "gzip"
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            if text:
                self.send_header("Vary", "Accept-Encoding")
            if enc:
                self.send_header("Content-Encoding", enc)
            if etag:
                self.send_header("ETag", etag)
            self._sec_headers()
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            try:
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                # the browser went away before the answer (a reload, a closed tab, the phone
                # locking): nothing to tell it, and nothing wrong here
                self.close_connection = True

        def _https(self) -> bool:
            return (self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                    or "https" in self.headers.get("Cf-Visitor", ""))

        def _visitor(self, path: str):
            """Public visitor routes: /visit/<token>, /api/visit/<token>/<action>. Returns
            (token_ok, action) or None if the path isn't a visitor route."""
            parts = path.strip("/").split("/")
            if parts[0] == "visit" and len(parts) == 2:
                tok, action = parts[1], "page"
            elif parts[:2] == ["api", "visit"] and len(parts) == 4:
                tok, action = parts[2], parts[3]
            else:
                return None
            v = ctl.vcfg
            good = bool(v.get("enabled") and v.get("token") and hmac.compare_digest(tok.encode(), v["token"].encode()))
            return good, action

        def _visitor_get(self, action: str, q: dict):
            if action == "page":
                return self._file("visit.html", "text/html; charset=utf-8")
            if action == "state":
                return self._json(ctl.visitor_state(auth.rate_key(auth.client_ip(self))))
            if action == "icon":                      # home-screen picture for the visitor page
                return self._send(200, (WEB / "icons" / "apple-touch-icon.png").read_bytes(), "image/png",
                                  cache="public, max-age=604800")
            if action == "station":                   # the radio station: the frequency, the song on air
                return self._json({"station": ctl.visitor_station()})
            if action == "audio":                     # "Listen on your phone": only the song on air (or next)
                sid = q.get("id", [""])[0]
                if not ctl.visitor_audio_ok(sid):
                    return self._json({"error": "not found"}, 404)
                return self._send_audio(ctl.songs.audio_path(sid))
            if action == "frame":                     # the little live view of the house
                return self._json({"hex": ctl.visitor_frame()})
            if action == "layout":
                info = ctl.layout_info()
                return self._json({"pixels": info["pixels"], "bounds": info["bounds"]})
            if action == "thumb":
                pid = q.get("id", [""])[0]
                if pid not in ctl.vcfg.get("presets", []):
                    return self._json({"error": "not found"}, 404)
                meta = next((p for p in ctl.presets.list() if p["id"] == pid), None)
                return self._json(ctl.thumbnail(ctl.presets.get(pid), (pid, meta["mtime"] if meta else 0)), revalidate=True)
            return self._json({"error": "not found"}, 404)

        def _guard(self, path: str) -> bool:
            """True if the request may proceed; otherwise a response has been sent."""
            auth.refresh()
            if path in PUBLIC or auth.authorized(self):
                return True
            if not auth.password_set:
                msg = ("Remote access is switched off until a password is set. From home Wi-Fi open "
                       "More → Security, or on the PC run: python -m goveelights set-password")
                if path.startswith("/api/"):
                    self._json({"ok": False, "error": msg, "login": False}, 403)
                else:
                    self._send(403, f"<!doctype html><meta name=viewport content='width=device-width'>"
                                    f"<body style='font:16px system-ui;background:#0b0e13;color:#e8edf3;padding:24px'>"
                                    f"<h2>House Lights</h2><p>{msg}</p>".encode(), "text/html; charset=utf-8")
                return False
            if path.startswith("/api/"):
                self._json({"ok": False, "error": "login required", "login": True}, 401)
            else:
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                self._sec_headers()
                self.end_headers()
            return False

        # ---------------------------------------------------------- GET
        def _no_body_expected(self):
            """GET carries no body here. If one is announced, close the connection after the
            reply: otherwise its bytes would be parsed as a further request on the same
            connection, arriving from the tunnel's loopback address without proxy headers."""
            cl = (self.headers.get("Content-Length") or "").strip()
            if self.headers.get("Transfer-Encoding") is not None or cl not in ("", "0"):
                self.close_connection = True

        def do_GET(self):
            self._no_body_expected()
            auth.proxied(self)            # remember a tunnelled connection (see Auth.proxied)
            u = urlparse(self.path)
            path, q = u.path, parse_qs(u.query)
            vis = self._visitor(path)
            if vis is not None:
                if not vis[0]:
                    return self._json({"error": "not found"}, 404)
                try:
                    return self._visitor_get(vis[1], q)
                except Exception:                                      # noqa: BLE001
                    log.exception("visitor page request failed")      # details stay in the log
                    return self._json({"ok": False, "error": "unavailable"}, 400)
            if path in STATIC:                        # the app's manifest and icons (no login, see STATIC)
                name, ctype, age = STATIC[path]
                return self._send(200, (WEB / name).read_bytes(), ctype, cache=f"public, max-age={age}")
            if not self._guard(path):
                return
            if path == "/guide/remote":               # REMOTE.md, readable on the phone (More -> Security)
                return self._send(200, self._guide_page(), "text/html; charset=utf-8")
            if path == "/guide/station":              # docs/FM_STATION.md: the radio station's setup guide
                return self._send(200, self._guide_page(STATION_GUIDE, "Your radio station"), "text/html; charset=utf-8")
            if path == "/guide/fm":                   # docs/FM_STATION.md (Play -> Radio station -> Setup guide)
                return self._send(200, self._guide_page(STATION_GUIDE, "Radio station setup"), "text/html; charset=utf-8")
            if path == "/static/qrcode.js":
                return self._file("vendor/qrcode.js", "text/javascript")
            if path == "/static/music.js":            # Play: listening and song analysis (also the AudioWorklet tap)
                return self._file("music.js", "text/javascript")
            if path == "/static/station.js":          # Play -> Radio station: its sheet, and sending songs' sound
                return self._file("station.js", "text/javascript")
            if path == "/static/strobe.js":           # Create -> a Strobe layer: Safe strobe, the warning
                return self._file("strobe.js", "text/javascript")
            if path == "/static/holo.js":             # More -> Hologram fans: the fan studio's screen
                return self._file("holo.js", "text/javascript")
            if path == "/static/timeline.js":         # Create -> When, Path, music; Shows -> only on, from a cue
                return self._file("timeline.js", "text/javascript")
            if path == "/login":
                return self._file("login.html", "text/html; charset=utf-8")
            if path == "/api/auth":
                return self._json(auth.status(self))
            if path in ("/", "/index.html"):
                if self._https():
                    try:
                        ctl.note_remote(self.headers.get("Host", ""))   # for the Listen hint on http
                    except Exception:                                  # noqa: BLE001 - never block the page
                        log.exception("could not note the remote address")
                return self._file("app.html", "text/html; charset=utf-8")
            if path in ("/diag", "/diag/"):
                return self._file("diag.html", "text/html; charset=utf-8")
            if path == "/api/stream":
                return self._stream()
            try:
                if path == "/api/status":
                    return self._json(ctl.status())
                if path == "/api/music/meter":        # Create: the music meter (loudness, bass, beat)
                    return self._json(ctl.music_meter())
                if path == "/api/layout":
                    return self._json(ctl.layout_info(), revalidate=True)
                if path == "/api/fourth":             # More -> Fourth run (never the API key itself)
                    return self._json(ctl.fourth_state())
                if path == "/api/colours":            # Match the runs -> Colours look wrong?
                    return self._json({"runs": ctl.colourtest.runs(), "test": ctl.colourtest.view(),
                                       "orders": list(colororder.ORDERS)})
                if path == "/api/streetmap":          # More -> Map from the street
                    return self._json(ctl.street_view())
                if path == "/api/bulbs":              # More -> Bulb check: runs, marked bulbs, the walk
                    return self._json({"runs": ctl.bulbcheck.runs(), "check": ctl.bulbcheck.view(),
                                       "idle_s": ctl.bulbcheck.IDLE_S})
                if path == "/api/effect":             # one effect, everything about it
                    e = EFFECTS.get(q.get("name", [""])[0])
                    if e is None:
                        return self._json({"ok": False, "error": "no such effect"}, 404)
                    return self._json(_effect_entry(e), revalidate=True)
                if path == "/api/effects":            # ?part=core / text: the first open's half, Create's half
                    return self._json(effects_reply(q.get("part", [""])[0]), revalidate=True)
                if path == "/api/palettes":
                    return self._json({"palettes": all_palettes(ctl.user_palettes), "builtin": list(BUILTIN),
                                       "user": list(ctl.user_palettes), "categories": categories(ctl.user_palettes),
                                       "teams": team_palettes(ctl.cfg.data.get("game"), getattr(ctl, "games", None))}, revalidate=True)
                if path == "/api/thumb":
                    pid = q.get("id", [""])[0]
                    meta = next((p for p in ctl.presets.list() if p["id"] == pid), None)
                    if not meta:
                        raise KeyError(pid)
                    return self._json(ctl.thumbnail(ctl.presets.get(pid), (pid, meta["mtime"])), revalidate=True)
                if path == "/api/presets":
                    return self._json(ctl.presets.list(), revalidate=True)
                if path == "/api/songs":              # the songs with a song map
                    return self._json({"songs": ctl.songs.list()})
                if path == "/api/song/audio":         # a song's sound (the station's WAV), Range requests too
                    return self._send_audio(ctl.songs.audio_path(q.get("id", [""])[0]))
                if path == "/api/station":            # the radio station: settings, on air, now / next
                    return self._json({"ok": True, **ctl.station_view()})
                if path == "/api/music/settings":
                    return self._json({"ok": True, **ctl.music_settings()})
                if path == "/api/music/live":         # the Music map's meters
                    return self._json({"ok": True, **ctl.music_live()})
                if path == "/api/preset":
                    return self._json(ctl.presets.get(q.get("id", [""])[0]), revalidate=True)
                if path == "/api/preset/colours":     # Play -> Colours: the look, and whether it has an original
                    pid = q.get("id", [""])[0]
                    st = ctl.presets
                    return self._json({"id": pid, "scene": st.get(pid), "builtin": st.builtin(pid),
                                       "own_copy": st.own_copy(pid)})
                if path == "/api/scene":
                    return self._json({"scene": ctl.scene_dict, "playing": ctl.playing, **ctl.scene_cost()})
                if path == "/api/playlists":
                    return self._json(ctl.cfg.data.get("playlists", {}), revalidate=True)
                if path == "/api/shows":           # built-in and user shows, for pickers
                    return self._json(ctl.shows_list())
                if path == "/api/schedule":
                    return self._json(ctl.cfg.data.get("schedule", {}), revalidate=True)
                if path == "/api/tonight":         # the plan + checklist (cached state only, no network)
                    return self._json(ctl.tonight(password_set=auth.password_set))
                if path == "/api/calendar":        # preview of the one-tap holiday calendar
                    return self._json(ctl.calendar_preview())
                if path == "/api/setup":           # first-run setup: what is still missing
                    return self._json(firstrun.state(ctl.cfg))
                if path == "/api/targets":         # presets aimed at runs/zones this layout lacks
                    out = tonight.missing_targets(ctl)
                    L = getattr(ctl.engine, "layout", None)
                    if q.get("name") and L is not None and hasattr(L, "plays_on"):
                        # ?name=X&name=Y: where those layer targets play on this house
                        out["plays_on"] = {n: (n if L.has(n) else L.plays_on(n)) for n in q["name"][:20]}
                    return self._json(out)
                if path == "/api/extras":
                    from .live import LEAGUES
                    from .pictures import PICTURES
                    from .engine import Engine
                    return self._json({"events": ctl.events, "game": ctl.cfg.data.get("game", {}),
                                       "weather": ctl.cfg.data.get("weather", {}),
                                       "shows": ctl.cfg.data.get("shows", {}), "showtimes": ctl.cfg.data.get("showtimes", []),
                                       "builtin_shows": shows_builtin.builtin_shows(),
                                       "visitor": ctl.vcfg, "transitions": Engine.TRANSITIONS,
                                       "self_heal": ctl.ecfg.get("self_heal", True), "reenable_min": ctl.ecfg.get("reenable_min", 0),
                                       "leagues": {k: v[2] for k, v in LEAGUES.items()}, "pictures": list(PICTURES)})
                if path == "/api/hologram":         # More -> Hologram fans
                    return self._json(studio().info(ctl))
                if path == "/api/hologram/job":
                    return self._json(studio().job())
                if path == "/api/hologram/file":
                    return self._send_file(studio().file(q.get("name", [""])[0]))
                if path == "/api/diag/state":
                    return self._json(ctl.diag.state())
                if path == "/api/report":             # More -> Output health -> Copy diagnostics report
                    return self._send(200, ctl.report().encode("utf-8"), "text/plain; charset=utf-8")
                if path == "/api/output":             # More -> Output health (also in /api/status)
                    return self._json(ctl.output_health())
                if path == "/api/diag/report":
                    return self._send(200, json.dumps(build_report(ctl.diag), indent=2).encode())
            except (KeyError, ValueError, OSError) as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            except Exception:                      # noqa: BLE001 - always answer, never drop the connection
                log.exception("GET %s failed", path)
                return self._json({"ok": False, "error": "internal error (see the log)"}, 500)
            self._json({"error": "not found"}, 404)

        @staticmethod
        def _guide_page(guide: Path = REMOTE_GUIDE, title: str = "Use it away from home") -> bytes:
            """A guide (REMOTE.md, docs/FM_STATION.md) as a phone-friendly page."""
            name = f"docs/{guide.name}" if guide.parent.name == "docs" else guide.name
            try:
                body = render_guide(guide.read_text(encoding="utf-8"))
            except OSError:
                body = (f"<p>This page shows the guide <code>{name}</code>, which comes in the app's project "
                        "folder (the git checkout or the download from GitHub). It isn't included when the app "
                        f"is installed with pip: open <code>{name}</code> from the project folder instead.</p>")
            return ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                    f"<meta name=theme-color content='#0b0e13'><title>{title}</title><style>"
                    "body{margin:0;background:#0b0e13;color:#e8edf3;font:15px/1.5 system-ui,sans-serif;padding:16px;"
                    "max-width:46em;overflow-wrap:anywhere}a{color:#60a5fa}h1{font-size:1.4em}h2{font-size:1.2em;margin-top:1.6em}"
                    "h3{font-size:1.05em;margin-top:1.3em}code{font:0.92em ui-monospace,Menlo,Consolas,monospace;"
                    "background:#1a2030;padding:0 3px;border-radius:3px}pre{background:#1a2030;padding:8px;border-radius:6px;"
                    "white-space:pre-wrap;overflow-wrap:anywhere}pre code{padding:0;background:none}"
                    "p.li{margin:4px 0;padding-left:1.2em;text-indent:-1.2em}.card{border:1px solid #2a3245;border-radius:8px;"
                    "padding:8px 10px;margin:8px 0}.card p{margin:2px 0}hr{border:0;border-top:1px solid #2a3245;margin:24px 0}"
                    "</style><body><p><a href='/'>&larr; Back to the app</a></p>"
                    + body + "</body></html>").encode()

        def _send_file(self, p: Path):
            """A finished clip, as a download (streamed: a PNG zip can be tens of MB)."""
            size = p.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", _FILE_TYPES.get(p.suffix, "application/octet-stream"))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="{p.name}"')
            self._sec_headers()
            self.end_headers()
            try:
                with open(p, "rb") as f:
                    while True:
                        chunk = f.read(256 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except OSError:              # the phone gave up mid-download: headers are gone, just hang up
                self.close_connection = True

        def _send_audio(self, p: Path):
            """A song's WAV, whole or the byte range asked for (the phone's audio player
            asks for pieces as it plays and seeks)."""
            try:
                f = open(p, "rb")
            except OSError:
                return self._json({"ok": False, "error": "that song's sound isn't on this computer"}, 404)
            with f:
                size = os.fstat(f.fileno()).st_size
                rng = station_mod.parse_range(self.headers.get("Range"), size)
                if rng == "bad":
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self._sec_headers()
                    self.end_headers()
                    return
                a, b = rng if rng else (0, size - 1)
                n = max(0, b - a + 1)
                self.send_response(206 if rng else 200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(n))
                if rng:
                    self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
                self.send_header("Cache-Control", "no-store")
                self._sec_headers()
                try:
                    self.end_headers()
                    f.seek(a)
                    while n > 0:
                        chunk = f.read(min(256 * 1024, n))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        n -= len(chunk)
                except (OSError, ValueError):      # the phone stopped listening mid-piece
                    self.close_connection = True
                if n > 0:
                    self.close_connection = True   # the file got shorter under us: don't leave the reply short

        def _stream(self):
            """Server-sent events: the engine's current colours, every frame the engine draws
            (it signals Engine.frame_cond), at most STREAM_FPS a second; a frame that didn't
            change isn't sent again."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")       # don't let proxies buffer the stream
            self.send_header("Connection", "close")
            self._sec_headers()
            self.end_headers()
            self.close_connection = True
            try:
                last, seen, sent = None, -1, 0.0
                while True:
                    e = ctl.engine
                    cond = getattr(e, "frame_cond", None)
                    if cond is not None:
                        with cond:            # until the engine's next frame (a rebuilt engine: 0.5 s at most)
                            cond.wait_for(lambda: e.frame_seq != seen or ctl.engine is not e, timeout=0.5)
                        seen = e.frame_seq
                    else:
                        time.sleep(1 / STREAM_FPS)
                    wait = sent + 1 / STREAM_FPS - time.perf_counter()
                    if wait > 0:
                        time.sleep(wait)
                    h = _frame_hex(e)
                    if h != last:
                        self.wfile.write(f"data: {h}\n\n".encode())
                        self.wfile.flush()
                        last, sent = h, time.perf_counter()
            except (OSError, ValueError):
                return

        # --------------------------------------------------------- POST
        def do_POST(self):
            path = urlparse(self.path).path
            auth.proxied(self)            # remember a tunnelled connection (see Auth.proxied)
            # Read (or refuse) the body first, so every response leaves the connection clean.
            try:
                ln = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                ln = -1
            vis = self._visitor(path)
            auth.refresh()
            small = vis is not None or not auth.authorized(self)   # visitors, logins, strangers
            limit = 10_000 if small else SONG_LIMIT if path == "/api/song" else 1_000_000
            if self.headers.get("Transfer-Encoding") is not None:      # chunked bodies aren't read
                self.close_connection = True
                return self._json({"ok": False, "error": "Content-Length required"}, 411)
            if ln < 0 or ln > limit:
                self.close_connection = True
                return self._json({"ok": False, "error": "bad request size"}, 413)
            raw = self.rfile.read(ln) if ln else b""
            if self.headers.get("X-Requested-With") != "lights":     # CSRF guard
                return self._json({"ok": False, "error": "missing request header"}, 403)
            if vis is not None:
                if not vis[0]:
                    return self._json({"error": "not found"}, 404)
                client = auth.rate_key(auth.client_ip(self))      # an IPv6 /64 is one client
                try:
                    b = json.loads(raw or b"{}")
                    if not isinstance(b, dict):
                        raise ValueError("bad request")
                    if vis[1] == "pick":
                        return self._json({"ok": True, **ctl.visitor_pick(str(b.get("id", "")), client)})
                    if vis[1] == "sparkle":
                        ctl.visitor_sparkle(client)
                        return self._json({"ok": True})
                    if vis[1] == "snow":
                        ctl.visitor_snow(client)
                        return self._json({"ok": True})
                    if vis[1] == "colour":
                        h = b.get("hex")
                        ctl.visitor_colour(h if isinstance(h, str) else "", client)
                        return self._json({"ok": True})
                except (ValueError, TypeError) as e:
                    return self._json({"ok": False, "error": str(e)}, 429 if "again" in str(e) or "seconds" in str(e) else 400)
                except Exception:                                  # noqa: BLE001
                    log.exception("visitor request failed")
                    return self._json({"ok": False, "error": "unavailable"}, 503)
                return self._json({"error": "not found"}, 404)
            if not self._guard(path):
                return
            try:
                b = json.loads(raw or b"{}")
                if not isinstance(b, dict):
                    raise ValueError("request body must be a JSON object")
                if path == "/api/login":
                    return self._login(b)
                if path == "/api/logout":
                    auth.end_session(auth.cookie(self))
                    return self._json({"ok": True}, 200, {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
                if path == "/api/auth/password":
                    if auth.password_set:              # same limit as logging in
                        ip = auth.client_ip(self)
                        tries = auth.begin_attempt(ip)
                        if tries is None:
                            return self._json({"ok": False, "error": "too many attempts, wait 10 minutes"}, 429)
                        time.sleep(tries[1])
                        if not auth.check_password(str(b.get("current", ""))):
                            return self._json({"ok": False, "error": "current password is wrong"}, 403)
                        auth.attempt_ok(ip, tries[0])
                    auth.set_password(str(b.get("new", "")))
                    return self._json({"ok": True})
                if path == "/api/auth/lan":
                    with auth.lock:
                        auth.data["lan_without_login"] = bool(b.get("on"))
                        auth._save()
                    return self._json({"ok": True})
                if path == "/api/auth/revoke":
                    auth.revoke_all()
                    return self._json({"ok": True})
                if path.startswith("/api/diag/") and path != "/api/diag/exit":
                    action = path[len("/api/diag/"):]
                    if action not in ("scan", "add_ip", "device", "note", "landmark", "status", "check"):
                        ctl.enter_diag()       # anything that drives the lights pauses effects
                    res = ctl.diag.handle(action, b)
                    if action == "device" and not ctl.diag_active:
                        ctl.build_engine()     # names / counts feed the virtual strip
                    return self._json(res)
                return self._json(self._api(path[len("/api/"):], b))
            except (KeyError, ValueError, OSError, TypeError) as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:                 # noqa: BLE001 - always answer, never drop the connection
                log.exception("POST %s failed", path)
                return self._json({"ok": False, "error": f"bad request ({type(e).__name__})"}, 400)

        # -------------------------------------------------------- PUT
        def do_PUT(self):
            """PUT /api/song/audio?id=<song>[&part=n&parts=N]: a song's sound as a 16-bit WAV
            (raw body), for the radio station. Read straight to a file, never all in memory."""
            u = urlparse(self.path)
            path = u.path
            auth.proxied(self)
            try:
                ln = int(self.headers.get("Content-Length") or -1)
            except ValueError:
                ln = -1
            if self.headers.get("Transfer-Encoding") is not None:
                self.close_connection = True
                return self._json({"ok": False, "error": "Content-Length required"}, 411)
            if self.headers.get("X-Requested-With") != "lights":     # CSRF guard
                self.close_connection = True
                return self._json({"ok": False, "error": "missing request header"}, 403)
            if not self._guard(path):
                self.close_connection = True                        # the body is never read
                return
            if path != "/api/song/audio":
                self.close_connection = True
                return self._json({"error": "not found"}, 404)
            if ln < 0 or ln > station_mod.UPLOAD_CAP:
                self.close_connection = True
                return self._json({"ok": False, "error": "That song's sound is too big (over 120 MB): "
                                                         "use a shorter song."}, 413)
            q = parse_qs(u.query)
            try:
                r = ctl.uploads.put(q.get("id", [""])[0], self.rfile, ln, q.get("part", [None])[0],
                                    q.get("parts", [None])[0])
            except (ValueError, OSError) as e:
                self.close_connection = True                        # the rest of the body may be unread
                return self._json({"ok": False, "error": str(e)}, 413 if "too big" in str(e) else 400)
            except Exception:                      # noqa: BLE001 - always answer
                log.exception("PUT %s failed", path)
                self.close_connection = True
                return self._json({"ok": False, "error": "internal error (see the log)"}, 500)
            return self._json({"ok": True, **r})

        # -------------------------------------------------------- DELETE
        def do_DELETE(self):
            """DELETE /api/song?id=...: forget a song's map (only ever on the owner's tap)."""
            u = urlparse(self.path)
            path = u.path
            auth.proxied(self)
            if self.headers.get("Transfer-Encoding") is not None or (self.headers.get("Content-Length") or "0").strip() != "0":
                self.close_connection = True
                return self._json({"ok": False, "error": "bad request size"}, 413)
            if self.headers.get("X-Requested-With") != "lights":     # CSRF guard
                return self._json({"ok": False, "error": "missing request header"}, 403)
            if not self._guard(path):
                return
            try:
                if path == "/api/song":
                    return self._json({"ok": True, **ctl.song_delete(parse_qs(u.query).get("id", [""])[0])})
            except (KeyError, ValueError, OSError, TypeError) as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            except Exception:                      # noqa: BLE001 - always answer
                log.exception("DELETE %s failed", path)
                return self._json({"ok": False, "error": "internal error (see the log)"}, 500)
            return self._json({"error": "not found"}, 404)

        def _json(self, obj, code=200, headers=None, revalidate=False):
            """revalidate: a reply the phone may keep and ask about again (ETag, 304)."""
            body = json.dumps(obj).encode()
            if revalidate and code == 200:
                tag = 'W/"' + hashlib.sha1(body).hexdigest()[:20] + '"'
                return self._send(code, body, headers=headers, cache=REVALIDATE, etag=tag)
            self._send(code, body, headers=headers)

        def _file(self, name: str, ctype: str):
            """One of the app's own files (app.html, login, qrcode.js...): gzipped, ETag."""
            body, gz, tag = _page(WEB / name)
            return self._send(200, body, ctype, cache=REVALIDATE, etag=tag, gz=gz)

        def _login(self, b: dict):
            ip = auth.client_ip(self)
            tries = auth.begin_attempt(ip)     # counted as a failure until it proves right
            if tries is None:
                return self._json({"ok": False, "error": "too many attempts, wait 10 minutes"}, 429)
            time.sleep(tries[1])
            if not auth.password_set or not auth.check_password(str(b.get("password", ""))):
                time.sleep(0.6)
                return self._json({"ok": False, "error": "wrong password"}, 403)
            auth.attempt_ok(ip, tries[0])
            token, ttl = auth.new_session()
            cookie = f"{COOKIE}={token}; Path=/; Max-Age={ttl}; HttpOnly; SameSite=Lax" + ("; Secure" if self._https() else "")
            log.info("login from %s", ip)
            return self._json({"ok": True}, 200, {"Set-Cookie": cookie})

        def _api(self, a: str, b: dict):
            cfg = ctl.cfg
            if a == "play":
                if b.get("evolve"):
                    ctl.play_evolve(b["evolve"], float(b.get("minutes", 3)), float(b.get("amount", 0.2)))
                elif b.get("preset"):
                    ctl.play_preset(b["preset"], fade=float(b.get("fade", 1)))
                elif b.get("playlist"):
                    ctl.play_playlist(b["playlist"])
                elif b.get("scene"):
                    ctl.play_scene(b["scene"], fade=float(b.get("fade", 0)))
                if b.get("live"):
                    ctl.set_live(True)
                return {"ok": True}
            if a == "scene":                       # editor: replace the playing scene instantly
                if not isinstance(b.get("scene"), dict):
                    raise ValueError("a scene must be an object")
                ctl.play_scene(b["scene"], {"kind": "scene", "name": b["scene"].get("name", "untitled"),
                                            "id": b.get("id")}, fade=0, continuous=True,
                               from_start=b.get("restart") is True)    # Create -> When: from the start
                # cost_ms, budget_ms: how heavy the draft is; timeline_s: where its timeline is
                return {"ok": True, **ctl.scene_cost(), **ctl.timeline()}
            if a == "strobe/safe":                 # "Make it safe": the fast-strobe override off, now
                return {"ok": True, "changed": ctl.strobe_safe()}
            if a == "music/pretend":               # Create -> Pretend music (120 bpm)
                return {"ok": True, **ctl.music_pretend(b.get("on") is True, b.get("bpm", 120))}
            if a == "fourth/check":                 # "Is it answering now?"
                return {"ok": True, **ctl.answer_check(str(b["mac"]))}
            if a == "fourth/answer":                # did the test turn the run green?
                return {"ok": True, "say": addrun.razer_answer(ctl, str(b["mac"]), bool(b.get("saw")))}
            if a == "fourth/solid":                 # count finder on that box only
                return {"ok": True, **addrun.solid(ctl, str(b["mac"]), int(b.get("n", 1)), str(b.get("color", "#00ff00")))}
            if a == "fourth/release":
                addrun.release(ctl, str(b["mac"]))
                return {"ok": True}
            if a == "bulbs/check":                  # the walk test: start / next / back / dark / stop
                bc, act = ctl.bulbcheck, str(b.get("action", ""))
                kw = {k: b[k] for k in ("at", "size", "color", "from", "to", "mode") if k in b}
                if act == "start":
                    kw.pop("mode", None)
                    return {"ok": True, "check": bc.start(str(b["mac"]), str(b.get("mode", "groups")), **kw)}
                if act == "stop":
                    bc.stop("done")
                    return {"ok": True, "check": None}
                return {"ok": True, "check": bc.act(act, **kw)}
            if a == "bulbs/dead":                   # the list of broken bulbs for one run
                return {"ok": True, "dead": ctl.bulbcheck.set_dead(str(b["mac"]), [int(k) for k in b.get("dead") or []])}
            if a == "bulbs/rehung":                 # mark / clear a re-hung section
                return {"ok": True, "rehung": ctl.bulbcheck.mark_rehung(str(b["mac"]), int(b["from"]), int(b["to"]),
                                                                        bool(b.get("on", True)))}
            if a == "colours/test":                 # "Colours look wrong?": start / answer / step / finish / show / undo / stop
                ct, act = ctl.colourtest, str(b.get("action", ""))
                if act == "start":
                    v = ct.start()
                elif act == "answer":
                    v = ct.answer(str(b["mac"]), str(b.get("saw", "")))
                elif act == "step":
                    v = ct.step(str(b.get("to", "")))
                elif act == "finish":
                    v = ct.finish()
                elif act == "show":
                    v = ct.show(str(b.get("which", "")))
                elif act == "undo":
                    v = ct.undo()
                elif act == "stop":
                    ct.stop("done")
                    v = None
                else:
                    raise ValueError(f"unknown step {act!r}")
                return {"ok": True, "test": v, "runs": ct.runs()}
            if a == "colours/order":                # set one run's colour order directly
                return {"ok": True, **ctl.set_color_order(str(b["mac"]), str(b.get("order", ""))),
                        "runs": ctl.colourtest.runs()}
            if a == "run/add":
                return {"ok": True, **ctl.add_run(b)}
            if a == "run/house-shape":              # Fourth run: an unplaced run back to its place in house.json
                return {"ok": True, **ctl.run_house_shape(str(b["mac"]))}
            if a == "run/peak-top":                 # Fourth run: move a "Somewhere else" run to the top of the Peak
                return {"ok": True, **ctl.run_to_peak_top(str(b["mac"]))}
            if a == "run/remove":
                return {"ok": True, "name": ctl.remove_run(str(b["mac"]))}
            if a == "run/blink":
                return {"ok": True, "message": ctl.blink_run(str(b["mac"]))}
            if a == "cloud/key":                    # stored in its own owner-only file, answered masked
                k = b.get("key")
                return {"ok": True, "cloud": ctl.cloud_set_key(k if isinstance(k, str) else "")}
            if a == "cloud/key/clear":
                return {"ok": True, "cloud": ctl.cloud_clear_key()}
            if a == "cloud/devices":
                try:
                    return {"ok": True, "devices": ctl.cloud_devices()}
                except CloudError as e:
                    raise ValueError(str(e)) from None
            if a == "wled/add":
                return {"ok": True, **ctl.add_wled(str(b["address"]), str(b.get("name", "")))}
            if a == "device/remove":
                if ctl.cfg.devices.get(b["id"], {}).get("kind") != "wled":
                    raise ValueError("only WLED controllers can be removed here")
                ctl.remove_device(b["id"])
                return {"ok": True}
            if a == "trim":                        # older colour trim: now the calibration's gain
                tr = b.get("trim")
                ctl.calibrate({"mac": b["mac"], "gain": [max(0.2, min(1.0, float(v))) for v in tr] if tr else [1, 1, 1]})
                return {"ok": True}
            if a == "calibrate":                   # More -> Match the runs
                cal, note = ctl.calibrate_with_note(b)
                return {"ok": True, "cal": cal, "note": note}
            if a == "match":
                return {"ok": True, **ctl.match(str(b.get("action", "")), b.get("color"))}
            if a == "master":
                ctl.set_master(b)
                return {"ok": True}
            if a == "look/speed":                  # Play: Speed of this look ({"speed"} or {"reset": true})
                return {"ok": True, "look": ctl.set_look_speed(b)}
            if a == "beat":                        # Play -> Listen: the phone hears the music
                return {"ok": True, **ctl.beat(b, auth.client_ip(self))}
            if a == "song":                        # a song map the browser analysed (Play -> Music)
                return {"ok": True, **ctl.song_save(b)}
            if a == "song/play":                   # the browser playing a song: where it is
                return {"ok": True, **ctl.song_play(b)}
            if a == "station":                     # the radio station's settings (any of them)
                return {"ok": True, **ctl.station_update(b)}
            if a == "station/cmd":                 # play / pause / stop / next / prev / play_id
                return {"ok": True, **ctl.station_cmd(b)}
            if a == "music/settings":              # Lights early / late per source, the music map
                return {"ok": True, **ctl.music_settings(b)}
            if a == "music/calibrate":             # "Tap along"
                return {"ok": True, **ctl.music_calibrate(b)}
            if a == "palettes":
                pals = b["palettes"]
                if not isinstance(pals, dict) or not all(isinstance(v, list) and v for v in pals.values()):
                    raise ValueError("palettes must be {name: [colours]}")
                for name, v in pals.items():
                    for h in v:
                        ok = isinstance(h, str) and len(h.strip().lstrip("#")) in (3, 6)
                        try:
                            ok and hex_to_rgb(h)
                        except ValueError:
                            ok = False
                        if not ok:
                            raise ValueError(f"palette {name}: {h!r} is not a #rrggbb colour")
                with cfg.lock:
                    cfg.data["palettes"] = pals
                    cfg.save()
                return {"ok": True}
            if a == "setup/layout":                # first run: names, counts, a straight line per box
                done = firstrun.straight_layout(cfg, b.get("boxes"))
                ctl.build_engine()
                return {"ok": True, "boxes": done}
            if a == "target_aliases":              # {"Peak": "Gable", "porch": ["Door"], "*": "all"}
                al = b.get("aliases")
                if not isinstance(al, dict) or not all(
                        isinstance(k, str) and (isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v)))
                        for k, v in al.items()):
                    raise ValueError("aliases must be {target: name or [names]}")
                with cfg.lock:
                    cfg.data["target_aliases"] = al
                    cfg.save()
                ctl.build_engine()
                return {"ok": True}
            if a == "layout/house":                # Tonight: re-add the house layout's zones and names
                changed = cfg.merge_house_layout()
                if changed:
                    ctl.build_engine()
                return {"ok": True, "changed": changed}
            if a == "preset/meta":
                ctl.presets.set_meta(b["id"], b.get("favorite"), b.get("tags"))
                return {"ok": True}
            if a == "thumb":                       # thumbnail for an unsaved scene (randomizer)
                import hashlib
                frames = max(4, min(32, int(b.get("frames", 16))))
                key = ("adhoc", hashlib.sha1(json.dumps(b["scene"], sort_keys=True).encode()).hexdigest(), frames)
                return ctl.thumbnail(b["scene"], key=key, frames=frames, fps=max(1.0, min(30.0, float(b.get("fps", 8)))),
                                     warm=b.get("warm", True) is not False)
            if a == "live":
                ctl.set_live(bool(b.get("on")))
                return {"ok": True}
            if a == "stop":
                ctl.stop()
                return {"ok": True}
            if a == "release":                     # hand the lights back to the Govee app
                ctl.stop()
                ctl.diag.release_all()
                return {"ok": True}
            if a == "settings":
                ctl.settings(b)
                return {"ok": True}
            if a == "text":                         # Play -> Words on the Peak
                from . import textgen
                sc = textgen.scene(b)
                act = str(b.get("action", "scene"))
                res = {"ok": True, "scene": sc, "skipped": textgen.unsupported(b.get("text", ""))}
                if act == "preview":
                    m = ctl.engine.master
                    look = {"palette": m.get("palette", ""), "hue": m.get("hue", 0.0)}
                    res.update(textgen.preview(sc, ctl.engine.layout, look, seconds=textgen.length(sc) + 0.5,
                                               palettes=ctl.user_palettes))
                elif act == "play":
                    ctl.play_scene(sc, {"kind": "scene", "name": sc["name"]}, fade=0.5)
                    if b.get("live"):
                        ctl.set_live(True)
                elif act == "save":
                    res["id"] = ctl.presets.save(sc)
                elif act != "scene":
                    raise ValueError(f"unknown action {act!r}")
                return res
            if a == "colours/try":                  # Play -> Colours: the change on the house as you drag
                return {"ok": True, "live": ctl.try_colours(b["scene"], str(b.get("id") or ""))}
            if a == "dim/try":                      # Shows -> Late-night dimming -> Try it now
                return {"ok": True, **ctl.try_dim(b.get("level"), b.get("seconds", 10))}
            if a == "preset/save":
                return {"ok": True, "id": ctl.presets.save(b["scene"], b.get("id"))}
            if a == "preset/delete":
                ctl.presets.delete(b["id"])
                return {"ok": True}
            if a == "playlists":
                pls = b["playlists"]
                if not isinstance(pls, dict):
                    raise ValueError("playlists must be an object")
                with cfg.lock:
                    cfg.data["playlists"] = pls
                    cfg.save()
                return {"ok": True}
            if a == "schedule":
                if not isinstance(b["schedule"], dict):
                    raise ValueError("schedule must be an object")
                merged = {**cfg.data.get("schedule", {}), **b["schedule"]}
                validate_schedule(merged)
                with cfg.lock:
                    cfg.data["schedule"] = {**cfg.data.get("schedule", {}), **b["schedule"]}
                    if cfg.data.get("showtimes"):          # the calendar's Santa show stays after lights-on
                        cfg.data["showtimes"] = calendar_builtin.refit(cfg.data["showtimes"], cfg.data["schedule"])
                    cfg.save()
                ctl.resume_schedule()
                return {"ok": True}
            if a == "calendar/apply":
                dis = b.get("disable") or []
                if not isinstance(dis, list):
                    raise ValueError("disable must be a list of rule numbers")
                return {"ok": True, **ctl.calendar_apply(dis, bool(b.get("enable")))}
            if a == "calendar/remove":
                return {"ok": True, **ctl.calendar_remove()}
            if a == "schedule/resume":
                ctl.resume_schedule()
                return {"ok": True}
            if a in ("events", "game", "weather", "shows", "showtimes", "visitor"):
                val = b["value"]
                if a == "visitor":
                    if not isinstance(val, dict):
                        raise ValueError("visitor must be an object")
                    if val.get("new_link") or not ctl.vcfg.get("token"):
                        val["token"] = secrets.token_urlsafe(12)
                    else:
                        val["token"] = ctl.vcfg["token"]           # the link only changes when asked
                    val.pop("new_link", None)
                elif a == "shows":
                    validate_shows(val)
                    val = shows_builtin.without_builtin_copies(val)     # built-ins live in code
                elif a == "showtimes":
                    validate_showtimes(val)
                if a == "events":
                    if not isinstance(val, list):
                        raise ValueError("events must be a list")
                    for ev in val:
                        int(ev["month"]), int(ev["day"]), str(ev.get("time", "00:00")).split(":")
                elif a in ("game", "weather") and not isinstance(val, dict):
                    raise ValueError(f"{a} must be an object")
                with cfg.lock:
                    cfg.data[a] = val
                    cfg.save()
                return {"ok": True}
            if a == "show/copy":                  # e.g. copy a built-in show to edit it
                return {"ok": True, "name": ctl.copy_show(str(b["name"]), str(b.get("as") or ""))}
            if a == "show/play":                  # "from": the cue to start at (0 = the first)
                if not ctl.play_show(str(b["name"]), start=b.get("from", 0)):
                    raise ValueError("can't start a show while diagnostics or mapping is running")
                return {"ok": True}
            if a == "pad":
                return {"ok": True, "message": ctl.pad(str(b["action"]), b.get("on"), str(b.get("color", "#ff2000")))}
            if a == "live/test":
                return {"ok": True, "message": ctl.test_live(str(b.get("kind")))}
            if a == "interrupt/end":
                ctl.end_interrupt()
                return {"ok": True}
            if a == "map/start":
                return {"ok": True, **ctl.map_start(float(b.get("level", 0.35)))}
            if a == "map/stop":
                ctl.map_stop()
                return {"ok": True}
            if a == "map/apply":
                return {"ok": True, **ctl.map_apply(b["points"], b.get("target", "all"),
                                                    b.get("section") if isinstance(b.get("section"), dict) else None)}
            if a == "map/undo":
                return {"ok": True, "restored": ctl.map_undo()}
            if a == "streetmap/walk":                 # Map from the street: the marker (start / step / goto / stop)
                return {"ok": True, "walk": ctl.street_walk(str(b.get("action", "")), b.get("mac"),
                                                            b.get("at"), b.get("by"))}
            if a == "streetmap/mark":                 # this bulb is on that landmark (or clear it)
                return {"ok": True, **ctl.street_mark(str(b["landmark"]), b.get("bulb"), bool(b.get("clear")))}
            if a == "streetmap/measures":             # tape readings {id: "24' 6\""}
                vals = b.get("values") if isinstance(b.get("values"), dict) else {}
                return {"ok": True, "unreadable": ctl.street_measures(vals)}
            if a == "streetmap/photo":                # one photo's taps (none: remove it)
                taps = b.get("taps") if isinstance(b.get("taps"), list) else []
                return {"ok": True, "photo": ctl.street_photo(str(b.get("id", "photo")), b.get("w", 0),
                                                              b.get("h", 0), taps)}
            if a == "streetmap/apply":                # Use this map
                z = b.get("zones", True)
                if not isinstance(z, bool):
                    raise ValueError("zones must be true or false")
                return {"ok": True, **ctl.street_apply(z)}
            if a == "streetmap/reset":
                ctl.street_reset(str(b.get("what", "marks")))
                return {"ok": True}
            if a == "diag/exit":
                ctl.exit_diag()
                return {"ok": True}
            if a == "hologram/preview":
                return studio().preview(ctl, b)
            if a == "hologram/make":
                return {"ok": True, "job": studio().start(ctl, b)}
            if a == "hologram/cancel":
                return {"ok": True, "job": studio().cancel()}
            if a == "quit":
                threading.Thread(target=on_quit, daemon=True).start()
                return {"ok": True}
            raise KeyError(f"unknown action {a}")
    H.studio_box = studio_box
    return H


def main(argv=None):
    import argparse
    from .cli import COMMANDS_HELP
    ap = argparse.ArgumentParser(prog="python -m goveelights", description="Govee lights effects creator",
                                 epilog=COMMANDS_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    ap.add_argument("--port", type=int)
    ap.add_argument("--bind-ip", help="this PC's address on the lights network (if discovery finds nothing)")
    ap.add_argument("--log", help="log to this file (used when running in the background)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    background = sys.stdout is None or a.log
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        filename=a.log or (str(Path(__file__).resolve().parent.parent / "goveelights.log") if sys.stdout is None else None),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                        encoding="utf-8")       # device names can hold any character
    winconsole.disable_quickedit()             # a click in the console must not freeze logging
    winconsole.fine_sleep()
    cfg = Config(a.config) if a.config else Config()
    make_private(Path(cfg.path).parent)        # copied from Windows: secrets readable by everyone
    port = a.port or cfg.data["server"].get("port", 8080)
    try:
        srv = Server((cfg.data["server"].get("host", "0.0.0.0"), port), BaseHTTPRequestHandler)
    except OSError as e:
        msg = f"Port {port} is busy ({e}). Is the app already running? Open http://localhost:{port}/"
        log.error(msg)
        raise SystemExit(msg)
    store = PresetStore()
    try:
        migrate_presets(store)                 # older versions kept your presets in presets/
    except Exception:                          # noqa: BLE001 - never stop the app starting
        log.exception("preset migration failed")
    try:
        cfg.merge_house_layout()               # zones added to layouts/house.json since the import
    except Exception:                          # noqa: BLE001
        log.exception("house layout merge failed")
    ctl = Controller(cfg, a.bind_ip or "", presets=store)
    auth = Auth(Path(os.environ.get("GOVEE_AUTH", Path(cfg.path).with_name("govee_auth.json"))))
    auth.hosts = list(cfg.data["server"].get("hosts", []))    # extra home names for this PC
    done = threading.Event()

    def quit_(*_):
        if done.is_set():
            return
        done.set()
        log.info("shutting down, releasing lights to the Govee app")
        for st in getattr(srv.RequestHandlerClass, "studio_box", None) or []:
            st.stop()                          # a clip being made in the background
        ctl.shutdown()
        threading.Thread(target=srv.shutdown, daemon=True).start()

    srv.RequestHandlerClass = make_handler(ctl, quit_, auth)
    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), quit_)
    winconsole.on_console_close(quit_)         # closing the window ends us before SIGBREAK runs
    urls = "\n".join(f"      http://{ip}:{port}/" for ip in lan_ips())
    banner = (f"\n  Govee lights creator running.\n  On this PC:  http://localhost:{port}/\n"
              f"  On your phone (same network):\n{urls}\n  Config: {cfg.path}\n"
              f"  Ctrl+C to stop (lights are released to the Govee app).\n")
    log.info("listening on port %d", port)
    if not background:
        print(banner, flush=True)
    try:
        srv.serve_forever(poll_interval=0.5)
    finally:
        quit_()
        ctl.lan.close()
    return 0
