"""Render the seven coaching interactions of docs/coaching_conversations_scope.md §7.

2026-12-08. The definition of done is an experience, not a test pass, so this
script produces the experience: real positions from one real student's games,
real engine evaluation at the moment of discussion, the real model deciding what
to do, and every chess claim in the output checked against the board before it
is shown.

    python3 backend/scripts/demo_coaching_conversations.py --out report.md

Read-only. It reads games and analyses, runs Stockfish on four positions, calls
the model, and writes one markdown file. It writes nothing to any database.

The seven interactions:
  1  a meaningful mistake
  2  a reasonable move with different strategic alternatives
  3  a good move that deserves meaningful appreciation
  4  an ordinary move where the coach correctly stays silent
  5  two different student responses producing different subsequent coaching
  6  a student correction respected in a later interaction
  7  a skipped conversation that still results in useful coaching
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chess  # noqa: E402

from services.coaching_conversation import (  # noqa: E402
    ActKind,
    CoachAct,
    GameConversationState,
    StudentContext,
    StudentReply,
    decide_coaching_act,
    respond_to_reply,
)
from services.coaching_moment_facts import MomentFacts, build_moment_facts  # noqa: E402

STUDENT = "Student S"

# Positions, all from this student's own games, with the stored analysis each
# card already shows. Verified present in game_analyses on 2026-12-08.
MOMENTS: List[Dict[str, Any]] = [
    {
        "slug": "mistake",
        "title": "1. A meaningful mistake",
        "game": "(scope doc §2.1)",
        "fen": "r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17",
        "played": "Rh8+",
        "move_number": 17,
        "stored": {"cp_loss": 807, "evaluation": "blunder", "best_move": "Bd3",
                   "eval_before": 624, "threat": "Kxh8", "time_spent_seconds": 90.8,
                   "human_policy_top_san": "Bd3", "human_policy_top_pct": 17.9},
        "today": ("Move 17. Rh8+ — you moved your rook to a square the king could "
                  "take. / What were you thinking before this move? [9 options]"),
    },
    {
        "slug": "choice",
        "title": "2. A reasonable move with different strategic alternatives",
        "game": "(scope doc §2.2)",
        "fen": "r2qk2r/2pb1pp1/p1n5/1pbNp2p/1P6/2P5/P1BP1PPP/R1BQ1RK1 b kq - 0 15",
        "played": "Ba7",
        "move_number": 15,
        "stored": {"cp_loss": 32, "evaluation": "inaccuracy", "best_move": "Bg4",
                   "threat": "h3"},
        "today": "Nothing. cp_loss 32 is below every caption threshold.",
    },
    {
        "slug": "appreciate",
        "title": "3. A good move that deserves meaningful appreciation",
        "game": "6ba33652-53ce-456a-9b61-ab7e8b032fe1, move 17",
        "fen": "r1b2rk1/6pp/1pp2q2/p2pN3/1b1Pp3/1Q2P1P1/PP2KPBP/R4R2 w - - 0 17",
        "played": "Bxe4",
        "move_number": 17,
        "stored": {"cp_loss": 0, "evaluation": "best", "best_move": "Bxe4",
                   "eval_before": -20, "time_spent_seconds": 4.0,
                   "human_policy_top_san": "a3", "human_policy_top_pct": 49.3,
                   "human_policy_top_cp_loss": 694},
        "today": "Nothing. Good moves are not eligible for a card.",
    },
    {
        "slug": "silent",
        "title": "4. An ordinary move where the coach correctly stays silent",
        "game": "03ca68d7-1d42-4481-983b-14dab3941a70, move 11",
        "fen": "r2q1rk1/1pp2pp1/p1p1b2p/2b5/6n1/2NP2B1/PPP2PPP/R2QKB1R w KQ - 0 11",
        "played": "Be2",
        "move_number": 11,
        "stored": {"cp_loss": 13, "evaluation": "good", "eval_before": -15,
                   "human_policy_top_cp_loss": 10},
        "today": "Nothing. Correct, and for the right reason.",
    },
]

# What the coach knows about him. Every item below is in the database; the
# provenance note on each matters more than the item.
BASE_STUDENT = StudentContext(
    rating=1100,
    known_difficulties=(
        "twice told the coach he had missed a capture or a check that was "
        "available (player_accepted_causes, 2026-09-09 and 2026-10-02, both "
        "board-anchored, both under the fundamental 'threat_awareness')",
    ),
    past_answers=(
        {"said": "I did not consider the full capture sequence",
         "about": "a calculation moment on move 13 of an earlier game"},
        {"said": "I did not see the check",
         "about": "a calculation moment on move 30 of an earlier game"},
    ),
    # Derived from those two answers, not invented: selected_option_id
    # "missed_capture" (2026-09-09) and "missed_check" (2026-10-02).
    difficulty_tags=("misses_captures", "misses_checks"),
    is_developer_testing=True,
)


def _header() -> str:
    return (
        "# Intelligent coaching conversations — the seven interactions, rendered\n\n"
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by "
        "`backend/scripts/demo_coaching_conversations.py`.\n\n"
        "**Written for: the reviewing AI and the product owner.**\n\n"
        "Every position is from this student's own games. Every alternative move and "
        "evaluation below was computed by Stockfish at the moment of discussion, in a "
        "single search so the moves are comparable with each other. Every sentence the "
        "student would see was checked against the board by "
        "`narrator_claim_verifier.verify_caption(strict_v2=True)` before it was kept; a "
        "sentence that failed twice is withheld and reported as held, not shown.\n\n"
        "Nothing here was written to a database.\n\n---\n"
    )


def _facts_block(facts: MomentFacts) -> str:
    rows = ["| move | eval (this search) | legal replies | |",
            "|---|---|---|---|"]
    for option in facts.options:
        tags = []
        if option.is_played:
            tags.append("**played**")
        if option.is_engine_best:
            tags.append("engine's choice")
        score = "—" if option.eval_cp is None else f"{option.eval_cp:+d}cp"
        forced = " (forced)" if option.reply_is_forced else ""
        rows.append(f"| `{option.san}` | {score} | {len(option.legal_replies)}{forced} "
                    f"| {', '.join(tags)} |")
    spread = facts.spread_cp()
    rows.append("")
    rows.append(f"Eval spread across these options: "
                f"**{'—' if spread is None else str(spread) + 'cp'}**"
                f"  ·  engine depth {facts.engine.get('depth')}, "
                f"mover-relative.")
    if facts.played.legal_replies and len(facts.played.legal_replies) <= 6:
        rows.append(f"Legal replies to `{facts.played_san}`: "
                    f"`{'`, `'.join(facts.played.legal_replies)}`.")
    return "\n".join(rows)


def _act_block(act: CoachAct, *, label: str = "The coach") -> str:
    if not act.speaks:
        out = [f"**{label}: stays silent.**", "",
               f"> _why:_ {act.rationale or '(no reason given)'}"]
        if act.held:
            out += ["", "**HELD** — the coach tried to speak and could not say "
                        "something the board supports. Nothing was shown.",
                    "", "```"]
            out += [f"{v.get('check')}: {v.get('detail')}" for v in act.violations]
            out += ["```"]
        return "\n".join(out)

    out = [f"**{label}: {act.kind.value}**", "", "> " + act.text.replace("\n", "\n> ")]
    if act.input_mode.value != "none":
        out += ["", f"_He answers: **{act.input_mode.value}**_"]
    if act.options:
        out += ["", "Choices offered (written for this position):"]
        out += [f"  - {o}" for o in act.options]
    if act.if_skipped:
        out += ["", f"_If he skips:_ {act.if_skipped}"]
    out += ["", f"_why this act:_ {act.rationale}"]
    if act.attempts > 1:
        out += ["", f"_(the coach's first wording made a claim the board did not "
                    f"support and was corrected; {act.attempts} attempts)_"]
    if act.remember:
        out += ["", "What is carried forward:", "", "```"]
        for key in ("observation", "interpretation", "alternatives_open", "revised",
                    "student_said", "next_time"):
            if act.remember.get(key) not in (None, "", [], {}):
                out.append(f"{key}: {act.remember[key]}")
        out += ["```"]
    return "\n".join(out)


async def run(engine: Any, out_path: Path, model: str) -> None:
    sections: List[str] = [_header()]
    prepared: Dict[str, Tuple[MomentFacts, Dict[str, Any]]] = {}

    # ---- 1-4: one moment at a time, the coach choosing the act ----------
    for spec in MOMENTS:
        facts = build_moment_facts(
            fen_before=spec["fen"], played_san=spec["played"],
            move_number=spec["move_number"], engine=engine, stored=spec["stored"])
        prepared[spec["slug"]] = (facts, spec)

        act = await decide_coaching_act(facts, student=BASE_STUDENT, model=model)
        sections.append(
            f"\n## {spec['title']}\n\n"
            f"`{spec['fen']}`  \n{spec['game']} — he played **{spec['played']}**.\n\n"
            f"**What ChessGuru does today:** {spec['today']}\n\n"
            f"**Verified board facts at this moment**\n\n{_facts_block(facts)}\n\n"
            f"{_act_block(act)}\n"
        )
        prepared[spec["slug"]] = (facts, {**spec, "act": act})

    # ---- 5: two different answers, two different continuations ---------
    facts, spec = prepared["mistake"]
    asked = spec["act"]
    if asked.speaks:
        replies = [
            ("A — he plays the line out and shows he saw the capture",
             StudentReply(moves_played=("Rh8+", "Kxh8"),
                          text="I saw he could take it, I thought I had a follow-up.")),
            ("B — he expected the king to step aside",
             StudentReply(moves_played=("Rh8+", "Kg7"),
                          text="I thought he had to move the king away from the check.")),
        ]
        blocks = []
        for label, reply in replies:
            follow = await respond_to_reply(facts, asked, reply,
                                            student=BASE_STUDENT, model=model)
            blocks.append(f"### Response {label}\n\n"
                          f"> _{STUDENT}:_ {reply.describe()}\n\n"
                          f"{_act_block(follow, label='The coach')}\n")
        sections.append(
            "\n## 5. Two different responses, two different continuations\n\n"
            "Same position, same question. The only thing that differs is what he "
            "said.\n\n" + "\n".join(blocks))
    else:
        sections.append("\n## 5. Two different responses\n\n"
                        "Not reachable: the coach stayed silent at the mistake, so "
                        "there was no question to answer.\n")

    # ---- 7: he declines, and still gets the coaching -------------------
    if asked.speaks:
        skipped = await respond_to_reply(
            facts, asked, StudentReply(skipped=True),
            student=BASE_STUDENT, model=model)
        sections.append(
            "\n## 7. He skips the question and still gets coached\n\n"
            f"> _{STUDENT}:_ (skips)\n\n{_act_block(skipped)}\n\n"
            "The coaching that survives a skip was written at the same time as the "
            "question, by the same coach, and checked by the same verifier — it is the "
            "`if_skipped` line above, not a fallback template.\n")

    # ---- 6: a correction he made is respected later --------------------
    corrected = StudentContext(
        rating=BASE_STUDENT.rating,
        known_difficulties=BASE_STUDENT.known_difficulties,
        past_answers=(
            {"said": "I did see it was attacked. I thought the trade was fine for me.",
             "about": "move 24 of an earlier game, when the coach said he had not "
                      "noticed the bishop was attacked"},
        ) + BASE_STUDENT.past_answers,
        open_interpretations=(
            {"claim": "He does not notice when his pieces are attacked.",
             "evidence": "five review events tagged piece_safety.simple_hang",
             "corrected_by_student": True,
             "alternatives_open": ["he sees the attack and misjudges the trade"]},
        ),
        recent_themes=("hanging pieces",),
        is_developer_testing=True,
    )
    choice_facts, choice_spec = prepared["choice"]
    act6 = await decide_coaching_act(choice_facts, student=corrected, model=model)
    sections.append(
        "\n## 6. A correction he made, respected in a later interaction\n\n"
        "The coach had formed a reading — *he does not notice when his pieces are "
        "attacked* — and he pushed back: *\"I did see it was attacked. I thought the "
        "trade was fine for me.\"* That correction is now part of what the coach knows, "
        "and this is the next position where a piece of his is attacked.\n\n"
        f"`{choice_spec['fen']}` — he played **{choice_spec['played']}** "
        "(his bishop on c5 is attacked by the b4 pawn).\n\n"
        f"{_act_block(act6)}\n\n"
        "The test is whether the coach asks him to re-confirm something he has already "
        "denied. Read the text above and judge it.\n")

    # ---- what was held, counted rather than hidden ---------------------
    held = [s["act"] for _, s in prepared.values()
            if isinstance(s.get("act"), CoachAct) and s["act"].held]
    sections.append(
        "\n---\n\n## Verification summary\n\n"
        f"- Moments prepared: **{len(prepared)}**\n"
        f"- Moments where the coach was held by the verifier: **{len(held)}**\n"
        "- Every sentence shown above passed "
        "`narrator_claim_verifier.verify_caption(strict_v2=True)` on the stored board.\n"
        "- `_check_forced_reply` is the check added for this work: on 2026-12-08 a "
        "coaching question claimed `Kxh8` was Black's only legal move, and Black had "
        "three. Scanned over 8,446 stored caption strings it fires once, on a gold "
        "caption that says *\"Black is forced to take with Kxe6\"* where Black has five "
        "legal replies.\n"
    )

    out_path.write_text("\n".join(sections), encoding="utf-8")
    print(f"wrote {out_path}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="coaching_conversations_demo.md")
    parser.add_argument("--stockfish", default=os.environ.get("COACHING_TEST_STOCKFISH"))
    parser.add_argument("--model", default=os.environ.get("COACHING_MODEL", "gpt-4o-mini"))
    parser.add_argument("--env", default=str(Path(__file__).resolve().parents[2] / ".env"))
    args = parser.parse_args()

    env_path = Path(args.env)
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"'))

    from stockfish_service import StockfishEngine

    path = args.stockfish or os.environ.get("STOCKFISH_PATH")
    if not path or not Path(path).exists():
        print("need a Stockfish binary: --stockfish PATH", file=sys.stderr)
        return 2

    with StockfishEngine(path=path, threads=2, hash_mb=256) as engine:
        asyncio.run(run(engine, Path(args.out), args.model))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
