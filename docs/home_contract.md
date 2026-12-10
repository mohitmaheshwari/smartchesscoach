# Home contract: what the page gets from the coach

Owner: smartchesscoach-93 (branch `home-brain`). Reader: UI AND UX (branch `home-page`). 10 Dec 2026.
Made-up students: **`HOME_fixture.json`** in this folder. Build on those until the API is pushed. Field names won't change without a line in the change log.

Change log (newest first)
- 10 Dec, evening: no field names changed. A `position` can now come from the diagnostic: `from_game` is false, and `title`
  and `say` say so. Lesson `result` also carries `outcome`, `reveal`, `fen_after` and `played`, as the class page gets them. `choose` items list
  their buttons in `current.options`. `session.index` starts at 0.
- 10 Dec: first version.

## The calls

| Call | When |
|---|---|
| `GET /api/home/coach` | The whole page. Call it when Home opens, when the tab comes back after 30 seconds or more, and after any answer with `finished: true`. Never waits for the AI. |
| `POST /api/home/coach/opened` `{"id": do_next.id}` | When the student presses the main button. Don't wait for it. (This is how Home tells "opened" from "finished".) |
| `POST /api/home/lesson/start` `{}` | First press on a lesson. Gives a lesson view. |
| `POST /api/home/lesson/answer` `{"session_id", "item_id", "answer"}` | A tap, move or choice in a lesson. Gives `{"result", "session"}`. |
| `POST /api/home/lesson/next` / `/retry` `{"session_id"}` | Next item / play this one again. Gives a lesson view. |
| `POST /api/home/position/answer` `{"position_id", "step", "move"}` or `{"position_id", "step", "choice"}` | An answer on the student's own position. `move` is like `"g1f3"` (add `q` for a promotion). |
| `POST /api/home/position/hint` `{"position_id"}` | Gives `{"hint": "..."}`. Asking for it is recorded as help. |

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
| `noticed` | 0 to 2 of `{kind, text, href}`; kind is `good`, `habit` or `question` | Put `good` first. Leave out when empty. |
| `more` | 2 to 4 of `{key, label, href}` | The quiet links. `key: "talk"` has no `href`: open the chat. |
| `updating` | The coach is still thinking in the background | Ask again ONCE after 15 seconds. Swap quietly, and never while the student is in the middle of a board. |
| `decided_by` | `coach` or `plain` | Don't print. |

`do_next.kind` is one of `lesson`, `position`, `practice`, `review`, `play`, `watch`, `opening`, `rest`. Use it for the icon only. `rest` means "enough for
now, go and play": draw it calm, its button may be null.

## `teach`, type 1: `lesson` (the rules and basics, for a beginner)

`{type, title, session}`. `session` is a lesson view, **the same shape the first-steps class page already uses**: lift the `Lesson` and `Demonstration`
pieces from `pages/FirstStepsClass.jsx` and change only the address (`/api/home/lesson/...`, no token). All 13 lessons and the level check come with it.
`session.session_id` is null until `start` is called: draw the first item, and call `start` on the first press or tap.

- Kinds of item: `tap_*` (send `{"square": "e4"}`), `choose` (`{"choice": "yes"}`), `move_goal` and `game` (`{"move": "e2e4"}`), `stars` (`{"square"}`),
  `show` (a demonstration: step through `steps`, then `{"watched": true}`).
- `can_skip: true` (level check only): show "I don't know yet", send `{"skip": true}`. `can_reveal: true`: "Show me", send `{"reveal": true}`.
- `result.say` is the coach's reply. `result.hint_marks` are squares to light up. `result.arrows` are lines to flash.
- When `session.finished_at` is set, show `session.summary.say` and call `GET /api/home/coach` again.

## `teach`, type 2: `position` (a moment from the student's own games)

`{type, position_id, title, from_game, about, say, orientation, hint_ready, step}`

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
5. The Home board makes no AI call, so answers come back quickly. The first position of a visit can take a second or two.

## What already exists and gets reused

The focus: `coaching_objective.active_objective`, the same one Progress uses. Beginner lessons: `services/first_steps.py`. Own positions and marking:
`services/objective_practice.py`. Practice links that never lead to an empty page: `area_practice_links`. Good moves: `recent_strengths`. Chat: `coach_chat`.
Answers are saved where Progress already reads them. Nothing here needs P3.

Not in this version: check-in questions, session length, date ranges (the plan's "later" list).
