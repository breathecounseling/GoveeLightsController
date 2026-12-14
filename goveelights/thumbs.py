"""Preview tiles (the little animated houses in the pickers) without stealing the house's frames.

The tiles are drawn by the real engine code. Python runs one thread at a time per process, so
a tile drawn in the app's own process while the engine draws the house makes the house frame
late: the picker used to stall the lights. So:

- Tiles (and the "how heavy is this look" timing) are drawn in a HELPER PROCESS
  (`python -m goveelights.thumbs`, started the first time a tile is wanted, at a lower
  priority, gone after IDLE_S unused or when the app stops). It has its own Python, so it
  draws on another processor core while the engine keeps its pace. It gets the house
  layout once per layout change and each job's scene, palettes and master colour.
- If the helper can't start (or dies), tiles are drawn on ONE low-priority thread in this
  process instead, a frame at a time and only in the gaps between the engine's frames:
  before each tile frame it looks at the engine (Engine.busy / next_wake / frame_cond) and
  starts only when the frame fits before the engine's next one, or at the very start of a
  fresh gap; it sleeps YIELD_S after each frame and backs off if the engine is late.

Every job goes through one queue (Worker): identical requests share one drawing, and a job
nobody waits for any more is dropped. Finished tiles are kept in a small cache (Cache) by the
controller, keyed by the house layout and colours."""
from __future__ import annotations

import collections
import itertools
import logging
import os
import pickle
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("goveelights")


FALLBACK = object()                      # a job yields this when the helper failed and it draws here instead


class _Job:
    __slots__ = ("fn", "key", "done", "result", "error", "waiting", "paced", "slot")

    def __init__(self, fn, key, paced=True):
        self.fn, self.key, self.paced, self.slot = fn, key, paced, None   # paced: a bool, or asked each frame

        self.done = threading.Event()
        self.result = self.error = None
        self.waiting = 1                 # requests waiting for it; 0: nobody wants it any more

    def is_paced(self) -> bool:
        return bool(self.paced()) if callable(self.paced) else bool(self.paced)


class Worker:
    """One thread that runs drawing jobs a frame at a time, between the engine's frames.

    A job is a function returning a generator: it yields after each frame it draws and
    returns the finished result (StopIteration.value)."""

    YIELD_S = 0.002          # after each tile frame: let the web server and the engine in
    BACKOFF_S = 0.08         # the engine just had a late frame: leave it alone this long
    MARGIN_S = 0.004         # a tile frame must end this long before the engine's next frame
    MAX_WAIT_S = 0.5         # never hold one tile frame back longer than this (a stalled engine)

    def __init__(self, engine_fn):
        self.engine_fn = engine_fn            # () -> the Engine drawing the house now (or None)
        self._cv = threading.Condition()
        self._jobs: collections.deque[_Job] = collections.deque()
        self._running: dict = {}              # key -> job, queued or being drawn
        self._thread: threading.Thread | None = None
        self._closed = False
        self.stats = {"jobs": 0, "frames": 0, "backoffs": 0, "dropped": 0}

    def close(self):
        """Stop the thread (jobs still queued are answered with an error)."""
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    # ------------------------------------------------------------------ requests
    def run(self, fn, key=None, timeout: float = 60.0, paced: bool | Callable[[], bool] = True):
        """Draw fn() on the worker and wait for the result (raises what the job raised).
        paced=False: the job doesn't draw here (it hands the work to the helper process); a function
        is asked before each frame (the helper can stop part way through a job)."""
        with self._cv:
            job = self._running.get(key) if key is not None else None
            if job is not None:
                job.waiting += 1
            else:
                job = _Job(fn, key, paced)
                if key is not None:
                    self._running[key] = job
                self._jobs.append(job)
                self._start()
                self._cv.notify()
        try:
            if not job.done.wait(timeout):
                raise TimeoutError("the preview took too long; try again")
        finally:
            with self._cv:
                job.waiting -= 1
        if job.error is not None:
            raise job.error
        return job.result

    def submit(self, fn, key=None, paced: bool | Callable[[], bool] = True, slot=None):
        """Draw fn() on the worker without waiting (its result is for the job's own use).
        slot: a newer job for the same slot replaces one still waiting (only the latest
        draft of a look being dragged about is timed)."""
        with self._cv:
            if key is not None and key in self._running:
                return
            if slot is not None:
                for old in [j for j in self._jobs if getattr(j, "slot", None) == slot]:
                    self._jobs.remove(old)
                    if old.key is not None and self._running.get(old.key) is old:
                        del self._running[old.key]
                    old.error = RuntimeError("replaced by a newer one")
                    old.done.set()
            job = _Job(fn, key, paced)
            job.slot = slot
            if key is not None:
                self._running[key] = job
            self._jobs.append(job)
            self._start()
            self._cv.notify()

    def _start(self):
        self._closed = False
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="thumbs", daemon=True)
            self._thread.start()

    # ------------------------------------------------------------------ the thread
    def _loop(self):
        while True:
            with self._cv:
                while not self._jobs and not self._closed:
                    if not self._cv.wait(60):
                        if not self._jobs:          # idle a minute: the thread ends, the next job starts one
                            self._thread = None
                            return
                if self._closed:
                    for job in self._jobs:
                        job.error = ValueError("the app is stopping")
                        job.done.set()
                    self._jobs.clear()
                    self._thread = None
                    return
                job = self._jobs.popleft()
            try:
                if job.waiting <= 0:                # the phone that asked has gone (timed out)
                    self.stats["dropped"] += 1
                    continue
                self._draw(job)
            except Exception as e:                   # noqa: BLE001 - a bad scene answers its request
                job.error = e
            finally:
                with self._cv:
                    if job.key is not None and self._running.get(job.key) is job:
                        del self._running[job.key]
                job.done.set()

    def _draw(self, job: _Job):
        gen = job.fn()
        est = 0.0
        self.stats["jobs"] += 1
        while True:
            paced = job.is_paced()            # asked each frame: the helper can stop mid-job
            if paced:
                self._pace(est)
            t = time.perf_counter()
            try:
                got = next(gen)
            except StopIteration as stop:
                job.result = stop.value
                return
            if got is FALLBACK:               # the helper failed: what follows is drawn here, from a fresh estimate
                est = 0.0
                continue
            cost = time.perf_counter() - t
            est = cost if est <= 0 else est + 0.3 * (cost - est)
            self.stats["frames"] += 1
            if paced:
                time.sleep(self.YIELD_S)

    def _pace(self, est: float):
        """Wait until a frame costing about `est` seconds fits between the engine's frames.

        It fits when it ends MARGIN_S before the engine's next frame starts. A frame too big
        for what is left of a gap waits for the next gap and starts the moment the engine
        finishes its frame, so it overlaps the house's next frame as little as it can (a
        tile frame of a whole six-layer look can be as long as a gap)."""
        e = self.engine_fn()
        if e is None or not getattr(e, "_run", False):
            return                                   # no render loop (tests, tools): draw at once
        end = time.perf_counter() + self.MAX_WAIT_S
        late = e.stats.get("late", 0)
        seq = getattr(e, "frame_seq", 0)
        while time.perf_counter() < end:
            if e.stats.get("late", 0) != late:       # the house just missed a frame: back off
                late = e.stats.get("late", 0)
                self.stats["backoffs"] += 1
                time.sleep(self.BACKOFF_S)
                seq = getattr(e, "frame_seq", 0)
                continue
            if getattr(e, "busy", False):
                time.sleep(0.0005)
                continue
            room = getattr(e, "next_wake", 0.0) - time.perf_counter()
            if room > est + self.MARGIN_S:
                return                               # it fits before the engine's next frame
            if getattr(e, "frame_seq", 0) != seq:
                return                               # the start of a fresh gap: the most room there is
            cond = getattr(e, "frame_cond", None)
            if cond is None:
                time.sleep(0.001)
                continue
            with cond:                               # sleep until the engine finishes its next frame
                cond.wait_for(lambda: e.frame_seq != seq or not e._run, timeout=0.2)


class Cache:
    """Finished tiles, least recently used dropped first (at most `size`)."""

    def __init__(self, size: int = 400):
        self.size = size
        self._d: collections.OrderedDict = collections.OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            v = self._d.get(key)
            if v is not None:
                self._d.move_to_end(key)
            return v

    def put(self, key, value):
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.size:
                self._d.popitem(last=False)

    def clear(self):
        with self._lock:
            self._d.clear()

    def __len__(self):
        return len(self._d)


# ---------------------------------------------------------------------- the drawing itself
def tile(spec: dict, layout, palettes: dict):
    """A tile: spec {"scene", "look", "frames", "fps", "warm"} -> {"fps", "frames": [hex...]}.
    A generator: it yields after each frame it draws (see Worker)."""
    from .scene import Scene
    sc = Scene.from_dict(spec["scene"], palettes)
    look, frames, fps = spec["look"], int(spec["frames"]), float(spec["fps"])
    out = []
    start = 2.0
    if spec.get("warm", True) and any(layer.gen.frame for layer in sc.layers):
        # effects with memory (tree lighting up, snow piling, fireworks) start empty:
        # let them run a few seconds first so the preview shows them in full swing
        start = 6.0
        for k in range(40):
            sc.render(k * 0.15, layout, look)
            yield
    for k in range(frames):
        cols = sc.render(start + k / fps, layout, look)
        out.append("".join(f"{int(c[0] * 255 + .5):02x}{int(c[1] * 255 + .5):02x}{int(c[2] * 255 + .5):02x}"
                           for c in cols))
        yield
    return {"fps": fps, "frames": out}


def clock() -> float:
    """What a look's frames are timed with: this thread's CPU time where it is fine-grained
    (Linux, macOS), else perf_counter (Windows counts thread time in 15.6 ms steps)."""
    return time.perf_counter() if os.name == "nt" else time.thread_time()


def cost(spec: dict, layout, palettes: dict):
    """How heavy a look is: spec {"scene", "look", "n"} -> ms of CPU per frame (the average
    of n frames from 2 s in, at 20 fps). A generator, like tile()."""
    from .scene import Scene
    sc = Scene.from_dict(spec["scene"], palettes)
    n = max(1, int(spec.get("n", 10)))
    spent = 0.0
    for i in range(n):
        c0 = clock()
        sc.render(2.0 + i / 20.0, layout, spec["look"])
        spent += clock() - c0
        yield
    return round(spent / n * 1000.0, 2)


JOBS = {"tile": tile, "cost": cost}


def drain(gen):
    """Run one of the generators above to the end; its result."""
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value


# ---------------------------------------------------------------------- the helper process
class ChildError(RuntimeError):
    """The helper process isn't there (didn't start, or stopped): draw here instead."""


def _send_msg(f, obj):
    b = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    f.write(struct.pack(">I", len(b)) + b)
    f.flush()


def _read_msg(f):
    head = f.read(4)
    if len(head) < 4:
        return None
    n = struct.unpack(">I", head)[0]
    body = f.read(n)
    if len(body) < n:
        return None
    return pickle.loads(body)                      # our own child/parent only: trusted


class Child:
    """The helper process that draws tiles on another core (python -m goveelights.thumbs).

    call() sends one job and waits for its answer; the process starts on first use, gets the
    layout again whenever its fingerprint changes, and stops after IDLE_S unused. If it
    can't start or dies, call() raises ChildError and it isn't tried again for RETRY_S."""

    IDLE_S = 600.0
    RETRY_S = 60.0
    START_S = 20.0                                 # a slow Pi importing the effects for the first time

    def __init__(self):
        self._lock = threading.Lock()
        self._p: subprocess.Popen | None = None
        self._pending: dict = {}
        self._ids = itertools.count(1)
        self._layout_sig = None
        self._broken_until = 0.0
        self._used = 0.0
        self._stop = threading.Event()
        self.stats = {"started": 0, "jobs": 0, "failed": 0}

    def available(self) -> bool:
        return time.monotonic() >= self._broken_until and bool(sys.executable)

    def _start(self):
        root = str(Path(__file__).resolve().parent.parent)
        env = {**os.environ, "PYTHONPATH": root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")}
        flags = 0
        if os.name == "nt":                         # no console window; below the app in priority
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        p = subprocess.Popen([sys.executable, "-m", "goveelights.thumbs"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, cwd=root, env=env, creationflags=flags)
        self._p, self._layout_sig = p, None
        self.stats["started"] += 1
        threading.Thread(target=self._reader, args=(p,), name="thumbs-reader", daemon=True).start()
        threading.Thread(target=self._idle_watch, args=(p,), name="thumbs-idle", daemon=True).start()

    def call(self, kind: str, spec: dict, layout, sig: str, palettes: dict, timeout: float = 60.0):
        if not self.available():
            raise ChildError("helper process unavailable")
        job = _Job(None, None)
        with self._lock:
            try:
                if self._p is None or self._p.poll() is not None:
                    self._start()
                if self._layout_sig != sig:
                    _send_msg(self._p.stdin, ("layout", sig, layout))
                    self._layout_sig = sig
                jid = next(self._ids)
                self._pending[jid] = job
                self._used = time.monotonic()
                _send_msg(self._p.stdin, (kind, jid, sig, spec, palettes))
            except (OSError, ValueError, pickle.PicklingError) as e:
                self._broke(f"could not reach the helper process: {e}")
                raise ChildError(str(e)) from e
        if not job.done.wait(max(timeout, self.START_S)):
            raise TimeoutError("the preview took too long; try again")
        if isinstance(job.error, ChildError):
            raise job.error
        if job.error is not None:
            raise ValueError(job.error)
        self.stats["jobs"] += 1
        return job.result

    def _reader(self, p: subprocess.Popen):
        try:
            while True:
                msg = _read_msg(p.stdout)
                if msg is None:
                    break
                jid, ok, val = msg
                job = self._pending.pop(jid, None)
                if job is None:
                    continue
                if ok:
                    job.result = val
                else:
                    job.error = val
                job.done.set()
        except (OSError, ValueError, EOFError, pickle.UnpicklingError, struct.error):
            pass
        for f in (p.stdin, p.stdout):                # it has gone: tidy its pipes and its exit status
            try:
                f.close()
            except (OSError, ValueError):
                pass
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            pass
        with self._lock:
            if self._p is p:
                self._p = None
                if not self._stop.is_set() and self._pending:
                    self._broke("the helper process stopped")
            for job in list(self._pending.values()):
                job.error = ChildError("the helper process stopped")
                job.done.set()
            self._pending.clear()

    def _broke(self, why: str):
        self.stats["failed"] += 1
        self._broken_until = time.monotonic() + self.RETRY_S
        log.warning("preview tiles: %s; drawing them in the app for a minute", why)
        p, self._p = self._p, None
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass

    def _idle_watch(self, p: subprocess.Popen):
        while not self._stop.wait(30.0):
            with self._lock:
                if self._p is not p:
                    return
                if not self._pending and time.monotonic() - self._used > self.IDLE_S:
                    self._p = None
                    _close(p)
                    return

    def close(self):
        self._stop.set()
        with self._lock:
            p, self._p = self._p, None
        if p is not None:
            _close(p)


def _close(p: subprocess.Popen):
    try:
        p.stdin.close()                             # the child ends at end of input
        p.wait(2)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        try:
            p.kill()
            p.wait(2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        p.stdout.close()                            # the reader thread sees the end and stops
    except (OSError, ValueError):
        pass


class Tiles:
    """What the controller uses: run a job (tile() or cost()) in the helper process, or here
    between the engine's frames when there is no helper."""

    def __init__(self, engine_fn, process: bool = True):
        self.worker = Worker(engine_fn)
        self.child = Child() if process else None

    def _job(self, kind, spec, layout, sig, palettes):
        child = self.child

        def job():
            if child is not None and child.available():
                try:
                    return child.call(kind, spec, layout, sig, palettes)
                except ChildError:
                    yield FALLBACK          # the worker paces from here on (available() is now False)
            return (yield from JOBS[kind](spec, layout, palettes))
        return job, lambda: not (child is not None and child.available())

    def run(self, kind, spec, layout, sig, palettes, key=None):
        fn, paced = self._job(kind, spec, layout, sig, palettes)
        return self.worker.run(fn, key=key, paced=paced)

    def submit(self, kind, spec, layout, sig, palettes, key=None, then=None, slot=None):
        """Run a job without waiting; then(result) is called with its result. A newer job
        for the same slot replaces one still waiting."""
        job, paced = self._job(kind, spec, layout, sig, palettes)

        def fn():
            res = yield from job()
            if then is not None:
                then(res)
            return res
        self.worker.submit(fn, key=key, paced=paced, slot=slot)

    def close(self):
        self.worker.close()
        if self.child is not None:
            self.child.close()


def _child_main():
    """python -m goveelights.thumbs: the helper process (reads jobs on stdin, answers on stdout)."""
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr                        # a stray print must not break the answers
    try:
        if hasattr(os, "nice"):
            os.nice(5)                             # the app (and its engine) first
    except OSError:
        pass
    layouts: dict = {}
    while True:
        msg = _read_msg(inp)
        if msg is None:
            return
        if msg[0] == "layout":
            layouts = {msg[1]: msg[2]}
            continue
        kind, jid, sig, spec, palettes = msg
        try:
            res = drain(JOBS[kind](spec, layouts[sig], palettes))
            _send_msg(out, (jid, True, res))
        except Exception as e:                     # noqa: BLE001 - one bad scene answers its job
            _send_msg(out, (jid, False, f"{e}" or type(e).__name__))


if __name__ == "__main__":
    _child_main()
