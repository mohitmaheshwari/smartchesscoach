# move_observations.ply is a key, not a board position

Checked 2026-12-16 on working-code 56d40873f (Milestone 1, defect 5).

## The fact

`services/move_observation_deriver.py:1283` stores:

```
ply = move_number * 2 - (0 if user_color == "white" else 1)
```

So White's move N is stored as ply **2N** and Black's move N as **2N-1**. In PGN
order it is the other way round (White 2N-1, Black 2N).

## Decision (Mohit, 16 Dec)

Keep the stored value. It is used as a lookup key, and changing it would break
every saved key and every old row. Fix only a reader that treats it as a real
half-move position.

## Every reader, checked

No reader uses the stored ply as a board position. Each one uses it in one of
three safe ways:

- **As a key**, built and matched from the same stored value:
  routes/academy.py:210 (`game_id:ply`, and the position itself is matched by
  FEN), services/academy_service.py:240/:332/:654, services/coach_plan_service.py:178,
  services/coaching_relationship.py:169-266, services/home_two_student.py:1279-1415,
  services/praise_talk.py:154-211, services/progress_two.py:314-344/:646-655
  (routes/progress_two.py:47-49 passes back the ply this file sent out),
  services/review_learning_adapter.py:322-393, services/phase8_release_evidence.py:556-735
  (parses the id review_learning_adapter wrote, then looks the row up by the same
  stored ply), services/player_behaviour_reading.py:142, services/player_coach_file.py:1090.
- **To sort one player's moves inside one game**: coach_plan_service.py:163,
  academy_service.py:358, coaching_relationship.py:432-442, progress_two.py:369/:383,
  player_coach_file.py:1078, student_evidence.py:237, phase8_release_evidence.py:713.
  A player has one colour per game, so 2N or 2N-1 keeps the same order.
- **As a fallback move number**: phase8_release_evidence.py:621 computes
  `(ply + 1) // 2`, which gives N under either numbering.

- **Copied into a response as data** and not used as a position by any front-end
  file (searched frontend/src for `.ply`): game_story.py:348 (and :429 as part of a
  de-duplication key), objective_practice.py:1058.

Not readers of the stored value:

- routes/academy.py:1266-1267: the ply of a live class game (`len(moves)`).
- The game review page. `game_decryption_v5_service.py:4296` passes `ply=idx + 1`
  from the game itself and joins observations by move number
  (`game_review_shadow_runtime.py:411-415`). The front end's
  `moves[event.move.ply - 1]` (GameDecryptionV5.jsx:1515,
  PersonalizedReviewCoach.jsx:411) therefore gets a true position.

One label to know about: `game_review_shadow_runtime.py:459` writes the provenance
string `move_observation:<game>:<ply>` with the true (PGN) ply, while
`review_learning_adapter.py:393` writes the same-looking id with the stored ply.
Nothing parses the first one back (`game_review_event_adapter.py:83` only checks
the prefix), so no lookup goes wrong. Do not start parsing it without converting.

## Rule for new code

Join a stored observation to a game by `move_number` and `color`, or by
`fen_before`. Never by `ply` against a PGN index. If you need the PGN half-move:
`2 * (move_number - 1) + (1 if color == "white" else 2)`.

`tests/test_observation_ply_is_a_key.py` pins the stored numbering, so a change
to it fails loudly and points here.
