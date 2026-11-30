# ChessGuru profile — what can be built there

Scope document. Nothing is built from this until Mohit signs it off.

Mohit, 2026-11-30: *"it should automatically win and the people should be
linked and we can show their chessguru profile, we might build chessguru
profile, but first see what can build there, chessguru profile is a good
thing there"*

Three asks. The first is done. The second has a wall in front of it. The
third is this document.

Every number below was measured on production on 2026-11-30, read-only, and
the source collection is named beside it. Nothing here is taken from a doc.

---

## 1. The autoplay is built

`frontend/src/components/pricing/SinceTheyJoined.jsx`. The strip advances
every 4.5s, rewinds at the end, holds still while a pointer or the keyboard
focus is inside it, and stops for good the first time the reader drives it
themselves. It never arms without a live `IntersectionObserver` reading, so
it stays still off-screen, in jsdom and in a crawler. 16 tests on the
component, 25 across `/pricing`.

Autoplay that resumes after an idle moment is the hated version of this
pattern — it yanks the card away mid-sentence. That is why taking over is
permanent, and why there is a test holding it permanent.

---

## 2. Linking the cards to real people is blocked, and not only by consent

### The consent wall

The `users` document has 39 fields. **None of them is a consent field.**
Verified by listing the keys of a production user document: `achieved_milestones,
assessed_rating, ..., chess_com_username, country, email, lichess_username,
name, picture, plan, ...` — no `public`, no `consent`, no
`display_name_public`.

The identity data itself is all there. Of the 57 players whose rating is
measurable since the day they joined:

| has | count of 57 |
|---|---|
| a name | 57 |
| a chess.com or Lichess handle | 57 |
| a profile picture | 54 |
| a country | 47 |

So this is not a data problem. We could print all eight names tomorrow. The
reason not to is that a chess.com handle is public on chess.com, and printing
it *next to our product name on our pricing page* is a public statement that
this person uses ChessGuru and endorses it. Nobody agreed to that. 143 users,
none of whom was ever asked.

We already know how to ask properly: the academy flow has a real consent page,
a text version, a withdrawal route and a deletion promise
(`backend/routes/academy.py`, `/consent/{token}`). That is the model to copy.
It was built for children under DPDP 9(3) and is stricter than this needs to
be, but the shape is right.

### The wall nobody has mentioned

I checked what the eight people on the strip have actually *done* with
ChessGuru. This is the part that changes the recommendation:

| rating gain | games | analysed | **reviews opened** | coach games | puzzles |
|---|---|---|---|---|---|
| +1113 | 755 | 648 | **0** | 1 | 0 |
| +899 | 687 | 728 | **0** | 1 | 0 |
| +665 | 1570 | 1585 | **0** | 2 | 0 |
| +600 | 584 | 629 | **0** | 1 | 2 |
| +599 | 34 | 50 | **0** | 1 | 0 |
| +392 | 37 | 41 | **0** | 1 | 0 |
| +372 | 739 | 751 | **0** | 2 | 0 |
| +307 | 753 | 797 | **0** | 1 | 0 |

The review column is a real zero, not a missing field. Positive control: the
marker works — **9 games have ever been marked reviewed, by 5 users, in the
whole product.** None of those 5 is on the strip.

Product-wide engagement, same read: 22 people have ever attempted a puzzle, 85
have ever played the coach, 97 completed onboarding, 3 are on a paid plan.

So a profile page for the people on this strip would be a page about **what
our engine computed about them**, with nothing on it about **anything they did
with us**. We would be naming eight strangers, with their faces, to advertise
a product they have opened once. If one of them ever looked at their own page,
the honest version of it would read "you have reviewed 0 of your 648 analysed
games".

That is the finding. It does not kill the profile — it changes who it is for
and what order it gets built in.

---

## 3. What data exists for a profile

### Already built, already current

`backend/services/player_coach_file.py` → collection `player_coach_files`. A
per-player file that the analysis worker rebuilds after every game, already
shared by the player's own pages *and* by the academy coach's view of a
student, so a coach and a student never read two different answers. Schema 8.

**82 files exist in production. 34 are at schema 8; 48 are stale.** A profile
reading this gets, per player: `rating`, `band`, `openings`, `traps` (caught /
sprang / could_set / waiting), `behaviour`, `habit`, `habit_check`,
`progress`, `plan`, `last_game`, `clock_advice`, `play_positions`, `sitting`.

This is the engine. A profile should read it and compute nothing of its own.

### Also available per player, no new computation

| source | production count | what it gives a profile |
|---|---|---|
| `games.user_rating` + `users.created_at` | 26,387 games | the rating curve since joining (the strip's own data) |
| `games.opening` | 24,385 of 26,387 carry one | which openings this player actually plays |
| `user_pattern_events` | 175,100 rows | recurring mistake causes; 5,307–12,059 rows for each of the eight |
| `thinking_scores` | 24,120 rows | habit score per game |
| `games.is_analyzed` | — | games read vs games imported |
| `coach_sessions` | 512 rows, 85 users | games played against the coach |
| `puzzle_attempts` | 839 rows, 22 users | drill record |

### Cannot be shown, measured today

- **Concepts mastered — `concept_mastery` has 0 rows and
  `user_concept_state` has 0 rows.** The mastery stall is still live. Any
  "concepts learned" number on a profile would read zero for every player.
- **Reviews read — 9 in the entire product.** Not a profile stat yet.
- **Badges** — `backend/services/focus_area_badges.py` is per-game, not
  per-player. A profile badge row would need new aggregation.

---

## 4. "ChessGuru profile" is two products, not one

The phrase is covering two things with different blockers. They should not be
built as one thing.

**(a) The player's own file — private, no consent needed.**
A page where a signed-in player sees everything we know about their chess:
their curve, their openings, their recurring causes, their traps, their habit
trend. The data is built and current for 34 players. The only blocker is that
`/api/home/coach-file` sits behind the `BETWEEN_GAMES_USERS` flag and no page
presents it as *a file about me* rather than as coaching prompts.

This one is worth having whatever happens to the strip. It is also what makes
a public profile possible later, because a person who has seen their own page
is a person who can meaningfully agree to publish it.

**(b) A public, shareable, linkable profile — consent-gated.**
What the strip would link to. Needs: a consent field and a page to give it on,
a public slug, a public read route with no auth (precedent exists —
`backend/routes/public_seo.py`, `/learn/openings/:slug`), and a decision about
what a stranger is allowed to see.

---

## 5. Recommended order

1. **Build (a), the player's own file page.** No consent, data already current
   for 34 players, and it is the first ChessGuru surface that answers "what
   does this thing actually know about me". Ship behind the flag first, the
   way the coach pages were.
2. **Make the strip cards open an anonymous journey detail.** Click a card,
   get that player's full curve and what the analysis found — no name, no
   face, no handle. Buildable today, needs no consent, and it tests whether
   anyone cares about the strip before we ask 143 people for permission to
   publish their name.
3. **Only then ask for consent** — and ask the people who have actually used
   the product, not the people with the biggest rating gain. The overlap
   between those two groups is currently empty.

Step 2 is the honest version of "the people should be linked": the cards
become clickable and lead somewhere real, without publishing anyone.

---

## 6. What will not be done without a decision from Mohit

- Printing any player's name, handle, face or country on `/pricing`.
- Building a consent flow. That is a legal-text decision, not a code decision.
- Linking a card to a named page.
