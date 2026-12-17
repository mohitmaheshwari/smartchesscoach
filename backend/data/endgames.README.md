# endgames.json: UNUSED and UNVALIDATED. Do not use it.

Checked 16 Dec 2026 at working-code 673ce7b6a.

- **Nothing reads it.** No code loads `data/endgames.json`; `git grep` finds
  only comments. Play with Coach endgame lessons, the endgame pages and
  `services/endgame_teaching.py` all read
  `data/coaching/endgame_theory_tree.json` (see
  `services/endgame_theory_service.py`).
- **All 6 lessons in it are broken** (python-chess):

| Lesson | Fault |
|---|---|
| queen_checkmate | Illegal start `8/8/8/4k3/8/8/4Q3/4K3 w`: the queen already checks the black king, with White to move. |
| rook_checkmate | Illegal start `8/8/8/4k3/8/8/4R3/4K3 w`: same fault. After 1.Re4+ Black can take the rook. |
| rule_of_square | Start `8/8/1p6/8/8/8/6K1/8 w` has no black king. |
| opposition | Move 7 `Kd4` is illegal (White's own pawn is on d4). |
| lucena_position | Move 3 `Kc7` is illegal. |
| philidor_position | Move 5 `Ra6` is illegal; Black has no rook in the start position. |

Build endgame lessons only from `data/coaching/endgame_theory_tree.json`,
which `scripts/validate_lesson_lines.py` checks against the engine and
`tests/test_lesson_lines.py` guards. Deleting this file waits for Mohit's
decision.
