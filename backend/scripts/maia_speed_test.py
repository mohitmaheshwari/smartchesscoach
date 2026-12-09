"""How fast is the human-like opponent on this machine? Read-only.

    docker exec chess-coach-backend python scripts/maia_speed_test.py

Touches no database and no setting, and turns nothing on. It is its own
process, so it loads its own copy of the model (about 0.6 GB) for the half
minute it runs, and leaves the running backend alone.

Times the whole reply a student would wait for: Maia's move, then the same
safeguards as the ordinary opponent (a full-strength engine check).
"""
from __future__ import annotations

import asyncio
import os
import random
import sys
import time

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FLAG = "PWC_HUMAN_OPPONENT_USERS"
MOVES = 60
AT_ONCE = 8


def memory_mb():
    try:
        with open("/proc/self/status") as f:
            return round(int(next(x for x in f if x.startswith("VmRSS")).split()[1]) / 1024)
    except (OSError, StopIteration):
        return None


def line(name, times):
    times = sorted(times)
    print(f"{name:<28} middle {times[len(times) // 2]:.3f}s   "
          f"slowest 1 in 20 {times[int(len(times) * .95)]:.3f}s   worst {times[-1]:.3f}s")


async def main() -> int:
    from coach_play import human_opponent as maia
    from coach_play.coach_opponent import PedagogicalOpponent

    os.environ[FLAG] = "speed-test"  # this process only
    print(f"cores {os.cpu_count()}   memory before {memory_mb()} MB   "
          f"model {os.environ.get('MAIA2_MODEL_PATH') or 'NOT SET'}")
    started = time.perf_counter()
    if not maia.warm():
        print("FAIL: Maia did not load. The site would keep using today's opponent.")
        return 1
    print(f"load {time.perf_counter() - started:.1f}s   memory after {memory_mb()} MB")

    opponent = PedagogicalOpponent(user_rating=1000)
    board, rng, thinking, checking, replaced = chess.Board(), random.Random(1), [], [], 0
    for _ in range(MOVES):
        if board.is_game_over():
            board = chess.Board()
        started = time.perf_counter()
        choice = maia.choose_move(board.fen(), 1000, 1000, rng)
        thought = time.perf_counter()
        safe = opponent._safeguarded(board.fen(), choice["san"])
        checking.append(time.perf_counter() - thought)
        thinking.append(thought - started)
        replaced += safe != choice["san"]
        board.push_san(safe)
    line("Maia's move", thinking)
    line("the safeguards", checking)
    line("whole reply", [a + b for a, b in zip(thinking, checking)])
    print(f"the safeguards replaced {replaced} of {MOVES} moves")

    async def one():
        began = time.perf_counter()
        got = await maia.move_in_time(chess.STARTING_FEN, 1000, 1000)
        return time.perf_counter() - began, got is not None

    results = await asyncio.gather(*(one() for _ in range(AT_ONCE)))
    line(f"{AT_ONCE} students at once (Maia)", [r[0] for r in results])
    print(f"answered in time: {sum(r[1] for r in results)} of {AT_ONCE} "
          f"(the rest would get today's opponent)   memory {memory_mb()} MB")
    return 0


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)  # the shared engine's threads would otherwise keep it open
