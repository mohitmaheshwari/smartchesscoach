"""
Deterministic opening recognizer. Matches a position's recent move
sequence against a curated table of named openings and returns a short
caption describing what's happening.

Replaces V5's opening detection which was buggy (called King's Gambit
"Réti Opening", flagged Caro-Kann c6 as a mistake, etc.).

This is a small, focused database — ~25 of the most common openings
played at 600-1500 rating. Not exhaustive. Future work: load from
ECO database for full coverage.

Each opening entry has:
  moves: list of SAN moves matching the position's history
  name: canonical opening name
  caption: 1-2 sentence Indian English explanation of the idea

Voice: same as templates — short SVO, plain words, names pieces and
ideas, never engine-speak.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

import chess

logger = logging.getLogger(__name__)


# (move_sequence, name, caption_for_player_who_played_last_move)
# Move sequences are SAN. Match is by exact prefix on the game's
# move history.

_OPENINGS = [
    # === e4 e5 family ===
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bb5"],
        "name": "ruy_lopez",
        "caption": "Ruy Lopez (Spanish Opening). The bishop attacks the knight on c6, which is the piece guarding e5.",  # allow-noncentral-caption
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bc4"],
        "name": "italian_game",
        "caption": "Italian Game. The bishop on c4 eyes f7, the weakest square in Black's camp.",
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"],
        "name": "italian_giuoco_piano",
        "caption": "Giuoco Piano. Both sides develop bishops to attacking diagonals; play stays calm for now.",
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6"],
        "name": "italian_two_knights",
        "caption": "Two Knights Defense. Black develops actively and challenges White's plans.",
    },
    {
        "moves": ["e4", "e5", "f4"],
        "name": "kings_gambit",
        "caption": "King's Gambit. White gives up a pawn to break up Black's center and attack fast.",
    },
    {
        "moves": ["e4", "e5", "f4", "exf4"],
        "name": "kings_gambit_accepted",
        "caption": "King's Gambit Accepted. Black takes the pawn, accepting an open game with both sides developing fast.",  # allow-noncentral-caption
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nf6"],
        "name": "petrov_defense",
        "caption": "Petrov's Defense. Black mirrors White's threat — attacks the e4 pawn instead of defending e5.",
    },
    # === Sicilian family ===
    {
        "moves": ["e4", "c5"],
        "name": "sicilian",
        "caption": "Sicilian Defense. Black plays asymmetrically — fights for the centre with a c-pawn instead of e-pawn.",
    },
    {
        "moves": ["e4", "c5", "Bc4"],
        "name": "sicilian_bowdler",
        "caption": "Bowdler Attack against the Sicilian. The bishop on c4 points at f7, but Black can shut it out with e6.",
    },
    {
        "moves": ["e4", "c5", "Nf3", "d6"],
        "name": "sicilian_najdorf_or_classical",
        "caption": "Sicilian, classical setup. Black prepares a flexible kingside with ...Nf6 and ...e6 or ...g6.",
    },
    {
        "moves": ["e4", "c5", "Nf3", "Nc6"],
        "name": "sicilian_open",
        "caption": "Sicilian Defense. Black brings a knight out and fights for d4. If White plays d4 next, the game gets sharp.",
    },
    # === Caro-Kann ===
    {
        "moves": ["e4", "c6"],
        "name": "caro_kann",
        "caption": "Caro-Kann Defense. Black prepares ...d5 to challenge the centre with a solid pawn structure.",
    },
    {
        "moves": ["e4", "c6", "d4", "d5"],
        "name": "caro_kann_main",
        "caption": "Caro-Kann main line. Black challenges the centre and prepares safe development of the c8 bishop.",
    },
    # === French ===
    {
        "moves": ["e4", "e6"],
        "name": "french_defense",
        "caption": "French Defense. Black prepares ...d5. The position is solid but a bit tight.",
    },
    # === Scandinavian ===
    {
        "moves": ["e4", "d5"],
        "name": "scandinavian",
        "caption": "Scandinavian Defense. Black challenges White's centre immediately on move 1.",
    },
    # === d4 family ===
    {
        "moves": ["d4", "d5"],
        "name": "queens_pawn",
        "caption": "Queen's Pawn Game. Both sides claim central pawns and prepare a slow, careful game.",
    },
    {
        "moves": ["d4", "d5", "c4"],
        "name": "queens_gambit",
        "caption": "Queen's Gambit. White offers a c-pawn to deflect Black's d-pawn and dominate the centre.",
    },
    {
        "moves": ["d4", "d5", "c4", "dxc4"],
        "name": "queens_gambit_accepted",
        "caption": "Queen's Gambit Accepted. Black takes the pawn. White can usually win it back, because it is hard for Black to hold.",  # allow-noncentral-caption
    },
    {
        "moves": ["d4", "d5", "c4", "e6"],
        "name": "queens_gambit_declined",
        "caption": "Queen's Gambit Declined. Black holds the centre with a solid pawn chain.",
    },
    {
        "moves": ["d4", "Nf6"],
        "name": "indian_defenses",
        "caption": "Indian Defense setup. Black delays committing pawns to the centre and develops pieces first.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "g6"],
        "name": "kings_indian",
        "caption": "King's Indian Defense. Black clears g7 for the bishop and lets White take the center for now.",
    },
    # === English / Reti ===
    {
        "moves": ["c4"],
        "name": "english_opening",
        "caption": "English Opening. White controls d5 and e5 from the side — a flexible, slow start.",
    },
    {
        "moves": ["Nf3"],
        "name": "reti",
        "caption": "Réti Opening. White develops without committing pawns — flexible, can transpose to many systems.",
    },
    # === Less common but recognizable ===
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "b4"],
        "name": "evans_gambit",
        "caption": "Evans Gambit. White sacrifices a pawn to deflect the c5 bishop and seize the centre with c3 + d4.",
    },
    {
        "moves": ["e4", "e5", "Bc4"],
        "name": "bishops_opening",
        "caption": "Bishop's Opening. White develops the bishop early before committing the king's knight.",  # allow-noncentral-caption
    },
    {
        "moves": ["e4", "Nc6"],
        "name": "nimzowitsch_defense",
        "caption": "Nimzowitsch Defense. Black develops the queen's knight first — flexible and slightly offbeat.",  # allow-noncentral-caption
    },
    # === Sicilian variations (deeper) ===
    {
        "moves": ["e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6"],
        "name": "sicilian_najdorf",
        "caption": "Sicilian Najdorf. Black plays a6 to control b5 and prepare flexible queenside expansion. One of the sharpest openings in chess.",
    },
    {
        "moves": ["e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "g6"],
        "name": "sicilian_dragon",
        "caption": "Sicilian Dragon. Black clears g7 for the bishop, where it will look down the long diagonal. Both sides often end up racing to attack.",
    },
    {
        "moves": ["e4", "c5", "c3"],
        "name": "alapin_sicilian",
        "caption": "Alapin Sicilian. White avoids the open Sicilian and prepares d4 with pawn support.",
    },
    {
        "moves": ["e4", "c5", "Nc3"],
        "name": "closed_sicilian",
        "caption": "Closed Sicilian. White avoids early piece exchanges and prepares a slow, careful game.",
    },
    # === Caro-Kann variations ===
    {
        "moves": ["e4", "c6", "d4", "d5", "Nc3"],
        "name": "caro_kann_classical_main",
        "caption": "Caro-Kann classical. The knight defends e4. Black usually takes there next.",
    },
    {
        "moves": ["e4", "c6", "d4", "d5", "exd5", "cxd5"],
        "name": "caro_kann_exchange",
        "caption": "Caro-Kann Exchange. The e-file is half open for White and the c-file for Black. A calm game where active pieces decide it.",
    },
    {
        "moves": ["e4", "c6", "d4", "d5", "e5"],
        "name": "caro_kann_advance",
        "caption": "Caro-Kann Advance. White locks the centre and gains space; Black usually challenges with ...c5 later.",
    },
    # === French variations ===
    {
        "moves": ["e4", "e6", "d4", "d5"],
        "name": "french_main",
        "caption": "French Defense main line. Black aims for a solid pawn chain and counterplay against White's centre.",
    },
    {
        "moves": ["e4", "e6", "d4", "d5", "e5"],
        "name": "french_advance",
        "caption": "French Advance. White gains space; Black pressures the e5 pawn and prepares ...c5.",
    },
    {
        "moves": ["e4", "e6", "d4", "d5", "Nc3", "Nf6"],
        "name": "french_classical",
        "caption": "French Classical. Both sides develop calmly; play often centres on the e5 push and counter-pressure.",
    },
    {
        "moves": ["e4", "e6", "d4", "d5", "exd5", "exd5"],
        "name": "french_exchange",
        "caption": "French Exchange. Symmetric structure; play depends on who develops more actively.",
    },
    # === Pirc / Modern ===
    {
        "moves": ["e4", "d6"],
        "name": "pirc_or_modern_setup",
        "caption": "Pirc setup. Black covers e5 and lets the c8-bishop out. White gets the center for now, and Black plans to attack it later.",
    },
    {
        "moves": ["e4", "g6"],
        "name": "modern_defense",
        "caption": "Modern Defense. Black tucks the bishop to the side right away, conceding the centre to attack it from a distance.",
    },
    {
        "moves": ["e4", "Nf6"],
        "name": "alekhine_defense",
        "caption": "Alekhine's Defense. Black provokes White's pawns forward, hoping they become weak targets.",
    },
    # === Scandinavian variations ===
    {
        "moves": ["e4", "d5", "exd5", "Qxd5"],
        "name": "scandinavian_main",
        "caption": "Scandinavian Defense main line. Black takes back with the queen. White can gain time by attacking it with Nc3.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Nf6"],
        "name": "scandinavian_modern",
        "caption": "Modern Scandinavian. Black delays the queen recapture for piece development.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qa5"],
        "name": "scandinavian_mieses_kotroc",
        "caption": "Scandinavian, Mieses-Kotroc. Black moves the queen to a5, out of the knight's reach. If White's d-pawn moves, the c3 knight is pinned to the king.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qa5", "d4"],
        "name": "scandinavian_mieses_kotroc_d4",
        "caption": "Mieses-Kotroc main line. White takes the centre with d4 while Black prepares ...c6 and ...Nf6 for a solid setup.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qa5", "d4", "c6"],
        "name": "scandinavian_mieses_kotroc_c6",
        "caption": "Scandinavian Mieses-Kotroc with ...c6. Black builds a solid pawn chain and prepares ...Bf5 or ...Nf6.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qa5", "d4", "c6", "Nf3"],
        "name": "scandinavian_mieses_kotroc_nf3",
        "caption": "Mieses-Kotroc, classical setup. White develops naturally, and Black's c8-bishop can come out to f5 or g4.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qd6"],
        "name": "scandinavian_bronstein_larsen",
        "caption": "Scandinavian, Bronstein-Larsen Variation. The queen tucks to d6 — modern, less common than Qa5.",
    },
    {
        "moves": ["e4", "d5", "exd5", "Qxd5", "Nc3", "Qd8"],
        "name": "scandinavian_ilundain",
        "caption": "Scandinavian, Ilundain Variation. Black retreats all the way to d8 to keep the queen safe and develops normally.",
    },
    # === d4 variations (deeper) ===
    {
        "moves": ["d4", "d5", "c4", "c6"],
        "name": "slav_defense",
        "caption": "Slav Defense. Black supports d5 with the c-pawn instead of e6, keeping the c8 bishop's diagonal open.",
    },
    {
        "moves": ["d4", "d5", "c4", "c6", "Nf3", "Nf6", "Nc3", "dxc4"],
        "name": "slav_main_dxc4",
        "caption": "Slav main line. Black takes on c4 and plans ...b5 to hold the pawn — sharp positions.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "e6"],
        "name": "queens_indian_or_nimzo_setup",
        "caption": "Queen's Indian / Nimzo-Indian setup. Black keeps it flexible — can go ...Bb4 (Nimzo) or ...b6 (Queen's Indian).",
    },
    {
        "moves": ["d4", "Nf6", "c4", "e6", "Nc3", "Bb4"],
        "name": "nimzo_indian",
        "caption": "Nimzo-Indian Defense. Black pins the c3 knight, threatening to double White's pawns and fight for the dark squares.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "e6", "Nf3", "b6"],
        "name": "queens_indian",
        "caption": "Queen's Indian Defense. Black clears b7 for the bishop, to fight for the long diagonal.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "g6", "Nc3", "Bg7"],
        "name": "kings_indian_main",
        "caption": "King's Indian main line. Black has the bishop on g7 and plans ...e5 or ...c5 to fight for the center.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "g6", "Nc3", "d5"],
        "name": "grunfeld_defense",
        "caption": "Grünfeld Defense. Black challenges White's center with a pawn at once. Sharp, double-edged play.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "c5"],
        "name": "benoni_defense",
        "caption": "Benoni Defense. Black hits the center with c5, taking a slightly tight but counter-attacking position.",
    },
    {
        "moves": ["d4", "Nf6", "c4", "e6", "g3"],
        "name": "catalan",
        "caption": "Catalan Opening. White tucks the king's bishop to the side, combining queen's pawn play with long-diagonal pressure.",
    },
    # === e4 e5 deeper ===
    {
        "moves": ["e4", "e5", "Nf3", "Nf6", "Nxe5"],
        "name": "petrov_main",
        "caption": "Petrov main line. White takes the e-pawn; Black recovers it and aims for symmetric, balanced play.",
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"],
        "name": "ruy_lopez_morphy",
        "caption": "Ruy Lopez, Morphy Defense. Black challenges the bishop with ...a6 — the main line of the Spanish Opening.",
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4"],
        "name": "ruy_lopez_morphy_main",
        "caption": "Ruy Lopez, Morphy main line. White moves the bishop back along the a4-e8 diagonal, keeping pressure on c6.",
    },
    {
        "moves": ["e4", "e5", "Nf3", "Nc6", "Bb5", "Nf6"],
        "name": "ruy_lopez_berlin",
        "caption": "Ruy Lopez, Berlin Defense. Black skips ...a6 and goes straight for piece play. Famously hard to crack.",
    },
    # === Common gambits / sidelines ===
    {
        "moves": ["b3"],
        "name": "larsens_opening",
        "caption": "Larsen's Opening. White tucks the queen's bishop to the side — flexible, can transpose to many setups.",
    },
    {
        "moves": ["g3"],
        "name": "kings_fianchetto_opening",
        "caption": "King's Fianchetto Opening. White prepares Bg2 — a flexible, hypermodern start.",
    },
    {
        "moves": ["e4", "e5", "Nc3"],
        "name": "vienna_game",
        "caption": "Vienna Game. White develops the queen's knight first, often planning f4 with extra support.",  # allow-noncentral-caption
    },
    {
        "moves": ["e4", "e5", "d4"],
        "name": "centre_game",
        "caption": "Centre Game. White challenges immediately — tends toward open, tactical positions.",
    },
    {
        "moves": ["d4", "f5"],
        "name": "dutch_defense",
        "caption": "Dutch Defense. Black fights for control of e4 with the f-pawn — committal but ambitious.",
    },
]


def _game_history_san(board: chess.Board, last_played_san: str) -> List[str]:
    """Reconstruct the SAN move history of the position by walking the
    move stack. We're given the position BEFORE the last move and the
    last move's SAN."""
    history = []
    if not board.move_stack:
        # Reconstruct from popping moves
        return []
    # Walk via copy + pop
    b = board.copy()
    while b.move_stack:
        b.pop()
    for mv in board.move_stack:
        try:
            history.append(b.san(mv))
            b.push(mv)
        except Exception:
            break
    history.append(last_played_san)
    return history


def recognize_opening_from_history(
    history: List[str],
) -> Optional[Dict]:
    """Match a SAN move sequence (full history INCLUDING the just-played
    move) against the curated opening table. Returns the longest match
    whose final move equals the last entry in history (so the caption
    fires on the move that completes the opening name).

    The book line must end exactly where the history ends. Matching on
    the SAN string alone is not enough: Mohit 2026-10-05 on game
    66ac48e5 ("this position is not scandavian now") caught the game
    open e4 d5 exd5 Qxd5 -- a real Scandinavian -- and then play Qxd5
    AGAIN on move 12, when White's queen takes a bishop. The book
    prefix still matched and the last SAN still read "Qxd5", so the
    move-2 caption came back for a move-12 card and told the user
    "Black recaptures with the queen ... a target on c3" about their
    own White move, with c3 empty. An opening name describes a
    position, so it may only fire on the ply that reaches it.
    """
    if not history:
        return None

    best_match = None
    best_match_len = 0
    for entry in _OPENINGS:
        moves = entry["moves"]
        # The line must end exactly where the history ends. This single
        # condition subsumes the old pair -- prefix match plus
        # `moves[-1] == history[-1]` -- which compared the move's NAME and
        # never its PLY, and it is why a later move with a book move's name
        # could revive the caption.
        if moves != history:
            continue
        if len(moves) > best_match_len:
            best_match = entry
            best_match_len = len(moves)

    if not best_match:
        return None
    return {
        "name": best_match["name"],
        "caption": best_match["caption"],
        "match_length": best_match_len,
    }


def recognize_opening(
    board_before: chess.Board,
    last_played_san: str,
) -> Optional[Dict]:
    """Back-compat: reconstruct history from board_before.move_stack +
    last_played_san. Only works when the board has a populated stack
    (e.g., during interactive play). For analysis-page use, prefer
    recognize_opening_from_history with explicit history."""
    history = _game_history_san(board_before, last_played_san)
    return recognize_opening_from_history(history)
