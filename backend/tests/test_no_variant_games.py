"""A chess variant must never reach a student's coaching.

2026-12-09: a student was served a Racing Kings position as a piece safety
puzzle. 41 variant games were stored for 16 players, one of them listed as an
opening called "Racing Kings - None".
"""
import asyncio
import itertools
import re

import pytest

import analysis_worker
import journey_service
from helpers.analysis_helpers import parse_pgn_games
from services.analysis_completion_evidence import _prepare, external_game_context
from services.player_coach_file import recent_starts
from services.skipped_games import skipped_game_record
from services.standard_chess import variant_in_pgn, variant_in_platform_game, without_variants
from services.verified_puzzle_admission import (
    AdmissionStatus, PuzzleCandidate, StoredAnalysisEvidence, adjudicate_puzzle)

MOVES = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0"
PLAIN = f'[Event "Rated"]\n[White "Me"]\n[Black "You"]\n\n{MOVES}'


def pgn(*headers, moves=MOVES):
    return "\n".join(["[Event \"x\"]", *headers]) + "\n\n" + moves


def variant(name):
    return pgn(f'[Variant "{name}"]')


CHESS960_FEN = "bbqrknrn/pppppppp/8/8/8/8/PPPPPPPP/BBQRKNRN w GDgd - 0 1"
ODDS_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/R2QK2R w KQkq - 0 1"
SET_FEN = "rnbqkbnr/pppp1ppp/8/8/3pP3/2P5/PP3PPP/RNBQKBNR b KQkq - 0 1"
VARIANTS = ["Racing Kings", "Chess960", "Atomic", "Crazyhouse", "Antichess", "Three-check", "King of the Hill",
            "Horde", "Bughouse"]


@pytest.mark.parametrize("name", VARIANTS)
def test_every_variant_is_named(name):
    assert variant_in_pgn(variant(name)) == name


@pytest.mark.parametrize("text", [
    PLAIN, variant("Standard"), variant("Chess"), variant("From Position"), "", None, MOVES,
    pgn('[Variant "From Position"]', f'[FEN "{SET_FEN}"]'),      # sparring from a set position
    pgn('[SetUp "1"]', f'[FEN "{ODDS_FEN}"]'),                   # Chess.com odds game
])
def test_standard_rules_are_never_called_a_variant(text):
    assert variant_in_pgn(text) is None


def test_chess960_is_seen_from_its_start_alone_however_the_header_is_spelt():
    for header in ("FEN", "Fen"):
        assert variant_in_pgn(pgn(f'[{header} "{CHESS960_FEN}"]')) == "Chess960"


def test_words_in_a_comment_are_not_headers():
    assert variant_in_pgn('[Event "x"]\n\n1. e4 {[Variant "Atomic"]} e5 *') is None


@pytest.mark.parametrize("platform,game", [
    ("lichess", {"variant": "racingKings"}), ("lichess", {"variant": "chess960"}),
    ("lichess", {"variant": {"key": "atomic"}}), ("chess.com", {"rules": "chess960"}),
    ("chess.com", {"rules": "bughouse"}), ("chess.com", {"rules": "chess", "pgn": variant("Chess960")}),
])
def test_platform_games(platform, game):
    assert variant_in_platform_game(game, platform)


@pytest.mark.parametrize("platform,game", [
    ("lichess", {"variant": "standard"}), ("lichess", {"variant": "fromPosition"}), ("lichess", {}),
    ("chess.com", {"rules": "chess", "pgn": PLAIN}), ("chess.com", {}),
])
def test_standard_platform_games(platform, game):
    assert variant_in_platform_game(game, platform) is None


@pytest.mark.parametrize("opening", [
    "Racing Kings - None", "Chess960 - English Opening Symmetrical Variation", "Antichess - None",
    "Three-check - None", "Crazyhouse - Sicilian Defense: Accelerated Dragon"])
def test_a_stored_variant_is_known_by_its_opening_label_alone(opening):
    assert without_variants([{"game_id": "g", "opening": opening}]) == []


@pytest.mark.parametrize("opening", ["Ruy Lopez", "From Position - Benoni Defense", "Sicilian Defense - Horde", None, ""])
def test_a_real_opening_is_kept(opening):
    assert len(without_variants([{"game_id": "g", "opening": opening}])) == 1


# ---- import ---------------------------------------------------------------------

LICHESS = {"id": "abc", "rated": True, "speed": "rapid", "variant": "standard", "status": "mate",
           "createdAt": 1758000000000, "moves": " ".join(["e4", "e5"] * 12), "pgn": PLAIN,
           "players": {"white": {"user": {"id": "me", "name": "Me"}}, "black": {"user": {"id": "you", "name": "You"}}}}
CHESSCOM = {"url": "https://www.chess.com/game/live/1", "time_class": "rapid", "rules": "chess", "pgn": PLAIN,
            "white": {"username": "Me"}, "black": {"username": "You"}}


def test_the_import_takes_chess_and_refuses_variants():
    assert journey_service.should_analyze_game(LICHESS, "lichess")
    assert not journey_service.should_analyze_game({**LICHESS, "variant": "racingKings"}, "lichess")
    assert journey_service.should_analyze_game(CHESSCOM, "chess.com")
    assert not journey_service.should_analyze_game({**CHESSCOM, "rules": "chess960"}, "chess.com")


def test_a_variant_is_never_inserted_whoever_calls():
    db = None  # touching the database would raise
    got = asyncio.run(journey_service.import_one_game(db, "u", {**LICHESS, "variant": "atomic"}, "lichess", "Me"))
    assert got is None


def test_a_variant_leaves_no_clock_record():
    assert skipped_game_record({**LICHESS, "speed": "bullet"}, "lichess", "Me", "u")
    assert skipped_game_record({**LICHESS, "speed": "bullet", "variant": "atomic"}, "lichess", "Me", "u") is None


def test_a_variant_is_not_an_opening():
    assert journey_service.extract_opening_from_pgn(variant("Racing Kings"))["opening"] is None
    assert journey_service.extract_opening_from_pgn(variant("From Position"))["opening"] is None
    benoni = pgn('[Variant "From Position"]', '[Opening "Benoni Defense"]')
    assert journey_service.extract_opening_from_pgn(benoni)["opening"] == "Benoni Defense"


def test_the_manual_import_drops_variants_and_keeps_a_set_start():
    text = (f'[White "Me"]\n[Black "You"]\n[Variant "Atomic"]\n[Result "1-0"]\n\n{MOVES}\n\n'
            f'[White "Me"]\n[Black "You"]\n[SetUp "1"]\n[FEN "{SET_FEN}"]\n[Result "1-0"]\n\n1... Nf6 1-0\n')
    kept = without_variants(parse_pgn_games(text, "lichess", "Me"))
    assert len(kept) == 1
    assert f'[FEN "{SET_FEN}"]' in kept[0]["pgn"] and '[SetUp "1"]' in kept[0]["pgn"]


# ---- analysis, puzzles, habits, coach file ------------------------------------------

def test_the_worker_stops_a_stored_variant_before_the_engine(monkeypatch):
    class Games:
        def find_one(self, *_):
            return {"game_id": "g", "pgn": variant("Crazyhouse"), "user_color": "white"}

    class Db:
        games = Games()

    skipped = []
    monkeypatch.setattr(analysis_worker, "mark_job_skipped", lambda db, gid, why: skipped.append((gid, why)))
    monkeypatch.setattr(analysis_worker, "analyze_game_with_stockfish",
                        lambda *a, **k: pytest.fail("the engine ran on a variant"))
    assert analysis_worker._process_job(Db(), {"game_id": "g", "user_id": "u"}) is True
    assert skipped == [("g", "variant")]


def _puzzle(source_pgn):
    return adjudicate_puzzle(PuzzleCandidate(
        source_kind="imported_game", source_ref="g", source_pgn=source_pgn, source_ply=0,
        analysis=StoredAnalysisEvidence(played_move="e4", best_move="d4")))


def test_no_puzzle_is_made_from_a_variant():
    assert _puzzle(PLAIN).status != AdmissionStatus.QUARANTINE
    # Atomic starts like chess, so only the variant check can refuse it.
    refused = _puzzle(variant("Atomic"))
    assert refused.status == AdmissionStatus.QUARANTINE and refused.reason_codes == ("variant_game",)


def test_a_variant_is_not_evidence_about_the_student():
    with pytest.raises(ValueError, match="variant"):
        _prepare(user_id="u", game={"game_id": "g", "user_color": "white", "pgn": variant("Horde")},
                 analysis={}, context=external_game_context())


# ---- the clean-up --------------------------------------------------------------------

class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, key, way):
        self.rows = sorted(self.rows, key=lambda r: str(r.get(key)), reverse=way < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, _):
        return self.rows

    async def __aiter__(self):
        for row in self.rows:
            yield row


def _matches(row, query):
    for key, want in query.items():
        have = row.get(key)
        if isinstance(want, dict) and "$in" in want:
            if have not in want["$in"]:
                return False
        elif isinstance(want, dict) and "$regex" in want:
            if not re.search(want["$regex"], have or ""):
                return False
        elif have != want:
            return False
    return True


class Coll:
    counter = itertools.count()

    def __init__(self):
        self.rows, self.writes = [], 0

    def seed(self, *rows):
        self.rows += [{"_id": next(self.counter), **row} for row in rows]

    def find(self, query=None, _=None):
        return Cursor([dict(r) for r in self.rows if _matches(r, query or {})])

    async def count_documents(self, query):
        return len([r for r in self.rows if _matches(r, query)])

    async def insert_one(self, doc):
        self.writes += 1
        self.rows.append({"_id": next(self.counter), **doc})

    async def insert_many(self, docs):
        for doc in docs:
            await self.insert_one(doc)

    async def delete_many(self, query):
        self.writes += 1
        self.rows = [r for r in self.rows if not _matches(r, query)]

    async def update_one(self, query, change):
        self.writes += 1
        for row in self.rows:
            if _matches(row, query):
                row.update(change.get("$set", {}))
                for key, value in change.get("$pull", {}).items():
                    row[key] = [v for v in row[key] if v != value]
                for key, value in change.get("$push", {}).items():
                    row[key] = row[key] + value["$each"]
                return


class FakeDb(dict):
    def __missing__(self, name):
        self[name] = Coll()
        return self[name]

    def __getattr__(self, name):
        return self[name]


def _seeded():
    db = FakeDb()
    db.games.seed(
        {"game_id": "bad", "user_id": "u1", "pgn": variant("Racing Kings"), "opening": "Racing Kings - None"},
        {"game_id": "good", "user_id": "u1", "pgn": PLAIN, "opening": "Ruy Lopez"},
        {"game_id": "set", "user_id": "u2", "pgn": pgn('[Variant "From Position"]', f'[FEN "{SET_FEN}"]'),
         "opening": "From Position - None"})
    for name, field in (("game_analyses", "game_id"), ("community_puzzles", "source_game_id"),
                        ("community_training_positions", "source_game_id")):
        db[name].seed({field: "bad"}, {field: "good"})
    db.player_plan_weeks.seed(
        {"user_id": "u1", "week_start": "2026-12-07", "step": {"work": {"play": [{"ref": "bad_m9"}]}}},
        {"user_id": "u1", "week_start": "2026-11-30", "step": {"work": {"play": [{"ref": "bad_m4"}]}}})
    db.learning_sessions.seed({"user_id": "u1", "events": [
        {"lesson_result": {"provenance": {"ref": "bad:12"}}}, {"lesson_result": {"provenance": {"ref": "good"}}}]})
    return db


def _snapshot(db):
    return {name: sorted(str(sorted(r.items())) for r in coll.rows) for name, coll in db.items() if coll.rows}


@pytest.fixture
def cleanup(monkeypatch):
    from scripts import quarantine_variant_games as script

    async def no_rebuild(db, users):
        return []
    monkeypatch.setattr(script, "rebuild_students", no_rebuild)
    return script


def test_the_dry_run_counts_and_writes_nothing(cleanup):
    db = _seeded()
    out = asyncio.run(cleanup.run(db, apply=False))
    assert out["ids"] == ["bad"] and out["users"] == ["u1"]
    assert out["counts"]["games"] == out["counts"]["community_puzzles"] == 1
    assert out["counts"]["player_plan_weeks (current)"] == out["counts"]["learning_sessions events"] == 1
    assert sum(coll.writes for coll in db.values()) == 0


def test_apply_removes_only_the_variant_and_undo_puts_it_back(cleanup):
    db = _seeded()
    before = _snapshot(db)
    out = asyncio.run(cleanup.run(db, apply=True))
    assert [g["game_id"] for g in db.games.rows] == ["good", "set"]
    assert db.games.rows[1]["opening"] is None                       # not a student's opening
    assert [r["source_game_id"] for r in db.community_puzzles.rows] == ["good"]
    assert [w["week_start"] for w in db.player_plan_weeks.rows] == ["2026-11-30"]
    assert [e["lesson_result"]["provenance"]["ref"] for e in db.learning_sessions.rows[0]["events"]] == ["good"]

    asyncio.run(cleanup.undo(db, out["run_id"]))
    after = _snapshot(db)
    after.pop(cleanup.QUARANTINE)
    for name in ("games", "game_analyses", "community_puzzles", "community_training_positions", "player_plan_weeks"):
        assert after[name] == before[name]
    assert len(db.learning_sessions.rows[0]["events"]) == 2


def test_the_coach_file_does_not_read_a_variants_start():
    db = _seeded()
    got = asyncio.run(recent_starts(db, "u1"))
    assert [g["game_id"] for g in got] == ["good"]
