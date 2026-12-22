"""Progress 2: the coach's story of one student, behind the page-2 gate.

Only /progress-2 reads this. Today's /progress and the endpoint it calls
(GET /api/player/progress/student -> services/progress_student.build) are not
changed and not wrapped: this module CALLS that reader and writes words around
what it already returns. If this file were deleted, /progress would not notice.

What the story may say, and nothing else:

  * the opinion comes from his own games. Why he loses is
    services/student_evidence (five lost games at least, three of them turning
    on the same proven thing, or it says nothing); what we are working on and
    what he does well is services/progress_student, which Home and Learn read
    too, so the three cannot name different objectives.
  * every board is a position out of his own game with the move he played in
    it. Both are stored (`move_observations.fen_before`, `move_uci`); the SAN
    is read off that board with python-chess. No move, line or threat is
    written by hand here.
  * then it asks, and stops. The page never says WHY a move happened -- nobody
    has told us yet. That is the question.

When his games do not yet give one true moment, `story()` returns None and the
page shows a clearly marked example instead (frontend/src/progress2/sample.js).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "progress_two.v1"
SURFACE = "progress_2"

# Games read for the boards. Bounded on purpose: no page load may scan
# game_analyses, and this one does not touch it at all.
MOMENT_GAMES = 12
MOST_MOMENTS = 3
TYPED_MOST = 2000

# Why his lost games went wrong, in the second person. The topic itself comes
# from the detector (services.student_evidence._topic_of); only the English is
# here, because that module's own sentences are written about "he".
WHY_HE_LOSES = {
    "piece_safety": "a piece was sitting where it could be taken",
    "king_safety": "your king was under attack and the attack was not answered",
    "missed_tactic": "there was something to win and it went past you",
    "time_management": "your clock ran out while the position was still fine",
}

# Games played here against the coach. Progress 2 leaves them out; Home's
# talk reads them (coordinator, 14 Dec), saying it was a game with the coach.
COACH_PLATFORMS = ("coach", "chessguru")

_GAME = {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "platform": 1,
         "played_at_utc": 1, "opening": 1}
_MOVE = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
         "fen_before": 1, "move_uci": 1, "move_san": 1, "cp_loss": 1,
         "missed_pattern": 1, "subtype": 1, "severity": 1,
         # cognitive_gap_subtypes.king_label_is_backed reads it.
         "deriver_identity.dependencies.cognitive_gap_subtypes": 1,
         # The two stored facts a note may quote, both of them the same ones
         # services/progress_student.py counts for this page's numbers.
         "missed_free_piece": 1, "ignored_opponent_threat": 1,
         # The board-proved tactics of this move (move_observation_deriver,
         # v21). Only an ALLOWED forced mate is read from it: a mate longer
         # than one move cannot be proved by the board alone.
         "tactic_tags": 1,
         # His clock on this move (move_observation_deriver v9), so a talk can
         # offer "I had very little time left" only when it is true.
         "time_spent_seconds": 1, "time_left_seconds": 1, "time_flag": 1}

_WORST_FIRST = {"critical": 0, "moderate": 1, "minor": 2}

# When the note can say nothing about the move itself.
GENERAL = "This is a move I would like you to look at again."

# Labels that are the same thing to a student, so a moment can be matched to
# the topic the paragraph above it just named.
_SAME_AS = {"fork": "missed_tactic", "pin": "missed_tactic", "skewer": "missed_tactic",
            "missed_fork": "missed_tactic", "opponent_threats": "king_safety"}


def same_topic(a: Any, b: Any) -> bool:
    one, two = str(a or ""), str(b or "")
    return bool(one) and bool(two) and _SAME_AS.get(one, one) == _SAME_AS.get(two, two)


def is_about(one: Mapping[str, Any], topic: Any) -> bool:
    """Is this moment about the thing just named? A move that allowed mate is
    about his king, whatever label the detector gave it: "a piece was sitting
    where it could be taken. Here is one of them" over a mate would be false."""
    if one.get("mate"):
        return same_topic("king_safety", topic)
    return same_topic(one.get("pattern"), topic)


def named_topic(page: Mapping[str, Any], evidence: Mapping[str, Any]) -> str:
    """What the coach has just named: why he loses if a reader proved one,
    otherwise the thing being worked on."""
    cause = ((evidence.get("losses") or {}).get("cause")) or {}
    if cause.get("topic"):
        return str(cause["topic"])
    return str((page.get("working_on") or {}).get("topic_key") or "")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _day(when: Optional[datetime]) -> Optional[str]:
    return f"{when.day} {when:%B}" if when else None


def _said(board: chess.Board, move: chess.Move) -> Optional[str]:
    try:
        return board.san(move)
    except (ValueError, AssertionError):
        return None


# --------------------------------------------------------------------------
# one moment: a position out of his game, and the move he played in it
# --------------------------------------------------------------------------
def can_be_won(board: chess.Board, square: int) -> bool:
    """Can the side to move take the piece on `square` and come out ahead?

    Every legal capture on that square is played out, recaptures included
    (`caption_facts.legal_exchange_gain`), so a king cannot take a guarded
    piece and a pinned piece cannot take at all. Counting attackers did
    neither: after Rxf7 in r3r1k1/1p3Rbp/... the only "attacker" of f7 was a
    king that could not legally take it, and the note said the rook could be
    taken (Mohit, 13 Dec). Home 2's follow-up reads the same answer.
    """
    from services.caption_facts import legal_exchange_gain

    piece = board.piece_at(square)
    if piece is None or piece.color == board.turn or piece.piece_type == chess.KING:
        return False
    try:
        return legal_exchange_gain(board, square, board.turn) > 0
    except ValueError:
        return False


_SIDE = {chess.WHITE: "White", chess.BLACK: "Black"}
_RANK = {0: "1st", 1: "2nd", 2: "3rd", 3: "4th", 4: "5th", 5: "6th", 6: "7th", 7: "8th"}


def _line_of(move: chess.Move) -> Optional[str]:
    """"the e-file" when the mating piece comes straight down a file, "the 1st
    rank" along a rank, else None (a diagonal or a knight has no plain name)."""
    if chess.square_file(move.from_square) == chess.square_file(move.to_square):
        return f"the {chess.FILE_NAMES[chess.square_file(move.to_square)]}-file"
    if chess.square_rank(move.from_square) == chess.square_rank(move.to_square):
        return f"the {_RANK[chess.square_rank(move.to_square)]} rank"
    return None


def allowed_mate(row: Mapping[str, Any], board: chess.Board,
                 played: chess.Move) -> Optional[Dict[str, Any]]:
    """The checkmate his move let them have, or None.

    Mate in one is read off the board after his move. A longer mate is said
    only when the stored, board-verified `tactic_tags` carry an ALLOWED
    forced mate for this move (the engine's reply, proved by
    services/tactic_tags), and its first move is legal on this board.
    """
    from services.mate_lesson import back_rank_seal
    from services.tactic_opportunity import mate_in_one_moves

    after = board.copy(stack=False)
    after.push(played)
    me = board.turn
    king = after.king(me)

    def boxed(move: chess.Move) -> bool:
        mated = after.copy(stack=False)
        mated.push(move)
        return king is not None and back_rank_seal(mated, move, king, me) >= 2

    mates = mate_in_one_moves(after)
    if mates:
        # A back-rank mate is the one with a lesson a student can recognise.
        move = next((m for m in mates if boxed(m)), mates[0])
        return {"san": after.san(move).rstrip("+#"), "uci": move.uci(), "in_one": True,
                "back_rank": boxed(move), "line": _line_of(move), "by": _SIDE[not me]}

    for tag in row.get("tactic_tags") or []:
        if not isinstance(tag, Mapping) or tag.get("kind") != "allowed":
            continue
        if tag.get("motif") not in ("forced_mate", "back_rank_mate"):
            continue
        try:
            move = after.parse_san(str(tag.get("move") or ""))
        except ValueError:
            continue
        return {"san": after.san(move).rstrip("+#"), "uci": move.uci(), "in_one": False,
                "back_rank": tag.get("motif") == "back_rank_mate",
                "line": None, "by": _SIDE[not me]}
    return None


def mate_note(mate: Mapping[str, Any]) -> str:
    """What the student is told under the board, for an 800-1200 player."""
    if mate.get("in_one") and mate.get("back_rank"):
        return (f"Here they can mate you on your back rank with {mate['san']}: "
                "your own pawns box your king in.")
    if mate.get("in_one"):
        return f"Here they can checkmate you with {mate['san']}."
    if mate.get("back_rank"):
        return (f"From here they can force checkmate on your back rank, "
                f"starting with {mate['san']}.")
    return f"From here they can force checkmate, starting with {mate['san']}."


def _left_loose(board: chess.Board, played: chess.Move) -> Optional[str]:
    """"knight on e5": the piece he just moved, standing where it can be taken
    and won. None when the board does not show that."""
    from services.first_steps import VALUE

    mine = board.piece_at(played.from_square)
    took = board.piece_at(played.to_square)
    # A trade is not a loose piece. He took something worth as much as what he
    # moved, so "it could be taken" would be describing an exchange (ad, 10 Dec).
    if mine and took and VALUE.get(took.piece_type, 0) >= VALUE.get(mine.piece_type, 0):
        return None
    nxt = board.copy(stack=False)
    nxt.push(played)
    if not can_be_won(nxt, played.to_square):
        return None
    piece = nxt.piece_at(played.to_square)
    if piece is None or piece.piece_type == chess.PAWN:
        return None
    return f"{chess.piece_name(piece.piece_type)} on {chess.square_name(played.to_square)}"


def ignored_threat_note(fen: str, played: chess.Move, san: str) -> str:
    """"Their knight on h4 was attacking your pawn on g2, and Nd6 left it
    there." Empty unless the board proves it: a piece of his was loose before
    his move (their last move's threat) and is still loose after it."""
    from services.home_two_student import _ignored

    threat = _ignored({"fen": fen, "played": {"uci": played.uci(), "san": san}})
    if not threat:
        return ""
    return (f"Their {threat['theirs']} on {threat['from']} was attacking your "
            f"{threat['his']} on {threat['to']}, and {san} left it there.")


def moment(row: Mapping[str, Any], after: Optional[Mapping[str, Any]],
           game: Mapping[str, Any], mid: str) -> Optional[Dict[str, Any]]:
    """None when the board cannot be read. A moment we cannot stand behind is
    left out rather than drawn."""
    from services.student_evidence import _topic_of, taken_piece

    fen, uci = row.get("fen_before"), row.get("move_uci")
    if not fen or not uci:
        return None
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(str(uci))
    except (ValueError, TypeError):
        return None
    if played not in board.legal_moves:
        return None
    san = _said(board, played)
    if not san:
        return None

    # Every note below is either read off this board or quotes one stored
    # field by name. Nothing is inferred from the `missed_pattern` label
    # alone: it says something went wrong on this move, not what.
    mate = allowed_mate(row, board, played)   # mate first: it ends the game
    took = taken_piece(row, after)            # his opponent really took it
    loose = _left_loose(board, played)        # checked on the position after
    if mate:
        note = mate_note(mate)
    elif took:
        note = f"Your {took} could be taken, and it was."
    elif loose:
        note = f"Your {loose} could be taken here."
    elif row.get("missed_free_piece"):
        note = "There was a piece here you could have taken for nothing."
    elif ignored_threat_note(fen, played, san):
        # Named from the board, the same check Home 2's answer "I did not see
        # their knight was attacking my pawn" rests on. The stored flag alone
        # said "they had just threatened something", which names nothing
        # (MASTER_COACHING_EXPERIENCE.md section 24).
        note = ignored_threat_note(fen, played, san)
    else:
        # A detector flagged the move, which is why this moment is here. What
        # exactly went wrong is not something this line may claim.
        note = GENERAL

    played_at = _when(game.get("played_at_utc"))
    when = _day(played_at)
    number = row.get("move_number")
    href = f"/game/{game['game_id']}" + (f"?move={number}" if number else "")
    return {
        "id": mid,
        # Which move this is. Home 2 shows one of these and Progress 2 must
        # then show a different one, so both pages name them the same way.
        "game_id": str(game.get("game_id") or ""),
        "ply": row.get("ply"),
        "fen": fen,
        # What the detector said went wrong, raw, so a sentence can check that
        # the board under it is about the thing the sentence just named.
        "pattern": str(row.get("missed_pattern") or ""),
        "plain": note != GENERAL,
        "orientation": "black" if (row.get("color") or game.get("user_color")) == "black" else "white",
        "played": {"uci": str(uci), "san": san},
        "note": note,
        # The mate his move allowed, when there was one. Home 2's question,
        # reply and habit are about this instead of the detector's label.
        "mate": mate,
        "topic": _topic_of(row),
        "when": when,
        # When it was played, so Home's talk can say "today" rather than a date.
        "played_at": played_at.isoformat() if played_at else None,
        # A game played here against the coach (Home's talk only reads these).
        "with_me": game.get("platform") in COACH_PLATFORMS,
        "words": f"your game on {when}" if when else "one of your games",
        "href": href,
        # As stored, or None: read by home_two_student._clock_choices only.
        "clock": ({"spent": row.get("time_spent_seconds"), "left": row.get("time_left_seconds"),
                   "flag": row.get("time_flag")}
                  if any(row.get(k) is not None for k in ("time_spent_seconds", "time_left_seconds", "time_flag"))
                  else None),
    }


def key_of(one: Optional[Mapping[str, Any]]) -> Optional[tuple]:
    """How the two pages name the same move."""
    if not one:
        return None
    return (str(one.get("game_id") or ""), one.get("ply"))


def moments_from(games: Sequence[Mapping[str, Any]],
                 rows: Sequence[Mapping[str, Any]],
                 most: int = MOST_MOMENTS,
                 topic: str = "",
                 skip: Sequence[tuple] = (),
                 order: str = "topic") -> List[Dict[str, Any]]:
    """At most one moment per game, newest game first.

    `topic` is what the words above the board will have named. A moment about
    that thing comes first, and so does one whose note can say something:
    otherwise "it happened again" sits over a board that has nothing to do
    with it (ad, 10 Dec).

    `skip` is the moves another page is already showing: Home 2 takes one
    moment out of the newest game, and the student should not meet it twice
    (ad, 10 Dec). `order="age"` is that page's own pick -- the newest game
    first and nothing else considered. Pure, so the wording can be tested
    without a database."""
    by_game: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        by_game.setdefault(str(row.get("game_id")), []).append(row)
    for moves in by_game.values():
        moves.sort(key=lambda r: r.get("ply") or r.get("move_number") or 0)

    taken = {tuple(one) for one in skip if one}
    found: List[Dict[str, Any]] = []
    for age, game in enumerate(games):
        moves = [m for m in by_game.get(str(game.get("game_id"))) or []
                 if (str(game.get("game_id") or ""), m.get("ply")) not in taken]
        wrong = sorted(
            (m for m in moves if m.get("missed_pattern")),
            key=lambda r: (not same_topic(r.get("missed_pattern"), topic),
                           _WORST_FIRST.get(str(r.get("severity")), 3),
                           -(r.get("cp_loss") or 0)),
        )
        for row in wrong:
            nxt = next((m for m in moves if (m.get("ply") or 0) > (row.get("ply") or 0)), None)
            one = moment(row, nxt, game, "m?")
            if one:
                one["about"] = is_about(one, topic)
                found.append((age, one))
                break

    # Across games: the ones about the named thing first, then the ones whose
    # note says something, then the newest. Home 2 asks for the newest game
    # instead, because that is the game the student remembers playing.
    if order == "age":
        found.sort(key=lambda pair: pair[0])
    else:
        found.sort(key=lambda pair: (not pair[1]["about"], not pair[1]["plain"], pair[0]))
    out = [one for _, one in found[:most]]
    for i, one in enumerate(out, start=1):
        one["id"] = f"m{i}"
    return out


async def games_and_moves(db: Any, user_id: str,
                          with_coach_games: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """His newest read games and what went wrong in them, newest game first.
    `with_coach_games`: also his games against the coach (Home's talk).

    Bounded reads only: `games` by date, then `move_observations` for those
    game ids. Both pages build their moments out of this one pair, so neither
    reads twice.
    """
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    found = await db.games.find(
        {"user_id": user_id, "is_analyzed": True}, _GAME,
    ).sort("played_at_utc", -1).limit(MOMENT_GAMES + 8).to_list(None)
    games = [g for g in dedupe_games(without_variants(found))
             if with_coach_games or g.get("platform") not in COACH_PLATFORMS][:MOMENT_GAMES]
    if not games:
        return [], []
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in games]}}, _MOVE,
    ).to_list(None)
    from services.cognitive_gap_subtypes import without_unbacked_king_labels

    rows = without_unbacked_king_labels(rows)
    colour = {g["game_id"]: g.get("user_color") for g in games}
    mine = [r for r in rows if r.get("color") in (None, colour.get(r.get("game_id")))]
    return games, mine


async def read_moments(db: Any, user_id: str, most: int = MOST_MOMENTS,
                       topic: str = "", skip: Sequence[tuple] = (),
                       order: str = "topic", with_coach_games: bool = False) -> List[Dict[str, Any]]:
    from services import moment_reason

    games, rows = await games_and_moves(db, user_id, with_coach_games=with_coach_games)
    found = moments_from(games, rows, most, topic, skip, order)
    tell_apart(found, games)
    # The review card's proved reason for each move, so the lesson is about
    # what happened on this board and is the same on every page.
    await moment_reason.attach(db, found)
    return found


_OUTCOME_WORDS = {"win": "your win", "loss": "your loss", "draw": "your draw"}


def tell_apart(moments: Sequence[Dict[str, Any]],
               games: Sequence[Mapping[str, Any]]) -> None:
    """Moments from different games played on the same day all read "your
    game on 12 November", and the student cannot tell which is which (tester,
    14 Dec, #18). Say which game each one was, from the game record: the
    result and the colour, and the opening if that is still not enough.
    Moments from the same game keep the same words: they are the same game."""
    from collections import defaultdict

    from services.game_outcome import user_outcome

    by_id = {str(g.get("game_id")): g for g in games}
    games_on: Dict[str, set] = defaultdict(set)
    for one in moments:
        if one.get("when"):
            games_on[one["when"]].add(one.get("game_id"))

    def said(one: Mapping[str, Any], with_opening: bool) -> str:
        game = by_id.get(str(one.get("game_id"))) or {}
        words = _OUTCOME_WORDS.get(user_outcome(game), "your game")
        side = str(game.get("user_color") or "").lower()
        if side in ("white", "black"):
            words += f" as {side.capitalize()}"
        opening = game.get("opening")
        if isinstance(opening, Mapping):
            opening = opening.get("name")
        if with_opening and isinstance(opening, str) and opening.strip():
            words += f" in the {opening.split(':')[0].strip()}"
        return f"{words} on {one['when']}"

    for when, ids in games_on.items():
        if len(ids) < 2:
            continue
        same_day = [one for one in moments if one.get("when") == when]
        short = {one.get("game_id"): said(one, False) for one in same_day}
        clash = len(set(short.values())) < len(ids)
        for one in same_day:
            one["words"] = said(one, True) if clash else short[one.get("game_id")]


async def newest_moment(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    """What Home 2 shows: whatever went wrong in his newest read game."""
    found = await read_moments(db, user_id, most=1, order="age")
    return found[0] if found else None


# --------------------------------------------------------------------------
# the story
# --------------------------------------------------------------------------
def _opinion(page: Mapping[str, Any], evidence: Mapping[str, Any]) -> List[List[Any]]:
    """What the coach thinks, before any board. Only what a reader proved."""
    out: List[List[Any]] = []
    losses = evidence.get("losses") or {}
    cause = losses.get("cause") or None
    why = WHY_HE_LOSES.get(str((cause or {}).get("topic"))) if cause else None
    if cause and why:
        # `student_evidence.losses` fires at one lost game in five
        # (`len(details) * 5 >= len(lost)`), so "mostly" is only true when it
        # is more than half of them, and the sentence says which it is
        # (ad, 10 Dec). Both numbers are the reader's own.
        same, lost = int(cause["in_games"]), int(losses.get("lost") or 0)
        if lost and same * 2 > lost:
            out.append(["I have been back through your games. The ones you lost mostly go "
                        f"the same way: {why}. That was {same} of {lost}."])
        elif lost:
            out.append([f"I have been back through your games. In {same} of your last "
                        f"{lost} losses, the game turned on the same thing: {why}."])
        else:
            out.append(["I have been back through your games. This keeps turning up in the "
                        f"ones you lost: {why}. I have seen it in {same} of them."])

    working = page.get("working_on") or {}
    if working.get("status") == "ready":
        title = str(working.get("title") or "").strip()
        lead = ("So the thing we are working on is " + title[0].lower() + title[1:] + "."
                if title else "Here is what we are working on.")
        said = str(working.get("why") or "").strip()
        out.append([lead + (f" {said}" if said and said != lead else "")])
    elif not out:
        read = (page.get("games") or {}).get("read")
        if read:
            out.append([f"I have read {read} of your games. Here is what I keep seeing."])
    return out


def _tap(n: int, again: bool = False) -> str:
    """The second time, short: the student has just been told what a tap does."""
    which = "it" if n == 1 else ("either one" if n == 2 else "any of them")
    return f" Tap {which}." if again else f" Tap {which} and I will show you the position."


def _those(moments: Sequence[Mapping[str, Any]], lead: str, again: bool = False) -> List[Any]:
    """"... in your game on 8 December and in your game on 6 December." """
    line: List[Any] = [lead]
    for i, one in enumerate(moments):
        if i:
            line.append(" and in " if i == len(moments) - 1 else ", ")
        line.append({"words": one["words"], "moment": one["id"]})
    line.append("." + _tap(len(moments), again))
    return line


def _moment_words(moments: Sequence[Mapping[str, Any]]) -> List[List[Any]]:
    """The sentence that points at the boards. The first one is open below it;
    the others are words you tap.

    "It happened again" is said only of a moment about the same thing the
    paragraph above just named. A moment about something else is introduced as
    what it is -- another position, not another instance (ad, 10 Dec)."""
    if not moments:
        return []
    first, rest = moments[0], list(moments[1:])
    opening = ("Here is one of them, from " if first.get("about")
               else "Here is a position I would like to look at with you, from ")
    out = [[
        opening,
        {"words": first["words"], "moment": first["id"]},
        f". {first['note']} You played {first['played']['san']}.",
    ]]
    same = [one for one in rest if one.get("about")]
    other = [one for one in rest if not one.get("about")]
    if same:
        out.append(_those(same, "It happened again in "))
    if other:
        out.append(_those(other, "There is another position I would like to look at with "
                                 "you, in " if len(other) == 1 else
                                 "There are others I would like to look at with you, in ",
                          again=bool(same)))
    return out


def _strength(page: Mapping[str, Any]) -> List[List[Any]]:
    for row in (page.get("strengths") or []):
        text = str(row.get("text") or "").strip()
        if text:
            return [["And this is yours, so we keep it: " + text[0].lower() + text[1:]
                     + ("" if text.endswith(".") else ".")]]
    return []


def says_back(here: Mapping[str, Any],
              elsewhere: Sequence[Mapping[str, Any]] = ()) -> List[str]:
    """What the coach says once he has answered, in Home 2's own words.

    Not a second copy of the teaching: the line that takes his answer and the
    habit behind the mistake are `home_two_student`'s, because the student is
    one person and the coach does not keep two vocabularies for him.

    `elsewhere` is the moment Home 2 is showing tonight. When that moment is
    about the same habit, saying it again here is the second time he has
    heard it this evening, so this page takes his answer and the step under
    it sends him to the game instead (ad, 10 Dec).
    """
    from services import home_two_student as h2

    mine = h2.habit(here)
    there = elsewhere[0] if elsewhere else None
    # Only when Home 2 really has a talk to say it in.
    if there and h2.habit(there) == mine and h2.turns_for(there):
        return [h2.HEARD_TYPED]
    return [h2.HEARD_TYPED, mine]


def words_back(one: Mapping[str, Any], said: str,
               elsewhere: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """What the coach says back to what he typed about this move, read on the
    board (services/said_on_board; HOME_AND_MY_COACH.md section 16). Before
    14 Dec this page said "Thank you. That tells me more than the move does."
    to anything at all -- the Qd4 bug.

    This page asks one question and has no board to answer on, so the reply
    is said in words: what his claim was, settled on the board; then what
    they could do; then the habit, unless Home 2 is saying it tonight.
    {"lines": [...], "read": the answer code}.
    """
    from services import home_two_student as h2
    from services.said_on_board import claim

    c = claim(str(one.get("fen") or ""), str((one.get("played") or {}).get("uci") or ""), said)
    code = c.get("code") or "unread"
    first = h2._said_line(code, c)
    if code == "considered":
        first = f"So you were choosing between {c['said_move']} and {c['san']}."
    elif code in ("missed", "unsure"):
        first = h2.HEARD[code]
    elif not first:
        first = h2.KEPT
    lines = [first]
    them = h2.taker(one)
    mate = one.get("mate") or None
    lead = "But it was their move first. " if (code.startswith("aim_") and c.get("true")) else ""
    if mate:
        lines.append(f"{lead}They had checkmate there.".strip())
    elif them:
        lines.append(f"{lead}Their {them['theirs']} on {them['from']} could take your {them['his']}.".strip())
    lines += says_back(one, elsewhere)[1:]
    return {"lines": [x for x in lines if x], "read": code}


async def moment_for(db: Any, user_id: str, game_id: Any, ply: Any) -> Optional[Dict[str, Any]]:
    """The moment for one move of his, built again from the stored game and
    move row: two indexed reads (user_id + game_id, user_id + game_id + ply)."""
    try:
        ply_value = int(ply)
    except (TypeError, ValueError):
        return None
    game = await db.games.find_one({"user_id": user_id, "game_id": str(game_id)}, _GAME)
    row = await db.move_observations.find_one(
        {"user_id": user_id, "game_id": str(game_id), "ply": ply_value}, _MOVE)
    if not game or not row:
        return None
    from services.cognitive_gap_subtypes import without_unbacked_king_labels

    return moment(without_unbacked_king_labels([row])[0], None, game, "said")


def compose(page: Mapping[str, Any], evidence: Mapping[str, Any],
            moments: Sequence[Mapping[str, Any]],
            elsewhere: Sequence[Mapping[str, Any]] = ()) -> Optional[Dict[str, Any]]:
    """The whole story, or None when his games do not give one yet.

    Pure: everything it says comes from the three arguments.
    """
    if not moments:
        return None
    # The words and the boards must agree about what has just been named.
    named = named_topic(page, evidence)
    for one in moments:
        one["about"] = is_about(one, named)
    said = _opinion(page, evidence)
    if not said:
        return None
    said += _moment_words(moments)
    said += _strength(page)

    shown = moments[0]
    san = shown["played"]["san"]
    what_to_do = str((page.get("working_on") or {}).get("what_to_do") or "").strip()
    return {
        "schema_version": SCHEMA_VERSION,
        "sample": False,
        "said": said,
        "show": shown["id"],
        "moments": {one["id"]: one for one in moments},
        "ask": {
            "id": f"{SURFACE}_{shown['id']}_{san}",
            "question": f"When you played {san} there, what were you looking at? "
                        "Tell me what you remember thinking.",
            "placeholder": "A few words is plenty.",
            # What the coach says back. It does not depend on his words, so
            # it rides with the question rather than costing a second read
            # of his games when he answers.
            "reply": says_back(shown, elsewhere),
            # Which move the question is about, so his answer can be read on
            # that board when he sends it (words_back).
            "game_id": shown.get("game_id"),
            "ply": shown.get("ply"),
        },
        # One step off this page, and it is a game: the board above already
        # carries "Open your game on ...", so the thing left to offer is the
        # place to practise what we just talked about (ad, 10 Dec).
        "next": {
            # "that" is the thing to do differently, so without one the
            # sentence points at nothing (ad, 10 Dec).
            "text": (f"Next time, {_as_clause(what_to_do)} The place to practise that is a game."
                     if what_to_do else "Shall we play a game?"),
            "href": "/play-with-coach-2",
            "label": "Play a game",
        },
    }


def _as_clause(sentence: str) -> str:
    """A whole sentence, ready to follow "Next time, ".

    what_to_do is written as its own sentence ("After choosing your move, ask:
    can they take the piece I just moved?"), and pasted in whole it read
    "Next time, After choosing ... moved?." (report_2026-12-14, item 17)."""
    text = " ".join(str(sentence or "").split())
    if text[:1].isupper() and not text.startswith(("I ", "I'")):
        text = text[0].lower() + text[1:]
    return text if text[-1:] in ".?!" else text + "."


# --------------------------------------------------------------------------
# the example, for a student whose own story is not written yet
# --------------------------------------------------------------------------
def sample_story(name: str = "practice_b") -> Optional[Dict[str, Any]]:
    """How this page reads, for a student whose own story is not written yet.

    The words and the game belong to a stranger (public Lichess games, every
    board checked with Stockfish -- smartchesscoach-93 wrote them for
    `backend/data/home_talks_practice.json`). They are read from that one file
    rather than copied, and the page says whose they are, because the story is
    written in the second person and would otherwise read as a student's own.

    Not the same talk Home 2 falls back to. A student with no story of his own
    sees both pages that evening, and two pages telling him the same stranger's
    story is one page twice (ad, 10 Dec). Home 2 opens on practice_a, so this
    is practice_b.
    """
    import json

    from services import home_talk

    try:
        talks = {t["id"]: t for t in json.loads(home_talk.FILE.read_text(encoding="utf-8"))["talks"]}
        opening = talks[name]["start"]
        said = next(t for t in opening if t.get("kind") == "say")
        first = next(t for t in opening if t.get("kind") == "moment")
        question = next((t for t in opening if t.get("kind") == "ask"), None)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: no sample (%s)", str(exc)[:160])
        return None

    words = "their game"
    return {
        "schema_version": SCHEMA_VERSION,
        "sample": True,
        "label": home_talk.LABEL,
        "said": [
            [" ".join(said.get("lines") or [])],
            ["Look at ", {"words": words, "moment": "m1"},
             f". {first.get('note') or ''}".rstrip()],
        ],
        "show": "m1",
        "moments": {"m1": {
            "id": "m1", "fen": first["fen"],
            "orientation": "black" if first.get("orientation") == "black" else "white",
            "last_move": first.get("last_move") or None,
            "note": first.get("note") or "", "words": words,
            "href": None, "when": None,
        }},
        "ask": {"id": f"progress_2_sample_{first['id']}",
                # The talk's own question, so the example asks what the coach
                # would really have asked about this position.
                "question": (question or {}).get("text")
                            or "What would you have played in that position?",
                "placeholder": "A few words is plenty."},
        "next": {"text": "This is how the page reads. Your own story goes here once I have "
                         "read a few more of your games.",
                 "href": "/progress", "label": "Today's Progress"},
    }


async def story(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    """The coach's story for this student, or None. Each read stands alone: one
    store being down costs its own sentence, never the page."""
    from services import progress_student, student_evidence

    page: Dict[str, Any] = {}
    evidence: Dict[str, Any] = {}
    moments: List[Dict[str, Any]] = []
    elsewhere: List[Dict[str, Any]] = []
    try:
        page = await progress_student.build(db, user_id) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: progress_student unavailable (%s)", str(exc)[:160])
    try:
        evidence = await student_evidence.read_evidence(db, user_id) or {}
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: evidence unavailable (%s)", str(exc)[:160])
    try:
        games, rows = await games_and_moves(db, user_id)
        # Home 2 shows one moment out of his newest game; this page is the
        # whole picture, so it shows different ones (ad, 10 Dec).
        elsewhere = moments_from(games, rows, most=1, order="age")
        moments = moments_from(games, rows, MOST_MOMENTS,
                               named_topic(page, evidence),
                               skip=[key_of(one) for one in elsewhere])
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: moments unavailable (%s)", str(exc)[:160])
    out = compose(page, evidence, moments, elsewhere)
    if out:
        try:
            await keep_answer(db, user_id, out)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("progress_two: answer unread (%s)", str(exc)[:160])
    return out


THANKS = "Thank you — I have that now."


async def keep_answer(db: Any, user_id: str, out: Dict[str, Any]) -> None:
    """What he already typed to this question, and the coach's reply to it,
    so a reload shows them instead of an empty box (tester report 14 Dec,
    item 3; Home 2 keeps its answers since R76). Read from the same row
    save_said wrote; the reply is read on the board again, as when he sent
    it. An answer about another position is not this question's."""
    ask = out.get("ask") or {}
    if not ask.get("id"):
        return
    doc = await db.reflection_sessions.find_one(
        {"reflection_id": f"{SURFACE}_typed_{ask['id']}_{user_id}", "user_id": user_id},
        {"_id": 0, "answer": 1, "coaching.position_fen": 1})
    said = str((doc or {}).get("answer") or "").strip()
    if not said:
        return
    one = (out.get("moments") or {}).get(out.get("show")) or {}
    fen = str(((doc or {}).get("coaching") or {}).get("position_fen") or "")
    if fen and fen != str(one.get("fen") or ""):
        return
    back = words_back(one, said) if one and ask.get("game_id") else None
    lines = (back or {}).get("lines") or [x for x in ask.get("reply") or [] if x] or [THANKS]
    ask["answered"] = {"said": said, "reply": lines}


async def save_said(db: Any, user_id: str, question_id: str,
                    question: str, said: str,
                    one: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What the student typed, in the store the rest of the coach already reads.

    The same collection, kind and shape as every other answer
    (services/coaching_conversation_runtime), with `input_mode: "typed"` as the
    only difference, so Game Review, Play With Coach and Coach Chat read this
    exactly as they read a tapped option. No new store. Nothing here grades or
    parses the words -- except, when `one` (the move asked about) is given,
    reading them on that board for the reply (words_back).
    """
    from services.coaching_conversation_runtime import REFLECTION_KIND, _evidence_class

    words = " ".join(str(said).split())[:TYPED_MOST]
    if not words:
        raise ValueError("nothing was said")
    now = datetime.now(timezone.utc)
    rid = f"{SURFACE}_typed_{question_id}_{user_id}"
    try:
        evidence_class = await _evidence_class(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress_two: evidence class unavailable (%s)", str(exc)[:160])
        evidence_class = "unknown"
    back = words_back(one, words) if one else None
    coaching = {"about": f"how they play ({question})", "position_fen": str((one or {}).get("fen") or ""),
                "input_mode": "typed", "student_option": words}
    if back:
        coaching["read"] = back["read"]
    await db.reflection_sessions.update_one(
        {"reflection_id": rid},
        {"$set": {"reflection_id": rid, "schema_version": SCHEMA_VERSION,
                  "reflection_kind": REFLECTION_KIND, "surface": SURFACE,
                  "user_id": user_id, "updated_at": now, "insight": question_id,
                  "answer": words, "question": question, "evidence_class": evidence_class,
                  "coaching": coaching},
         "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    # No promise about what happens next: whether another surface reads this is
    # not something this function can know.
    out = {"saved": True, "thanks": "Thank you — that helps me more than the moves do."}
    if back:
        out["reply"] = back["lines"]
    return out
