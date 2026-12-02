"""The acting spec: one simulated player per behavioural detector.

WHY THIS EXISTS. Mohit asked for Claude to act as different versions of a
player and check what fires. I built five players I thought were
interesting, ran 4,292 decisions, and reported that 37 of 39 behavioural
detectors "had no power". That was the wrong diagnosis. I control the
simulator: I can make a fault as extreme and as frequent as I like, so
power is never the binding constraint. The real constraint, measured
2026-12-01, is that the existing SimPlayer cannot PERFORM most of these
behaviours at all -- it has five contexts (winning / losing / critical /
balanced / always), one blunder rate and one rush trigger. Of the 39
registered behavioural rows, 22 need move-time variation it does not
have, 15 need a move-choice bias, 11 need colour or format, 7 need an
opponent rating gap, 6 need session structure, 5 need post-event state.

So the actor gets a range, and every detector gets its own scene.

THE SHAPE OF THE TEST, and it is the same for all of them:

  1. Read the detector's own FIRE clause. That clause already names the
     behaviour -- nobody has to invent one.
  2. Build an actor who does exactly that, pushed to a caricature
     (typically 90% versus a 2% baseline).
  3. Build a control who does not do it, identical in every other way.
  4. The detector must FIRE on the actor and STAY SILENT on the control.

  A detector that cannot see its own caricature is BROKEN, not
  underpowered. That is the whole point of exaggerating: it removes the
  statistical excuse and leaves only the question of whether the
  algorithm works.

WHAT THIS TEST DOES NOT PROVE, stated up front. Firing on a 90%
caricature shows the detector CAN see the behaviour. It does not show it
sees a real 15% human, and it says nothing about false positives on real
play. It is a necessary condition, not a sufficient one. Calibration
against real players stays a separate job, and the negative control here
is the only part that speaks to false positives.

Run:  python scripts/build_behaviour_sim_spec.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# --------------------------------------------------------------------------
# THE DIALS. Everything an actor can vary. Each one is a knob on the move
# policy, not a label: the simulator reads these and plays accordingly.
# --------------------------------------------------------------------------
DIALS = [
    {"key": "score", "name": "Score",
     "what": "The evaluation band at the decision: winning (+200 or more), "
             "balanced, losing (-200 or less).",
     "why": "Several rows are about behaviour that appears only when ahead "
            "or only when behind."},
    {"key": "criticality", "name": "Criticality",
     "what": "Whether a real choice exists here -- the best move is "
             "materially better than the alternatives.",
     "why": "“Rushed the critical decision” is meaningless on a "
            "move where every option is equal."},
    {"key": "opponent", "name": "Opponent strength",
     "what": "Rating gap: stronger (+200), equal (within 50), weaker "
             "(-200), with a stated pool and time control.",
     "why": "The whole Confidence family is defined against who he is "
            "playing, which the current simulator cannot express at all."},
    {"key": "clock", "name": "Clock and move time",
     "what": "Seconds spent on each move, the remaining-clock band, and "
             "whether the move was effectively a premove.",
     "why": "22 of the 39 registered rows read move time. One fast/slow "
            "pair is not enough: some rows need fast-and-correct, which is "
            "the case that must NOT fire."},
    {"key": "choice", "name": "Move-choice bias",
     "what": "Among moves within a small margin of each other, which kind "
             "he reaches for: capture, check, forcing, sacrifice, quiet, "
             "passive, active.",
     "why": "Capture temptation, check temptation and premature sacrifice "
            "are about WHICH move he picks, not how often he errs."},
    {"key": "history", "name": "What just happened",
     "what": "Error-rate shift after his own blunder, after a loss, across "
             "N consecutive losses, during N consecutive wins.",
     "why": "Post-blunder collapse and recovery are the same data read "
            "forwards from an event; without the event there is nothing."},
    {"key": "session", "name": "Session shape",
     "what": "Games per session, index within the session, where the "
             "breaks fall, total session length.",
     "why": "Six rows are about fatigue, warm-up, marathons and breaks. A "
            "flat list of games has no sessions in it."},
    {"key": "tempo", "name": "Timing between games",
     "what": "The wall-clock gap from one game to the next, and the local "
             "hour of day.",
     "why": "Revenge queueing and time-of-day rows read the gaps between "
            "games, not the moves inside them."},
    {"key": "setting", "name": "Colour, format, phase",
     "what": "Colour, time format (bullet / blitz / rapid / classical), "
             "and game phase.",
     "why": "The context-slice rows exist to populate a slice. They need "
            "the slices to differ, or the report is one bucket."},
    {"key": "termination", "name": "How the game ended",
     "what": "Mate, resignation, flag fall, abandonment or disconnect, "
             "recorded per side.",
     "why": "Flagging and abandonment rows are about the ending, and our "
            "stored termination does not currently say who resigned."},
    {"key": "structure", "name": "Position type",
     "what": "Open, closed or semi-open centre; complex or simple; "
             "symmetrical or imbalanced; queens on or off; same-side or "
             "opposite-side castling.",
     "why": "Fourteen context rows slice by structure. The scenes are "
            "chosen by picking opening lines that reliably produce each "
            "type, not by labelling positions after the fact."},
    {"key": "metadata", "name": "Game metadata",
     "what": "Rated or casual, tournament or not, and whether the opening "
             "is inside the actor's declared repertoire.",
     "why": "Three rows slice on metadata alone. If the simulator does "
            "not write it, those rows have nothing to read and will look "
            "like detector failures when they are data failures."},
]

# --------------------------------------------------------------------------
# THE CAST. One actor per dial extreme. Each pushes ONE thing and is
# otherwise the flat control, so a fire can only come from that one thing.
# --------------------------------------------------------------------------
CAST = [
    {"key": "flat_control", "dial": "-", "acts":
     "Errs on 2% of decisions, everywhere, in every context, with the same "
     "move time throughout. Plays both colours, all four formats, against "
     "all three rating bands, in evenly sized sessions.",
     "role": "THE UNIVERSAL NEGATIVE CONTROL. Every behavioural detector "
             "must stay silent on him. A row that fires here is a false "
             "positive, and a row that fires here AND on its actor has "
             "proved nothing."},

    {"key": "overconfident_when_favored", "dial": "score + opponent", "acts":
     "Errs on 2% of decisions normally. Against weaker opponents while "
     "winning: errs on 90% and moves in under 2 seconds with a full clock.",
     "role": "CG-01-01 must fire. The mirror, focuses_on_stronger, must "
             "not."},
    {"key": "intimidated_by_stronger", "dial": "opponent", "acts":
     "Errs on 2% against equal and weaker opponents, 90% against opponents "
     "200 points above, in positions of identical difficulty.",
     "role": "CG-01-03 must fire. Difficulty is held equal on purpose, so "
             "a fire cannot be explained by harder positions."},
    {"key": "focuses_on_stronger", "dial": "opponent", "acts":
     "Errs on 25% against equal and weaker opponents and on 2% against "
     "stronger ones, taking three times as long against them.",
     "role": "CG-01-05 must fire. He is also the control for "
             "intimidated_by_stronger: the same dial, pushed the other way."},
    {"key": "complacent_when_winning", "dial": "score", "acts":
     "Errs on 2% when balanced or losing, 90% once a winning advantage is "
     "stable, and rushes those moves.",
     "role": "CG-01-09 must fire. Already exists, and in the 2026-12-01 "
             "review it fired on flat_control too, at +9.0pp -- the "
             "difficulty confound this test is designed to expose."},
    {"key": "careless_after_winning_material", "dial": "score + history",
     "acts": "Errs on 2% normally; after a material gain, ignores "
             "actionable threats on 90% of the next three decisions.",
     "role": "CG-01-10 must fire, and must be separable from CG-01-09: "
             "material gain, not evaluation."},
    {"key": "passive_against_stronger", "dial": "opponent + choice", "acts":
     "Given a safe active move and an inferior passive one of similar "
     "evaluation, takes the passive one 90% of the time against stronger "
     "opponents and 5% otherwise.",
     "role": "CG-01-02, CG-01-06 must fire. Error rate alone cannot show "
             "this -- it is a choice between near-equal moves."},
    {"key": "aggressive_against_weaker", "dial": "opponent + choice", "acts":
     "Starts an unsound attack on 90% of chances against weaker opponents "
     "and 5% otherwise.",
     "role": "CG-01-07 must fire. The mirror of passive_against_stronger."},
    {"key": "recovers_after_error", "dial": "history", "acts":
     "Errs on 2%, and after an error of his own returns immediately to 2% "
     "with the same risk profile.",
     "role": "CG-01-11, CG-03-05 must fire. He is also the control for "
             "post_blunder_collapse."},
    {"key": "hesitates_on_easy_moves", "dial": "clock + criticality", "acts":
     "Spends 40 seconds on routine non-critical decisions with a full "
     "clock, 3 seconds on genuinely critical ones, and errs on 2% "
     "throughout.",
     "role": "CG-01-12, CG-18-03 must fire. Note the error rate is FLAT: "
             "if a row needs errors to see this, it is reading the wrong "
             "signal."},

    {"key": "impulsive_fast_blunderer", "dial": "clock", "acts":
     "Moves in under 2 seconds on 90% of decisions with more than 60 "
     "seconds left, and errs on those; 2% on the rest.",
     "role": "CG-02-01, CG-18-04 must fire."},
    {"key": "rushes_the_critical", "dial": "clock + criticality", "acts":
     "Spends 30 seconds on routine decisions and under 2 on critical ones, "
     "erring on 90% of the critical ones.",
     "role": "CG-02-02, CG-18-02 must fire. Exists already, and set off "
             "nothing in the 2026-12-01 review."},
    {"key": "capture_grabber", "dial": "choice", "acts":
     "Whenever a capture exists that is concretely worse than a quiet "
     "alternative, takes it 90% of the time.",
     "role": "CG-02-03 must fire. flat_control takes the same capture 5% "
             "of the time, so the row must separate them."},
    {"key": "checker", "dial": "choice", "acts":
     "Whenever a check exists that is worse than a quiet alternative, "
     "plays it 90% of the time.",
     "role": "CG-02-04 must fire."},
    {"key": "forcing_addict", "dial": "choice", "acts":
     "Prefers any check, capture or direct threat over a better quiet move, "
     "90% of the time, including when the quiet move is only slightly "
     "better -- which the clause says must NOT count.",
     "role": "CG-02-11 must fire on the material cases and stay silent on "
             "the marginal ones. The only actor who tests a MUST NOT "
             "clause directly."},
    {"key": "premature_sacrificer", "dial": "choice", "acts":
     "Sacrifices material on 90% of positions where the same idea would be "
     "sound one preparatory move later, and 0% where no preparation helps.",
     "role": "CG-02-07 must fire. The second half is the negative control "
             "inside the actor: an unsound sacrifice with no timing issue "
             "must not count."},
    {"key": "premature_breaker", "dial": "choice", "acts":
     "Plays a structural pawn break on 90% of positions where support is "
     "one move away.",
     "role": "CG-02-06, CG-02-08 must fire."},
    {"key": "auto_recapturer", "dial": "choice", "acts":
     "Recaptures immediately on 90% of exchanges where an intermediate move "
     "is concretely better.",
     "role": "CG-02-05 must fire."},
    {"key": "impatient_simplifier", "dial": "choice", "acts":
     "Resolves tension into a worse position on 90% of positions where "
     "holding it is safe and useful.",
     "role": "CG-02-09, CG-02-10 must fire."},
    {"key": "overthinker", "dial": "clock", "acts":
     "Spends four times the control's time on comparable decisions, with "
     "the same 2% error rate, and reaches low clock as a result.",
     "role": "CG-02-12, CG-18-08 must fire. Accuracy is identical to the "
             "control by design: the cost is the clock, not the move."},
    {"key": "plan_abandoner", "dial": "choice + history", "acts":
     "Drops a still-viable plan on 90% of positions where nothing changed, "
     "and the replacement concedes something.",
     "role": "CG-02-13 must fire. Blocked until a plan has an operational "
             "definition -- your objective graph."},
    {"key": "shuffler", "dial": "choice", "acts":
     "Moves the same piece back and forth on 90% of quiet positions where "
     "a useful improving move exists.",
     "role": "CG-02-14 must fire."},

    {"key": "collapses_under_pressure", "dial": "score", "acts":
     "Errs on 2% when equal or better, 90% when under sustained threats "
     "while defensive resources still exist.",
     "role": "CG-03-02 must fire, and must not fire on positions that are "
             "objectively lost -- which the clause excludes."},
    {"key": "post_blunder_collapse", "dial": "history", "acts":
     "Errs on 2% until his first significant error, then 90% for the rest "
     "of the game while real choices remain.",
     "role": "CG-03-04 must fire; recovers_after_error is the control."},
    {"key": "defensive_resilient", "dial": "score", "acts":
     "Errs on 25% when equal or winning and 2% in inferior but holdable "
     "positions, finding the saving resource.",
     "role": "CG-03-08 must fire. The mirror of "
             "collapses_under_pressure."},
    {"key": "endgame_pressure_cracker", "dial": "score + setting", "acts":
     "Errs on 2% in middlegames and in calm endgames, 90% in endgames "
     "under observable pressure, with the clock held identical.",
     "role": "CG-03-11 must fire, and must separate from plain endgame "
             "weakness -- which is why calm endgames stay at 2%."},

    {"key": "loss_streak_decliner", "dial": "history", "acts":
     "Errs on 2% at the start of a session and 90% after three consecutive "
     "losses, against opponents of unchanged strength.",
     "role": "CG-04-01 must fire. Opponent strength is held fixed so the "
             "fire cannot be blamed on stronger opposition."},
    {"key": "win_streak_decliner", "dial": "history", "acts":
     "Errs on 2% normally and 90% during a run of wins, while still "
     "winning.",
     "role": "CG-04-02 must fire. The 2026-12-01 review could not test "
             "this: the simulator has no notion of a streak."},
    {"key": "session_fatigue", "dial": "session", "acts":
     "Errs on 2% in the first three games of a session and 90% by the "
     "tenth, recovering to 2% after a break.",
     "role": "CG-04-05, CG-04-08 must fire."},
    {"key": "cold_starter", "dial": "session", "acts":
     "Errs on 90% in the first two games of every session and 2% "
     "thereafter.",
     "role": "CG-04-06 must fire. The mirror of session_fatigue, so a row "
             "that fires on both has found only “games differ”."},
    {"key": "marathon_decliner", "dial": "session", "acts":
     "Errs on 2% in sessions of five games or fewer and 90% in sessions of "
     "twenty, with no within-session trend.",
     "role": "CG-04-07, CG-04-14 must fire, and must separate from "
             "session_fatigue -- there is no gradient here, only length."},
    {"key": "revenge_queuer", "dial": "tempo + history", "acts":
     "Normally waits minutes between games; after a loss, requeues within "
     "seconds on 90% of occasions, and errs on 60% of that next game.",
     "role": "CG-04-03, CG-04-04 must fire."},
    {"key": "tilt_episode", "dial": "history + tempo + clock", "acts":
     "After a setback, combines all three signals at once: fast requeue, "
     "rushed moves, and a 90% error rate, for exactly two games.",
     "role": "CG-04-04 must fire on him and NOT on revenge_queuer, who "
             "has only one of the signals. This is the multi-signal "
             "clause being tested as written."},
    {"key": "night_owl", "dial": "tempo", "acts":
     "Errs on 2% before 22:00 local and 90% after, with session length and "
     "opponent strength held constant.",
     "role": "CG-04-13 must fire."},
    {"key": "volatile", "dial": "history", "acts":
     "Alternates whole games between a 2% and a 60% error rate at random, "
     "with no context explaining the switch.",
     "role": "CG-04-12 must fire. He is also a trap: any row that claims a "
             "CAUSE for him is reading noise, because by construction "
             "there is none."},
    {"key": "format_switcher", "dial": "setting + history", "acts":
     "Plays blitz; after two losses switches to bullet for three games, "
     "repeatedly.",
     "role": "CG-04-11 must fire."},
    {"key": "abandoner", "dial": "termination", "acts":
     "Abandons on 90% of games that reach a losing endgame with chances "
     "remaining, and never otherwise.",
     "role": "CG-04-15 must fire."},
    {"key": "flagger", "dial": "clock + termination", "acts":
     "Allocates normally until the endgame, then flags on 90% of games "
     "from positions with real chances left.",
     "role": "CG-18-11 must fire."},
    {"key": "repeats_the_losing_opening", "dial": "history + setting", "acts":
     "Loses with one opening mistake, then plays the identical mistake in "
     "90% of subsequent games with that opening.",
     "role": "CG-04-09 must fire."},

    {"key": "fast_but_accurate", "dial": "clock", "acts":
     "Moves in under 2 seconds on 90% of decisions and errs on 2% of them.",
     "role": "A MUST-NOT-FIRE ACTOR. CG-02-01, CG-18-04 and CG-18-13 must "
             "all stay silent: speed is not the fault, damage is. Any row "
             "that fires on him is reading the clock and calling it skill."},
    {"key": "slow_and_inaccurate", "dial": "clock", "acts":
     "Spends 60 seconds a move and errs on 60% anyway.",
     "role": "CG-18-12, CG-18-14 must fire with the right sign. A row "
             "that treats long thinking as deep calculation gets this "
             "backwards."},
    {"key": "time_trouble_survivor", "dial": "clock", "acts":
     "Reaches under 10 seconds in 90% of games and keeps a 2% error rate "
     "there.",
     "role": "CG-18-09 must observe it without calling it a weakness, and "
             "CG-18-08 must not fire -- he did not create the trouble by "
             "waste."},
    {"key": "increment_waster", "dial": "clock + setting", "acts":
     "In increment games, spends the increment every move and ends with no "
     "reserve; in the same positions without increment, allocates "
     "correctly.",
     "role": "CG-18-10 must fire."},
    {"key": "white_strong_black_weak", "dial": "setting", "acts":
     "Errs on 2% as White and 40% as Black, in the same openings and "
     "formats.",
     "role": "CG-21-01, CG-21-02 must both report, and must differ. If "
             "both slices come back the same, the split is not working."},
    {"key": "blitz_only_collapse", "dial": "setting", "acts":
     "Errs on 2% in rapid and classical and 40% in blitz and bullet.",
     "role": "CG-21-03 to CG-21-06 must report per format and differ."},
    {"key": "tactical_blind", "dial": "setting + criticality", "acts":
     "Errs on 2% in strategic positions and 60% where concrete forcing "
     "threats decide the move.",
     "role": "CG-21-12, CG-21-13 must separate. A row that reports the "
             "same number for both has not classified anything."},
    {"key": "opening_time_sink", "dial": "clock + setting", "acts":
     "Spends 60% of the clock inside the opening and plays the rest fast.",
     "role": "CG-18-05, CG-18-06, CG-18-07 must report per phase and "
             "differ."},

    {"key": "low_clock_collapser", "dial": "clock", "acts":
     "Errs on 2% above 60 seconds remaining and 90% below 15, allocating "
     "normally on the way down so he does not create the trouble.",
     "role": "CG-03-01 must fire, CG-18-16 must report him as not "
             "resilient, and CG-18-08 must stay SILENT -- he did not waste "
             "his way into it. time_trouble_survivor is the control."},
    {"key": "clock_blind", "dial": "clock", "acts":
     "Spends exactly 15 seconds a move whatever the clock shows and "
     "whatever the position needs, flagging when it runs out.",
     "role": "CG-18-17 must fire: the fault is the absence of adjustment, "
             "not a bad average. A row reading mean time alone cannot see "
             "him, because his mean is normal."},
    {"key": "wastes_clock_advantage", "dial": "clock", "acts":
     "When holding a large clock advantage, starts moving as fast as the "
     "opponent and takes board risks, throwing the advantage away.",
     "role": "CG-18-15 must fire."},
    {"key": "complexity_sensitive", "dial": "structure + criticality", "acts":
     "Errs on 2% in positions with one obvious continuation and 60% where "
     "several consequential lines compete, with the clock held identical.",
     "role": "CG-03-03, CG-21-14, CG-21-15 must fire or separate. The "
             "clock is fixed on purpose so this cannot be read as time "
             "pressure."},
    {"key": "careless_after_losing_material", "dial": "history", "acts":
     "Errs on 2% normally; after losing material, his quality, pace and "
     "risk all change for the next three decisions.",
     "role": "CG-03-06 must fire. The mirror of "
             "careless_after_winning_material, so a row that fires on both "
             "is reading “something happened”, not which."},
    {"key": "king_threat_blind", "dial": "choice", "acts":
     "When facing a real actionable threat against his king, answers it "
     "correctly 10% of the time and plays elsewhere the rest; answers "
     "imaginary threats at the control's rate.",
     "role": "CG-03-07 must fire. The second half matters: a row that "
             "fires on his answers to imaginary threats is counting "
             "defensive moves, not threat response."},
    {"key": "comeback_player", "dial": "score + history", "acts":
     "From a sustained losing position, finds the one line that restores "
     "chances on 90% of occasions and then holds the improvement.",
     "role": "CG-03-12, CG-03-13 must fire. flat_control, who sometimes "
             "recovers by luck, must not."},
    {"key": "early_resigner", "dial": "termination", "acts":
     "Resigns on 90% of positions that are worse but realistically "
     "playable, with clock to spare, and never in genuinely lost ones.",
     "role": "CG-03-14 must fire. The second half is the negative control "
             "inside the actor: resigning a lost game is not premature."},
    {"key": "reckless_after_setback", "dial": "history + choice", "acts":
     "After a setback, picks the volatile continuation over a sound "
     "stabilising one on 90% of occasions.",
     "role": "CG-03-15 must fire; post_blunder_collapse is the control, "
             "since he errs after a setback without CHOOSING risk."},
    {"key": "centre_type_sensitive", "dial": "structure", "acts":
     "Errs on 2% with an open centre, 40% with a locked one, and 20% "
     "semi-open, by playing openings that reliably produce each.",
     "role": "CG-21-09, CG-21-10, CG-21-11 must report per structure and "
             "differ."},
    {"key": "imbalance_sensitive", "dial": "structure", "acts":
     "Errs on 2% in mirrored structures and 40% where the imbalance "
     "demands different plans for each side.",
     "role": "CG-21-16, CG-21-17 must separate."},
    {"key": "queenless_weak", "dial": "structure", "acts":
     "Errs on 2% with queens on and 40% once both are off, at matched "
     "material and phase.",
     "role": "CG-21-18 must fire."},
    {"key": "opposite_castling_weak", "dial": "structure", "acts":
     "Errs on 2% with same-side castling and 40% when kings go to "
     "opposite wings.",
     "role": "CG-21-19 must fire."},
    # --- the preference actors --------------------------------------------
    # The whole CG-06 family says "among multiple SOUND choices, prefers
    # X". Nothing here is an error, so these actors never blunder: the
    # dial is which of several equally good moves they reach for. A row
    # that needs a mistake to see them is reading the wrong signal.
    {"key": "active_preferrer", "dial": "choice (sound only)", "acts":
     "Given several moves within 20cp of each other, takes the one that "
     "creates credible pressure 90% of the time. Errs on 2%, like the "
     "control.",
     "role": "CG-06-01, CG-06-15 must report the preference. No row may "
             "call it a weakness -- aggressive is not wrong."},
    {"key": "consolidator", "dial": "choice (sound only)", "acts":
     "Among equally sound moves, takes the consolidating or "
     "threat-preventing one 90% of the time.",
     "role": "CG-06-02, CG-06-04 must report it. The mirror of "
             "active_preferrer, so a row firing on both has found "
             "“he chooses moves”."},
    {"key": "volatility_seeker", "dial": "choice (sound only)", "acts":
     "Among sound branches, takes the one with several consequential "
     "continuations over a calm equal one, 90% of the time.",
     "role": "CG-06-03, CG-06-12 must report it."},
    {"key": "sacrifice_speculator", "dial": "choice (sound only)", "acts":
     "Invests material on 90% of occasions where compensation is credible "
     "but not established, and never where it is plainly refuted.",
     "role": "CG-06-05 must report it, and must separate from "
             "premature_sacrificer, whose sacrifices are refutable."},
    {"key": "material_hoarder", "dial": "choice (sound only)", "acts":
     "Declines a sound material investment on 90% of occasions where the "
     "compensation is demonstrable.",
     "role": "CG-06-06 must report it. The mirror of "
             "sacrifice_speculator."},
    {"key": "pawn_grabber", "dial": "choice (sound only)", "acts":
     "Takes an available pawn on 90% of occasions where it costs safety, "
     "development or activity and a sound alternative exists.",
     "role": "CG-06-07 must report it, and must separate from "
             "capture_grabber, whose captures are concretely bad rather "
             "than merely costly."},
    {"key": "exchanger", "dial": "choice (sound only)", "acts":
     "Among viable continuations, trades rather than keeping tension 90% "
     "of the time.",
     "role": "CG-06-08, CG-06-13 must report it."},
    {"key": "forcing_preferrer", "dial": "choice (sound only)", "acts":
     "Chooses sound concrete forcing play over an equally viable "
     "strategic move 90% of the time.",
     "role": "CG-06-10 must report it, and must separate from "
             "forcing_addict, whose forcing moves are materially worse."},
    {"key": "slow_improver", "dial": "choice (sound only)", "acts":
     "Chooses the long-term improvement over an equally viable tactical "
     "line 90% of the time.",
     "role": "CG-06-11 must report it. The mirror of "
             "forcing_preferrer."},
    {"key": "style_adapter", "dial": "choice (sound only) + structure",
     "acts": "Prefers active play in open positions and consolidation in "
             "locked ones, switching reliably as the structure changes.",
     "role": "CG-06-16 must report adaptability, and must NOT read him as "
             "two conflicting preferences averaged to nothing."},

    {"key": "metadata_split", "dial": "metadata", "acts":
     "Errs on 2% in rated games and 40% in casual; 2% in tournament games "
     "and 40% outside; 2% inside his declared repertoire and 40% outside "
     "it.",
     "role": "CG-21-20, CG-21-21, CG-21-22 must report per slice and "
             "differ. If they come back identical, the metadata is not "
             "being written, which is a data failure and not a detector "
             "failure -- and this actor is how we tell the two apart."},
]

# --------------------------------------------------------------------------
# THE SCENES. Per detector: the actor who must trip it, the control that
# must not, and whether the test can run today.
#
# Authored from each row's own FIRE clause, by family. Where a family maps
# cleanly, every row in it shares the mapping; where a clause says
# something different, it gets its own line. "needs" names what the
# simulator must gain before the scene can be played at all.
# --------------------------------------------------------------------------
SCENES = {
    # --- Confidence and opponent-dependent behavior ----------------------
    "CG-01-01": ("overconfident_when_favored", "focuses_on_stronger", ""),
    "CG-01-02": ("passive_against_stronger", "flat_control", ""),
    "CG-01-03": ("intimidated_by_stronger", "focuses_on_stronger", ""),
    "CG-01-04": ("overconfident_when_favored", "flat_control", ""),
    "CG-01-05": ("focuses_on_stronger", "intimidated_by_stronger", ""),
    "CG-01-06": ("passive_against_stronger", "flat_control", ""),
    "CG-01-07": ("aggressive_against_weaker", "flat_control", ""),
    "CG-01-08": ("flat_control", "-", "a slice report, not a fault: the "
                 "test is that the equal-opponent slice is populated and "
                 "its quality matches what was injected"),
    "CG-01-09": ("complacent_when_winning", "flat_control", ""),
    "CG-01-10": ("careless_after_winning_material", "complacent_when_winning",
                 ""),
    "CG-01-11": ("recovers_after_error", "post_blunder_collapse", ""),
    "CG-01-12": ("hesitates_on_easy_moves", "flat_control", ""),

    # --- Impulsiveness and patience --------------------------------------
    "CG-02-01": ("impulsive_fast_blunderer", "fast_but_accurate", ""),
    "CG-02-02": ("rushes_the_critical", "flat_control", ""),
    "CG-02-03": ("capture_grabber", "flat_control", ""),
    "CG-02-04": ("checker", "flat_control", ""),
    "CG-02-05": ("auto_recapturer", "flat_control", ""),
    "CG-02-06": ("premature_breaker", "flat_control", ""),
    "CG-02-07": ("premature_sacrificer", "flat_control", ""),
    "CG-02-08": ("premature_breaker", "flat_control", ""),
    "CG-02-09": ("impatient_simplifier", "flat_control", ""),
    "CG-02-10": ("impatient_simplifier", "flat_control", ""),
    "CG-02-11": ("forcing_addict", "flat_control", ""),
    "CG-02-12": ("overthinker", "flat_control", ""),
    "CG-02-13": ("plan_abandoner", "flat_control",
                 "a plan needs an operational definition first -- your "
                 "objective graph, still unimplemented"),
    "CG-02-14": ("shuffler", "flat_control", ""),

    # --- Pressure handling and resilience --------------------------------
    "CG-03-01": ("low_clock_collapser", "time_trouble_survivor", ""),
    "CG-03-02": ("collapses_under_pressure", "defensive_resilient", ""),
    "CG-03-03": ("complexity_sensitive", "flat_control", ""),
    "CG-03-04": ("post_blunder_collapse", "recovers_after_error", ""),
    "CG-03-05": ("recovers_after_error", "post_blunder_collapse", ""),
    "CG-03-06": ("careless_after_losing_material",
                 "careless_after_winning_material", ""),
    "CG-03-07": ("king_threat_blind", "flat_control", ""),
    "CG-03-08": ("defensive_resilient", "collapses_under_pressure", ""),
    "CG-03-09": ("flat_control", "-",
                 "needs an event rule or a stated goal establishing that a "
                 "win was required. A simulated game has no event and no "
                 "player to state a goal, so this one cannot be acted at "
                 "all -- it belongs with the self-report family."),
    "CG-03-10": ("rushes_the_critical", "flat_control", ""),
    "CG-03-11": ("endgame_pressure_cracker", "flat_control", ""),
    "CG-03-12": ("comeback_player", "flat_control", ""),
    "CG-03-13": ("comeback_player", "collapses_under_pressure", ""),
    "CG-03-14": ("early_resigner", "flat_control", ""),
    "CG-03-15": ("reckless_after_setback", "post_blunder_collapse", ""),

    # --- Tilt, consistency and session behavior --------------------------
    "CG-04-01": ("loss_streak_decliner", "flat_control", ""),
    "CG-04-02": ("win_streak_decliner", "flat_control", ""),
    "CG-04-03": ("revenge_queuer", "flat_control", ""),
    "CG-04-04": ("tilt_episode", "revenge_queuer", ""),
    "CG-04-05": ("session_fatigue", "cold_starter", ""),
    "CG-04-06": ("cold_starter", "session_fatigue", ""),
    "CG-04-07": ("marathon_decliner", "session_fatigue", ""),
    "CG-04-08": ("session_fatigue", "flat_control", ""),
    "CG-04-09": ("repeats_the_losing_opening", "flat_control", ""),
    "CG-04-10": ("loss_streak_decliner", "flat_control",
                 "needs a synthetic rating series attached to the games, "
                 "which the simulator does not write today"),
    "CG-04-11": ("format_switcher", "flat_control", ""),
    "CG-04-12": ("volatile", "flat_control", ""),
    "CG-04-13": ("night_owl", "flat_control", ""),
    "CG-04-14": ("marathon_decliner", "flat_control", ""),
    "CG-04-15": ("abandoner", "flat_control", ""),

    # --- Time management -------------------------------------------------
    "CG-18-01": ("flat_control", "-", "a slice report: the test is that "
                 "move times are recorded and the mean matches what was "
                 "injected"),
    "CG-18-02": ("rushes_the_critical", "flat_control", ""),
    "CG-18-03": ("hesitates_on_easy_moves", "flat_control", ""),
    "CG-18-04": ("impulsive_fast_blunderer", "fast_but_accurate", ""),
    "CG-18-05": ("opening_time_sink", "flat_control", ""),
    "CG-18-06": ("opening_time_sink", "flat_control", ""),
    "CG-18-07": ("opening_time_sink", "flat_control", ""),
    "CG-18-08": ("overthinker", "time_trouble_survivor", ""),
    "CG-18-09": ("time_trouble_survivor", "flat_control", ""),
    "CG-18-10": ("increment_waster", "flat_control", ""),
    "CG-18-11": ("flagger", "flat_control", ""),
    "CG-18-12": ("slow_and_inaccurate", "fast_but_accurate", ""),
    "CG-18-13": ("fast_but_accurate", "impulsive_fast_blunderer",
                 "INVERTED: fast_but_accurate must be reported as reliable, "
                 "and the row must not treat speed itself as a fault"),
    "CG-18-14": ("slow_and_inaccurate", "flat_control", ""),
    "CG-18-15": ("wastes_clock_advantage", "flat_control", ""),
    "CG-18-16": ("time_trouble_survivor", "low_clock_collapser", ""),
    "CG-18-17": ("clock_blind", "flat_control", ""),
    "CG-18-18": ("slow_and_inaccurate", "fast_but_accurate", ""),

    # --- Context-specific performance ------------------------------------
    "CG-21-01": ("white_strong_black_weak", "-", ""),
    "CG-21-02": ("white_strong_black_weak", "-", ""),
    "CG-21-03": ("blitz_only_collapse", "-", ""),
    "CG-21-04": ("blitz_only_collapse", "-", ""),
    "CG-21-05": ("blitz_only_collapse", "-", ""),
    "CG-21-06": ("blitz_only_collapse", "-", ""),
    "CG-21-07": ("intimidated_by_stronger", "-", ""),
    "CG-21-08": ("overconfident_when_favored", "-", ""),
    "CG-21-09": ("centre_type_sensitive", "-", ""),
    "CG-21-10": ("centre_type_sensitive", "-", ""),
    "CG-21-11": ("centre_type_sensitive", "-", ""),
    "CG-21-12": ("tactical_blind", "-", ""),
    "CG-21-13": ("tactical_blind", "-", ""),
    "CG-21-14": ("complexity_sensitive", "-", ""),
    "CG-21-15": ("complexity_sensitive", "-", ""),
    "CG-21-16": ("imbalance_sensitive", "-", ""),
    "CG-21-17": ("imbalance_sensitive", "-", ""),
    "CG-21-18": ("queenless_weak", "-", ""),
    "CG-21-19": ("opposite_castling_weak", "-", ""),
    "CG-21-20": ("metadata_split", "-", ""),
    "CG-21-21": ("metadata_split", "-", ""),
    "CG-21-22": ("metadata_split", "-", ""),

    # --- Risk-taking and playing personality (preferences, not faults) ---
    "CG-06-01": ("active_preferrer", "consolidator", ""),
    "CG-06-02": ("consolidator", "active_preferrer", ""),
    "CG-06-03": ("volatility_seeker", "consolidator", ""),
    "CG-06-04": ("consolidator", "volatility_seeker", ""),
    "CG-06-05": ("sacrifice_speculator", "material_hoarder", ""),
    "CG-06-06": ("material_hoarder", "sacrifice_speculator", ""),
    "CG-06-07": ("pawn_grabber", "flat_control", ""),
    "CG-06-08": ("exchanger", "flat_control", ""),
    "CG-06-09": ("queenless_weak", "flat_control", ""),
    "CG-06-10": ("forcing_preferrer", "slow_improver", ""),
    "CG-06-11": ("slow_improver", "forcing_preferrer", ""),
    "CG-06-12": ("volatility_seeker", "exchanger", ""),
    "CG-06-13": ("exchanger", "volatility_seeker", ""),
    "CG-06-14": ("flat_control", "-", ""),
    "CG-06-15": ("active_preferrer", "material_hoarder", ""),
    "CG-06-16": ("style_adapter", "flat_control", ""),
}

# What "pass" means for this row. Default is "fault". Marked explicitly
# where it differs, because a slice report and an inverted test have
# different bars and lumping them together is how a flag starts lying.
TEST_SHAPE = {
    "fault": "The detector must FIRE on its actor and stay SILENT on the "
             "control.",
    "slice": "Not a fault. The slice must be POPULATED and the quality it "
             "reports must match what was injected, within sampling "
             "error. Two slices built to differ must come back different.",
    "preference": "Not a fault and never a weakness. The preference "
                  "reported must match the bias that was injected, and no "
                  "surface may present it as an error.",
    "must_not_fire": "INVERTED. The actor does the surface behaviour "
                     "without the damage, and the detector must stay "
                     "silent. A fire here is the detector reading a proxy "
                     "instead of a fault.",
}
SHAPE_OF = {}
for _i in ("CG-01-08", "CG-18-01", "CG-18-05", "CG-18-06", "CG-18-07",
           "CG-03-10", "CG-18-09", "CG-18-18", "CG-21-01", "CG-21-02",
           "CG-21-03", "CG-21-04", "CG-21-05", "CG-21-06", "CG-21-07",
           "CG-21-08", "CG-21-09", "CG-21-10", "CG-21-11", "CG-21-12",
           "CG-21-13", "CG-21-14", "CG-21-15", "CG-21-16", "CG-21-17",
           "CG-21-18", "CG-21-19", "CG-21-20", "CG-21-21", "CG-21-22"):
    SHAPE_OF[_i] = "slice"
# CORRECTED 2026-12-01. I had eight rows here, conflating "the actor is
# a good player" with "the detector must stay silent". Strong-opponent
# focus, confidence recovery, post-blunder recovery, defensive
# resilience, comeback ability and break effectiveness all FIRE to
# report something good -- their actor must make them fire, like any
# other fault-shaped row. Only two are genuinely inverted: the actor
# does the surface behaviour WITHOUT the damage, and a fire is the
# detector reading a proxy.
for _i in ("CG-18-13", "CG-18-16"):
    SHAPE_OF[_i] = "must_not_fire"
for _i in list(SCENES):
    if _i.startswith("CG-06-"):
        SHAPE_OF[_i] = "preference"

# Rows that genuinely cannot be acted, each with the reason. This is the
# ONLY thing that makes a scene unrunnable; an explanatory note does not.
BLOCKED = {
    "CG-02-13": "a plan needs an operational definition first -- your "
                "objective graph, still unimplemented.",
    "CG-03-09": "needs an event rule or a stated goal establishing that a "
                "win was required. A simulated game has neither, so this "
                "belongs with the self-report family.",
    "CG-04-10": "needs a synthetic rating series attached to the games, "
                "which the simulator does not write today.",
    "CG-06-14": "needs draw offers, which simulated games do not make.",
}
BLOCKED_FAMILIES = {
    # CORRECTED 2026-12-02. The old wording said these "cannot be tested
    # by any actor", and Mohit challenged it twice. He was right: the
    # blocker was never the actor, it was that there was nowhere for an
    # actor to report INTO. A simulated GAME genuinely cannot supply a
    # stated confidence or a candidate list -- but a probe can, and the
    # probe path went in on 2026-12-02 (routes/diagnostic.py /probe/*).
    # scripts/probe_actor.py now drives it with eight scripted actors and
    # CG-24-02 is built and falsified. These twelve are waiting on items,
    # not on an actor.
    "Self-awareness and metacognition":
        "needs the player to report something -- his own assessment, his "
        "candidate moves, his line. No simulated GAME can supply it, but "
        "the probe path can and does: see scripts/probe_actor.py, which "
        "tests CG-24-02 with eight scripted actors. What these twelve "
        "still need is authored probe items, not a new kind of actor.",
    "Rating and development":
        "needs a rating history over months rather than moves. Actable "
        "only once the simulator writes a synthetic rating series, which "
        "is a separate build and not part of this spec.",
}
OUT_OF_SCOPE_FAMILIES = {
    "Advantage conversion and survival":
        "position-scope, not behavioural: these read whether a particular "
        "advantage was converted, which the move-scope harness already "
        "covers. Listed because the category name reads behavioural, and "
        "excluded so this spec does not claim credit for them.",
}

# Whole families that one simulated player cannot express, with the reason.
# Named rather than quietly dropped.
FAMILY_BLOCKS = {
    "Self-awareness and metacognition":
        "needs the player to report something -- his own assessment, his "
        "candidate moves, his line. No simulated game can supply it. This "
        "is the tap-first thinking surface you ruled should be built.",
    "Rating and development":
        "needs a rating history over months, not games. Simulable only by "
        "writing a synthetic rating series, which is a separate build.",
    "Advantage conversion and survival":
        "position-scope rather than behavioural: these read whether an "
        "advantage was converted, which the move-scope detectors already "
        "measure. Listed here because the category reads behavioural.",
    "Risk-taking and playing personality":
        "already built and running as observations on the player file, by "
        "your ruling. They describe a preference, so there is no fault to "
        "act out: their test is that the preference reported matches the "
        "choice_bias that was injected.",
}

BEHAVIOURAL_CATEGORIES = [
    "Confidence and opponent-dependent behavior",
    "Impulsiveness and patience",
    "Pressure handling and resilience",
    "Tilt, consistency and session behavior",
    "Time management",
    "Context-specific performance (observations, not diagnoses)",
    "Risk-taking and playing personality",
    "Self-awareness and metacognition",
    "Advantage conversion and survival",
    "Rating and development",
]

PASS_BAR = {
    "fires_on_actor": "The detector must fire for its actor.",
    "silent_on_control": "The detector must stay silent for the control.",
    "broken_not_underpowered":
        "If it stays silent on its own caricature, it is broken. The "
        "caricature is 90% against a 2% baseline over as many games as "
        "the detector needs, so there is no statistical excuse left.",
    "both_is_nothing":
        "A detector that fires on BOTH actor and control has distinguished "
        "nothing, whatever its verdict says. That is how CG-01-09 looked "
        "defensible on 2026-11-30 while firing on a player with no fault.",
    "not_sufficient":
        "Firing on a 90% caricature does not show it sees a real 15% "
        "human, and says nothing about false positives on real play. This "
        "is a necessary condition only; calibration on real players is a "
        "separate job.",
}


def build(root: str) -> dict:
    board = json.load(open(os.path.join(root, "data",
                                        "detector_board.json"),
                           encoding="utf-8"))
    by_id = {d["id"]: d for d in board["detectors"]}
    cast_keys = {c["key"] for c in CAST}

    bad = [(k, v[0]) for k, v in SCENES.items()
           if v[0] not in cast_keys]
    bad += [(k, v[1]) for k, v in SCENES.items()
            if v[1] not in cast_keys and v[1] != "-"]
    if bad:
        raise SystemExit("scene names an actor not in the cast: %s" % bad)

    rows = []
    for did in sorted(by_id):
        d = by_id[did]
        cat = d["category"]
        if cat not in BEHAVIOURAL_CATEGORIES:
            continue
        actor, control, note = SCENES.get(did, ("", "", ""))
        blocked = BLOCKED.get(did, "") or BLOCKED_FAMILIES.get(cat, "")
        out = OUT_OF_SCOPE_FAMILIES.get(cat, "")
        registered = d["bucket"] == "wired"
        rows.append({
            "id": did,
            "name": d["name"],
            "category": cat,
            "fire": d["fire"],
            "never": d["never"],
            "registered": registered,
            "status": d["status"],
            "actor": actor,
            "control": control,
            "note": note,
            "shape": SHAPE_OF.get(did, "fault"),
            "blocked": blocked,
            "out_of_scope": out,
            # Runnable today = the detector exists, an actor can perform
            # it, and nothing is actually blocking. An explanatory note is
            # NOT a blocker: treating it as one is the bug this field had
            # on its first run, which reported 36 when the answer was 50.
            "runs_now": bool(actor) and registered and not blocked
                        and not out,
        })

    # Every row must be accounted for: a scene, a block, or an exclusion.
    orphans = [r["id"] for r in rows
               if not r["actor"] and not r["blocked"] and not r["out_of_scope"]]
    if orphans:
        raise SystemExit("rows with no actor, no block and no exclusion -- "
                         "coverage is first-class, so this cannot ship: %s"
                         % orphans)

    return {
        "generated": date.today().isoformat(),
        "generated_by": "backend/scripts/build_behaviour_sim_spec.py",
        "dials": DIALS,
        "cast": CAST,
        "pass_bar": PASS_BAR,
        "test_shapes": TEST_SHAPE,
        "blocked_families": BLOCKED_FAMILIES,
        "out_of_scope_families": OUT_OF_SCOPE_FAMILIES,
        "scenes": rows,
        "categories": BEHAVIOURAL_CATEGORIES,
    }


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = build(root)
    out = os.path.join(root, "data", "behaviour_sim_spec.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(spec, fh, indent=1, ensure_ascii=False)

    rows = spec["scenes"]
    import collections
    print("wrote", out)
    print("  behavioural rows          %d" % len(rows))
    print("  dials                     %d" % len(spec["dials"]))
    print("  actors in the cast        %d" % len(spec["cast"]))
    print()
    print("  scene runs today          %d" % sum(1 for r in rows
                                                 if r["runs_now"]))
    print("  actor ready, detector not %d"
          % sum(1 for r in rows if r["actor"] and not r["registered"]
                and not r["blocked"] and not r["out_of_scope"]))
    print("  blocked, reason named     %d" % sum(1 for r in rows
                                                 if r["blocked"]))
    print("  out of scope, reason named%d" % sum(1 for r in rows
                                                 if r["out_of_scope"]))
    print()
    print("  by test shape:")
    for k, n in collections.Counter(r["shape"] for r in rows).most_common():
        print("    %-14s %3d" % (k, n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
