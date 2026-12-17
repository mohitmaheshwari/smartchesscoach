"""A small pool of Stockfish engines, so a Watch build can judge many positions at once.

2026-12-09, Mohit: a press on Watch should be ready in about a minute. One Threads=1
engine judged positions one after another (28 s to screen an 80-ply game, 33-44 s to
play the stop lines). Every position and every candidate is independent, so each
runs on its own engine. Each engine keeps Threads=1, as before.
"""
from __future__ import annotations

import queue
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, List

import chess.engine


class EnginePool:
    def __init__(self, engines: List[chess.engine.SimpleEngine]):
        if not engines:
            raise ValueError("an engine pool needs at least one engine")
        self.engines = list(engines)
        self.size = len(self.engines)
        self._free: "queue.Queue[chess.engine.SimpleEngine]" = queue.Queue()
        for e in self.engines:
            self._free.put(e)
        self.executor = ThreadPoolExecutor(self.size, thread_name_prefix="watch-engine")

    @contextmanager
    def engine(self) -> Iterator[chess.engine.SimpleEngine]:
        """Borrow one engine; it goes back when the block ends."""
        e = self._free.get()
        try:
            yield e
        finally:
            self._free.put(e)

    def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        """fn(engine, *args) on a borrowed engine, its hash cleared first.

        Without the clear, a job's lines depended on which jobs that engine ran before, so
        the same game gave different stops on two builds (measured 2026-12-16, G-S10-11:
        stops at plies 53 and 95 came and went between two runs of the same rows). Step 8
        rule: Threads=1, cleared hash, fixed depth, so a chess fact is repeatable."""
        with self.engine() as e:
            try:
                e.configure({"Clear Hash": None})
            except Exception:  # noqa: BLE001 - an engine without the button still answers
                pass
            return fn(e, *args)

    def submit(self, fn: Callable[..., Any], *args: Any):
        return self.executor.submit(self.run, fn, *args)

    def map(self, fn: Callable[..., Any], items: Iterable[Any]) -> List[Any]:
        """[fn(engine, item) for item in items], in order, on all engines at once."""
        return [f.result() for f in [self.submit(fn, it) for it in items]]

    def close(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)
        for e in self.engines:
            try:
                e.quit()
            except Exception:  # noqa: BLE001
                pass
