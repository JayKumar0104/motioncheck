"""Progress, cancellation, time budget and coverage accounting (SPEC 7, A6).

A stage plans a number of units, then counts each unit as done, unresolved (evaluated, undecided) or skipped (not
evaluated: budget, cancellation or a stage failure). The run is complete only when no planned unit was skipped and
no stage failed; anything else is partial, and the result says so in every output.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time


class Cancelled(Exception):
    """Raised inside a stage when the run must stop (cancel request or budget)."""


class Control:
    """Cancellation token + time budget, polled between units of work."""

    def __init__(self, budget_s=None, cancel_file=None):
        self.t0 = time.monotonic()
        self.budget_s = budget_s
        self.cancel_file = cancel_file
        self._event = threading.Event()
        self.reason = None

    def cancel(self, reason="cancelled"):
        if not self._event.is_set():
            self.reason = reason
            self._event.set()

    def elapsed(self):
        return time.monotonic() - self.t0

    def remaining(self):
        if self.budget_s is None:
            return None
        return self.budget_s - self.elapsed()

    def stopped(self):
        if self._event.is_set():
            return True
        if self.budget_s is not None and self.elapsed() > self.budget_s:
            self.cancel(f"time budget of {self.budget_s:g} s exhausted")
            return True
        if self.cancel_file and os.path.exists(self.cancel_file):
            self.cancel(f"cancel file {self.cancel_file} present")
            return True
        return False

    def check(self):
        if self.stopped():
            raise Cancelled(self.reason)

    def install_signal_handlers(self):
        def handler(signum, _frame):
            self.cancel(f"signal {signal.Signals(signum).name}")
        for s in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(s, handler)
            except (ValueError, OSError):      # not the main thread
                pass


class Stage:
    def __init__(self, name, title):
        self.name, self.title = name, title
        self.status = "pending"            # pending | running | done | partial | skipped | failed
        self.planned = 0
        self.done = 0
        self.unresolved = 0
        self.skipped = 0
        self.seconds = 0.0
        self.notes = []
        self.errors = []
        self._t = None

    def to_json(self):
        return {"stage": self.name, "title": self.title, "status": self.status, "planned": self.planned,
                "done": self.done, "unresolved": self.unresolved, "skipped": self.skipped,
                "seconds": round(self.seconds, 3), "notes": list(self.notes), "errors": list(self.errors)}


class Progress:
    """Collects stage coverage and emits progress events (text or JSON lines) on a stream (stderr)."""

    def __init__(self, mode="text", stream=None, control=None, min_interval_s=0.5):
        self.mode = mode                     # text | jsonl | none
        self.stream = stream or sys.stderr
        self.control = control or Control()
        self.stages = []
        self.current = None
        self._last = 0.0
        self.min_interval_s = min_interval_s
        self.listeners = []                  # callables(event dict): the integration adapter hooks in here

    # -- stages
    def begin(self, name, title, planned=0):
        st = Stage(name, title)
        st.status, st.planned, st._t = "running", int(planned), time.monotonic()
        self.stages.append(st)
        self.current = st
        self._emit({"event": "stage_begin", "stage": name, "title": title, "planned": st.planned}, force=True)
        return st

    def plan(self, n):
        self.current.planned += int(n)

    def tick(self, n=1, unresolved=0):
        st = self.current
        st.done += n
        st.unresolved += unresolved
        now = time.monotonic()
        if now - self._last >= self.min_interval_s:
            self._emit({"event": "progress", "stage": st.name, "done": st.done, "planned": st.planned,
                        "unresolved": st.unresolved})

    def end(self, status=None, note=None):
        st = self.current
        st.seconds = time.monotonic() - st._t
        if note:
            st.notes.append(note)
        left = max(0, st.planned - st.done)
        if status is None:
            status = "done" if left == 0 else "partial"
        if status in ("partial", "skipped", "failed") and left:
            st.skipped += left
        st.status = status
        self._emit({"event": "stage_end", "stage": st.name, "status": status, "done": st.done,
                    "planned": st.planned, "unresolved": st.unresolved, "skipped": st.skipped,
                    "seconds": round(st.seconds, 3)}, force=True)
        self.current = None

    def skip(self, name, title, planned, why):
        st = Stage(name, title)
        st.status, st.planned, st.skipped = "skipped", int(planned), int(planned)
        st.notes.append(why)
        self.stages.append(st)
        self._emit({"event": "stage_skipped", "stage": name, "title": title, "why": why}, force=True)

    def fail(self, error):
        st = self.current
        st.errors.append(error)
        self.end("failed")

    # -- output
    def _emit(self, ev, force=False):
        now = time.monotonic()
        if not force and now - self._last < self.min_interval_s:
            return
        self._last = now
        ev = {"t": round(self.control.elapsed(), 3), **ev}
        for fn in self.listeners:
            try:
                fn(dict(ev))
            except Exception:  # noqa: BLE001 - a listener never breaks the scan
                pass
        if self.mode == "none":
            return
        if self.mode == "jsonl":
            self.stream.write(json.dumps(ev) + "\n")
        else:
            e = ev["event"]
            if e == "stage_begin":
                self.stream.write(f"[{ev['t']:7.1f}s] {ev['title']}" + (f" ({ev['planned']})" if ev["planned"] else "")
                                  + "\n")
            elif e == "progress":
                self.stream.write(f"[{ev['t']:7.1f}s]   {ev['stage']}: {ev['done']}/{ev['planned']}\n")
            elif e == "stage_end" and ev["status"] != "done":
                self.stream.write(f"[{ev['t']:7.1f}s]   {ev['stage']}: {ev['status'].upper()} "
                                  f"({ev['done']}/{ev['planned']} done, {ev['skipped']} not evaluated)\n")
            elif e == "stage_skipped":
                self.stream.write(f"[{ev['t']:7.1f}s] {ev['title']}: SKIPPED ({ev['why']})\n")
        try:
            self.stream.flush()
        except Exception:  # noqa: BLE001
            pass

    def coverage(self):
        stages = [s.to_json() for s in self.stages]
        planned = sum(s["planned"] for s in stages)
        done = sum(s["done"] for s in stages)
        skipped = sum(s["skipped"] for s in stages)
        unresolved = sum(s["unresolved"] for s in stages)
        failed = [s["stage"] for s in stages if s["status"] == "failed"]
        not_done = [s["stage"] for s in stages if s["status"] in ("partial", "skipped", "failed")]
        complete = not not_done and skipped == 0
        return {"complete": complete, "planned_units": planned, "evaluated_units": done, "skipped_units": skipped,
                "unresolved_units": unresolved,
                "evaluated_fraction": round(done / planned, 4) if planned else 1.0,
                "incomplete_stages": not_done, "failed_stages": failed, "stages": stages}
