# Home contract: what the page gets from the coach

Owner: smartchesscoach-93 (branch `home-brain`). Reader: UI AND UX (branch `home-page`). 10 Dec 2026.
Made-up students: **`HOME_fixture.json`** in this folder, written by the real code (`backend/scripts/home_fixture.py`). Field names won't change without a line in the change log.

Change log (newest first)
- 10 Dec, 7:30 pm: `GET /api/home/coach` can carry `conversation` `{id, sample_wording, turns}`, and there is `POST /api/home/conversation/answer`
  `{conversation_id, turn_id, move | choice | said}` giving `{turns}` (none means the talk is over; 409 means it's out of date). Turns are UI AND UX's shape.
  It's absent unless the test copy sets `HOME_TALK_PRACTICE` to `practice_a` or `practice_b`. A turn id may end in `~1`: send it back as it came.
- 10 Dec, later still: no field names changed. The first release has no AI, so `updating` is always false and `decided_by` is always `plain`. A position now
  asks first: what the student played in the game comes in the `say` of the answer, never before it. The fixture is now made by the real code, and some of its
  made-up students and answers are new.
- 10 Dec, evening: no field names changed. A `position` can now come from the diagnostic: `from_game` is false, and `title`
  and `say` say so. Lesson `result` also carries `outcome`, `reveal`, `fen_after` and `played`, as the class page gets them. `choose` items list
  their buttons in `current.options`. `session.index` starts at 0.
- 10 Dec: first version.

## The calls

| Call | When |
|---|---|
| `GET /api/home/coach` | The whole page. Call it when Home opens, when the tab comes back after 30 seconds or more, and after any answer with `finished: true`. |
| `POST /api/home/coach/opened` `{"id": do_next.id}` | When the student presses the main button. Don't wait for it. (This is how Home tells "opened" from "finished".) |
| `POST /api/home/lesson/start` `{}` | First press on a lesson. Gives a lesson view. |
| `POST /api/home/lesson/answer` `{"session_id", "item_id", "answer"}` | A tap, move or choice in a lesson. Gives `{"result", "session"}`. The choice goes inside: `"answer": {"choice": "yes"}`. |
| `POST /api/home/lesson/next` / `/retry` `{"session_id"}` | Next item / play this one again. Gives a lesson view. |
| `POST /api/home/position/answer` `{"position_id", "step", "move"}` or `{"position_id", "step", "choice"}` | An answer on the student's own position. `move` is like `"g1f3"` (add `q` for a promotion). |
| `POST /api/home/position/hint` `{"position_id"}` | Gives `{"hint": "..."}`. Asking for it is recorded as help. Offer it only while `step.step` is `move`. |

**409** from any of these means the board on screen is out of date: call `GET /api/home/coach` again and draw what it gives. **403** means an admin is looking at a
student's page: nothing can be saved, so the board is look-only.

All use the login cookie. `POST /api/coach/play/chat` `{"session_id": null, "message", "history"}` already exists and works with no game open: use it
(and the existing `CoachChat`) for "Talk to my coach". Don't build a second chat.

## `GET /api/home/coach`

| Field | What it is | Rule |
|---|---|---|
| `stage` | `beginner`, `no_games`, `reading` (games in, none read yet), `ready` | For layout only. Don't print. |
| `greeting` | One sentence | Print as is. |
| `do_next` | **The one thing to do now.** `{id, kind, title, why, button, where, href, same_as_before}` | Always there. The only main button on the page. |
| `do_next.where` | `"here"` or `"page"` | `here`: the button starts `teach` on Home. `page`: go to `href`. |
| `do_next.same_as_before` | The coach chose the same kind of thing again on purpose | `why` already explains it. No need to show anything extra. |
| `teach` | What to show on the board, or `null` | Two types, below. When null, show no board. |
| `focus` | `{title, what_to_do, why, since, href}` or `null` | What we're working on. `why`, `since`, `href` may be null. |
| `news` | 0 to 3 of `{text, href}` | "Since we last met". Leave the section out when empty. |
| `noticed` | 0 to 2 of `{kind, text, href}`; kind is `good` or `habit`; `href` may be null | Put `good` first. Leave out when empty. A student who played in the last 30 days has at least one line here or in `news`. |
| `more` | 2 to 4 of `{key, label, href}` | The quiet links. `key: "talk"` has no `href`: open the chat. |
| `updating` | Always false in the first release (no AI) | Nothing to do. If it's ever true, ask again ONCE after 15 seconds, and never while the student is in the middle of a board. |
| `decided_by` | Always `plain` in the first release | Don't print. |

`do_next.kind` is one of `lesson`, `position`, `practice`, `review`, `play`, `watch`, `opening`, `rest`. Use it for the icon only. `rest` means "enough for
now, go and play": draw it calm, its button may be null.

## `teach`, type 1: `lesson` (the rules and basics, for a beginner)

`{type, title, session}`. `session` is a lesson view, **the same shape the first-steps class page already uses**: lift the `Lesson` and `Demonstration`
pieces from `pages/FirstStepsClass.jsx` and change only the address (`/api/home/lesson/...`, no token). All 13 lessons and the level check come with it.
`session.session_id` is null until `start` is called: draw the first item, and call `start` on the first press or tap.

- Kinds of item: `tap_*` (send `{"square": "e4"}`), `choose` (`{"choice": "yes"}`), `move_goal` and `game` (`{"move": "e2e4"}`), `stars` (`{"square"}`),
  `show` (a demonstration: step through `steps`, then `{"watched": true}`).
- `can_skip: true` (level check only): show "I don't know yet", send `{"skip": true}`. `can_reveal: true`: "Show me", send `{"reveal": true}`.
- `choose`: the buttons are `current.options`, `[{id, label}]`.
- `result.outcome` is `right`, `wrong`, `progress` (one of several found), `done` (watched, or a game still worth another go), `skipped`, `revealed` or `ignored`.
- `result.say` is the coach's reply, sometimes null. `result.hint_marks` are squares to light up. `result.arrows` are lines to flash.
- `result.reveal` (after "Show me", or a second miss in the check at the end) is `{squares}`, `{moves, squares, sans}` or `{choice}`. `result.fen_after` is the board
  after a `move_goal`; `result.played` the moves just made in a `game`.
- **Show "Next" on `current.finished`, not `current.solved`**: a skipped or shown item is finished and not solved. After `{"watched": true}`, call `next` yourself.
- `session.index` starts at 0. At the end `index` equals `count` and **`current` is null**, so check `finished_at` first.
- When `session.finished_at` is set, show `session.summary.say` and call `GET /api/home/coach` again.

## `teach`, type 2: `position` (a moment from the student's own games, or one they missed in the diagnostic)

`{type, position_id, title, from_game, about, say, orientation, hint_ready, step}`. `from_game: false` means it's from the diagnostic. Print `title` and `say` either way.

`say` and `step.ask` never say what went wrong here. Don't add it: what the student played in the game is told in the answer, after they've moved.

`step` is the question on the board right now: `{step, ask, fen, side_to_move, input, choices}`.
- `input: "move"`: the student moves a piece of the `side_to_move` colour. **In the `reply` step that's the opponent's side**: keep the board the same way
  round, but let them move the other colour.
- `input: "choice"`: show `choices` as tap buttons. The board is look-only.

Every answer gives back `{verdict, say, fen, last_move, arrows, next, finished, can_retry}`:
- Draw `fen`, `last_move` and `arrows`, and print `say`.
- `next` is the next `step`, or null. Ask it after the student has had time to read `say` (a Continue button is fine).
- `finished: true`: the moment is over. Show a Continue button; pressing it calls `GET /api/home/coach` again. `can_retry: true`: also offer
  "Try it again", which puts the first step back.
- `verdict` (`right`, `good_move`, `not_yet`, `shown`, `thanks`, `cannot_tell`) is for colour only. `good_move` is praise, not an error.

Why the steps exist: after a wrong move the coach asks the student to play the opponent's reply. Finding it and not finding it lead to different teaching.

## Rules for the page

1. All words come ready to print. Add no counts, verdicts or chess words of your own.
2. Any section can be null or empty. Leave it out; no empty cards, no filler.
3. Never block on the board: the student can always skip to `more`.
4. If `GET /api/home/coach` fails, show the greeting by time of day and the `more` links; don't show the beginner page. (An error once made a student with
   history look brand new.)
5. Home makes no AI call, so answers come back quickly. The first position of a visit can take a second or two.
6. When `focus` is shown, `do_next` is about it, unless a game or lesson of theirs is waiting, they've just finished something, or they've left that suggestion
   twice. Nothing to do; it's here so a difference doesn't look like a bug.

## What already exists and gets reused

The focus: `coaching_objective.active_objective`, the same one Progress uses. Beginner lessons: `services/first_steps.py`. Own positions and marking:
`services/objective_practice.py`. Practice links that never lead to an empty page: `area_practice_links`. Good moves: `recent_strengths`. Chat: `coach_chat`.
Answers are saved where Progress already reads them. Nothing here needs P3.

Not in this version: check-in questions, session length, date ranges (the plan's "later" list).
