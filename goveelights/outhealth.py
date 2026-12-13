"""What actually reaches the lights, per box, in plain words (More -> Output health).

The render loop and the output report here as they work; nothing in this module sends
anything or changes a frame, so it can never make the lights worse.

* Frame pacing (the whole house): when each send round went out, how far apart the
  rounds were (the average and the jitter), how many came late, and how far apart the
  first and the last box got the same frame (the "spread": coordinated effects land
  together only if it is a few ms at most).
* Per box: frames sent, frames skipped because nothing changed (the output resends an
  unchanged frame once a second, which saves Wi-Fi airtime), UDP send errors, frames the
  protocol rejected, and what the self-heal loop's status polls saw: answered or not,
  how long the answer took, and when the box had to be re-taken.

Govee boxes don't report their Wi-Fi signal or the frames they lost, so a weak signal
shows up here the only way it can: status answers that are slow or missing. If a box's
status reply ever carries a signal field (some firmware might), it is shown as well.

verdict() turns the numbers into one line per box ("Peak: smooth", "Accent: misses some
status checks: Wi-Fi signal weak at that corner?"), and report_lines() into the shareable
Diagnostics report (no full IPs or MACs: see mask_ip / mask_mac).
"""
from __future__ import annotations

import math
import statistics
import threading
import time
from collections import deque

WINDOW_S = 60.0              # "in the last minute"
POLLS_KEPT = 30              # status polls remembered per box (every 20 s: the last 10 minutes)
POLL_WINDOW_S = 600.0        # ... and only while they are this recent (the controller widens it to
                             # three heal intervals): when polling stops (Self-healing off, lights
                             # off, diagnostics, mapping) old misses must not keep a box red
ROUNDS_KEPT = 1200           # send rounds remembered (a minute at 20 fps)
SIGNAL_KEYS = ("rssi", "wifiRssi", "wifi_rssi", "signal", "wifiSignal")


def mask_ip(ip) -> str:
    """'192.168.1.37' -> '…37': enough to tell boxes apart, not where the house is."""
    s = str(ip or "")
    if not s:
        return "no IP"
    return "…" + s.rsplit(".", 1)[-1] if "." in s else "…" + s[-2:]


def mask_mac(mac) -> str:
    """'AA:BB:CC:DD:EE:FF:11:22' -> '…11:22' (the last two bytes)."""
    s = str(mac or "")
    parts = [x for x in s.replace("-", ":").split(":") if x]
    if len(parts) >= 3:
        return "…" + ":".join(parts[-2:]).upper()
    return "…" + s[-4:].upper() if len(s) > 4 else "…"


def fmt_secs(s: float) -> str:
    """3725 -> '1 h 2 min'."""
    s = max(0, int(s))
    if s < 90:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400 * 2:
        return f"{s // 3600} h {s % 3600 // 60} min"
    return f"{s // 86400} days"


def signal_of(status: dict | None):
    """A Wi-Fi signal value from a status reply, if the box sends one (dBm), else None."""
    for k in SIGNAL_KEYS:
        v = (status or {}).get(k)
        if isinstance(v, (int, float)) and math.isfinite(v):
            return round(float(v))
    return None


class _Box:
    __slots__ = ("secs", "polls", "last_error", "last_error_t", "last_sent", "signal", "last_reject")

    def __init__(self):
        self.secs: deque = deque()          # [second, sent, skipped, errors, rejected] per second with traffic
        self.polls: deque = deque(maxlen=POLLS_KEPT)   # (time, answered, latency_ms, needed_retry)
        self.last_error = ""
        self.last_error_t = 0.0
        self.last_sent = 0.0
        self.signal = None
        self.last_reject = ""               # why the protocol refused the last frame; cleared by a frame that went out


class OutputHealth:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.boxes: dict[str, _Box] = {}
        self.rounds: deque = deque(maxlen=ROUNDS_KEPT)   # (perf time of the send, spread ms, late)
        self.paced_at = None                              # the deadline of the last round (render-ahead)
        self.poll_window_s = POLL_WINDOW_S

    # ------------------------------------------------------------ recording
    def _box(self, mac: str) -> _Box:
        b = self.boxes.get(mac)
        if b is None:
            b = self.boxes[mac] = _Box()
        return b

    def _bucket(self, b: _Box, now: float) -> list:
        sec = int(now)
        if b.secs and b.secs[-1][0] == sec:
            return b.secs[-1]
        row = [sec, 0, 0, 0, 0]
        b.secs.append(row)
        while b.secs and b.secs[0][0] < sec - WINDOW_S:
            b.secs.popleft()
        return row

    def sent(self, mac: str):
        now = self.clock()
        with self.lock:
            b = self._box(mac)
            self._bucket(b, now)[1] += 1
            b.last_sent = now
            b.last_reject = ""                   # frames go out again (e.g. the bulb count was fixed)

    def skipped(self, mac: str):
        with self.lock:
            self._bucket(self._box(mac), self.clock())[2] += 1

    def error(self, mac: str, what: str):
        now = self.clock()
        with self.lock:
            b = self._box(mac)
            self._bucket(b, now)[3] += 1
            b.last_error, b.last_error_t = str(what)[:120], now

    def rejected(self, mac: str, what: str):
        with self.lock:
            b = self._box(mac)
            self._bucket(b, self.clock())[4] += 1
            b.last_reject = str(what)[:120]

    def poll(self, mac: str, answered: bool, latency_ms=None, retried: bool = False, status: dict | None = None):
        with self.lock:
            b = self._box(mac)
            b.polls.append((self.clock(), bool(answered), latency_ms if answered else None, bool(retried)))
            sig = signal_of(status)
            if sig is not None:
                b.signal = sig

    def send_round(self, at: float, spread_ms: float, late: bool = False):
        """One tick's frames went out at perf time `at`; the first and the last box were
        spread_ms apart; late: the frame was ready only after its moment."""
        with self.lock:
            self.rounds.append((at, spread_ms, bool(late)))

    def clear_rounds(self):
        """Lights off: the gap until the next lights-on is not a pacing problem."""
        with self.lock:
            self.rounds.clear()

    # ------------------------------------------------------------- reading
    def pacing(self, now_perf: float | None = None) -> dict:
        now_perf = time.perf_counter() if now_perf is None else now_perf
        with self.lock:
            rs = [r for r in self.rounds if now_perf - r[0] <= WINDOW_S]
        if len(rs) < 3:
            return {"rounds": len(rs), "interval_ms": None, "jitter_ms": None, "worst_ms": None,
                    "late": 0, "spread_ms": None, "spread_max_ms": None}
        iv = [(b[0] - a[0]) * 1000 for a, b in zip(rs, rs[1:])]
        iv = [x for x in iv if x < 2000]                 # a pause (lights off and on) is not jitter
        mean = statistics.fmean(iv) if iv else 0.0
        sp = [r[1] for r in rs]
        return {"rounds": len(rs), "interval_ms": round(mean, 2),
                "jitter_ms": round(statistics.pstdev(iv), 2) if len(iv) > 1 else 0.0,
                "worst_ms": round(max((abs(x - mean) for x in iv), default=0.0), 2),
                "late": sum(1 for r in rs if r[2]),
                "spread_ms": round(statistics.fmean(sp), 3), "spread_max_ms": round(max(sp), 3)}

    def box(self, mac: str, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        with self.lock:
            b = self.boxes.get(mac)
            if b is None:
                return {"sent": 0, "skipped": 0, "errors": 0, "rejected": 0, "polls": 0, "answered": 0,
                        "latency_ms": None, "latency_max_ms": None, "missed_in_a_row": 0, "signal": None,
                        "last_error": "", "last_reject": "", "since_sent_s": None}
            rows = [r for r in b.secs if r[0] >= now - WINDOW_S]
            polls = [p for p in b.polls if now - p[0] <= self.poll_window_s]
            rejected = sum(r[4] for r in rows)
            out = {"sent": sum(r[1] for r in rows), "skipped": sum(r[2] for r in rows),
                   "errors": sum(r[3] for r in rows), "rejected": rejected, "signal": b.signal,
                   "last_reject": b.last_reject if rejected else "",
                   "last_error": b.last_error if now - b.last_error_t < 15 * 60 else "",
                   "since_sent_s": round(now - b.last_sent, 1) if b.last_sent else None}
        lat = [p[2] for p in polls if p[1] and p[2] is not None]
        row = 0
        for p in reversed(polls):
            if p[1]:
                break
            row += 1
        out.update(polls=len(polls), answered=sum(1 for p in polls if p[1]),
                   retried=sum(1 for p in polls if p[1] and p[3]),
                   latency_ms=round(statistics.fmean(lat)) if lat else None,
                   latency_max_ms=max(lat) if lat else None, missed_in_a_row=row)
        return out


# ------------------------------------------------------------------ verdicts
SLOW_MS = 250          # a box this slow to answer a status poll on average is struggling
GOOD, WARN, BAD, IDLE = "good", "warn", "bad", "idle"


def verdict(name: str, b: dict, live: bool, reasserts_15min: int = 0, paused: bool = False,
            kind: str = "govee") -> tuple[str, str]:
    """(level, words) for one box. level: good | warn | bad | idle."""
    if kind == "wled":
        if not live:
            return IDLE, f"{name}: lights off, nothing to send"
        return (BAD, f"{name}: can't send to it ({b['last_error']}). Is it on the same network?") \
            if b["errors"] else (GOOD, f"{name}: frames going out (WLED)")
    if kind == "cloud":
        return IDLE, f"{name}: through the Govee cloud (a few colour changes a minute, no per-frame check)"
    if b["rejected"] and b.get("last_reject"):
        return BAD, f"{name}: the box refuses our frames ({b['last_reject']}). Check its bulb count in diagnostics."
    if b["errors"]:
        return BAD, f"{name}: sending fails ({b['last_error'] or 'network error'}). Is this computer on the same network?"
    if not live:
        return IDLE, f"{name}: lights off, nothing to send"
    if b["missed_in_a_row"] >= 2:
        return BAD, f"{name}: not answering. Switched off at the plug, or out of Wi-Fi range?"
    if paused:
        return WARN, f"{name}: its status keeps changing on its own, so self-healing stopped re-taking it"
    if reasserts_15min >= 2:
        return WARN, (f"{name}: dropped out {reasserts_15min} times in 15 minutes and was taken back. "
                      "Power blips or a weak Wi-Fi signal?")
    sig = b.get("signal")
    if sig is not None and sig <= -75:
        return WARN, f"{name}: weak Wi-Fi signal ({sig} dBm). Frames may drop."
    missed = b["polls"] - b["answered"]
    if b["polls"] >= 3 and missed / b["polls"] >= 0.2:
        return WARN, (f"{name}: missed {missed} of the last {b['polls']} status checks. "
                      "Wi-Fi signal weak at that corner?")
    if b["latency_ms"] is not None and b["latency_ms"] >= SLOW_MS:
        return WARN, f"{name}: slow to answer ({b['latency_ms']} ms). Wi-Fi signal weak or the network busy?"
    if missed or b.get("retried"):
        return GOOD, f"{name}: smooth (missed a status check now and then, which is normal under load)"
    return GOOD, f"{name}: smooth"


def pacing_verdict(p: dict, fps: float, gov: dict | None = None, live: bool = True) -> tuple[str, str]:
    """(level, words) for the whole house's frame timing."""
    if not live:
        return IDLE, "Lights off: no frames going out."
    if p.get("interval_ms") is None:
        return IDLE, "Just started: measuring…"
    gov = gov or {}
    want = 1000.0 / max(1.0, float(gov.get("fps") or fps))
    if gov.get("slowed"):
        return WARN, (f"This computer is busy, so frames go out at {gov['fps']:g} fps instead of "
                      f"{gov['configured_fps']:g} ({gov.get('reason') or 'catching up'}).")
    late_share = p["late"] / max(1, p["rounds"])
    if late_share > 0.05 or p["worst_ms"] > want * 0.5:
        return WARN, (f"Frames are uneven: every {p['interval_ms']:.0f} ms on average, but some "
                      f"{p['worst_ms']:.0f} ms off. Something else on this computer is busy.")
    if (p["spread_max_ms"] or 0) > 10:
        return WARN, (f"The boxes get each frame up to {p['spread_max_ms']:.0f} ms apart, "
                      "enough to see on fast effects.")
    return GOOD, (f"Even: a frame every {p['interval_ms']:.1f} ms (±{p['jitter_ms']:.1f} ms); this computer "
                  f"sends it to every box within {max(0.1, p['spread_max_ms']):.1f} ms of each other.")
