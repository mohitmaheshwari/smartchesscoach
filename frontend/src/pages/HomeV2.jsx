import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { ArrowRight, Swords } from "lucide-react";
import { Chess } from "chess.js";
import { API } from "@/App";
import Layout from "@/components/Layout";
import HeroBoard from "@/components/brand/HeroBoard";
import PressButton from "@/components/brand/PressButton";

/**
 * Home, second pass.
 *
 * Two things this fixes beyond the look:
 *
 * 1. The live page reads `dash.last_session` off /home/dashboard-v2, but that
 *    endpoint returns `last_battle` -- `last_session` only comes from
 *    /home/coach-home, which Home never calls. So the "your last game" block
 *    at HomePageNew.jsx:528 can never render. This reads `last_battle`.
 * 2. At 1440px the live page shows no board at all; the phone layout does.
 *    A chess product's first screen should be a position.
 *
 * Simplicity is the point. One board, one sentence, two actions.
 */

const squaresOf = (fen, san) => {
  if (!fen || !san) return { from: null, to: null };
  try {
    const game = new Chess(fen);
    const move = game.move(san, { sloppy: true });
    return move ? { from: move.from, to: move.to } : { from: null, to: null };
  } catch (e) {
    return { from: null, to: null };
  }
};

const RESULT_WORD = { win: "Won", loss: "Lost", draw: "Drew" };

export default function HomeV2() {
  const navigate = useNavigate();
  const [battle, setBattle] = useState(null);
  const [focus, setFocus] = useState(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const readJson = async (path) => {
      try {
        const res = await fetch(`${API}${path}`, { credentials: "include" });
        return res.ok ? await res.json() : null;
      } catch (e) {
        return null;
      }
    };
    (async () => {
      const [dash, act] = await Promise.all([
        readJson("/home/dashboard-v2"),
        readJson("/coach/active-focus"),
      ]);
      if (dash?.last_battle) setBattle(dash.last_battle);
      if (act) setFocus(act);
      setReady(true);
    })();
  }, []);

  const arrow = useMemo(
    () => squaresOf(battle?.fen, battle?.your_move),
    [battle?.fen, battle?.your_move]
  );

  const habit =
    focus?.coaching_context?.primary_focus?.title ||
    focus?.coaching_context?.primary_focus?.topic_label ||
    battle?.lesson_label ||
    null;

  const resultWord = RESULT_WORD[battle?.result] || battle?.result || "";

  return (
    <Layout>
      <div className="experience-page mx-auto w-full max-w-[1180px] px-5 py-8 sm:px-8 lg:py-12">

        <div className="mb-8 flex flex-wrap items-baseline justify-between gap-3">
          <h1 className="font-heading text-title font-bold tracking-[-0.03em] text-foreground">
            Let&rsquo;s look at your last game.
          </h1>
          {battle?.opponent && (
            <p className="text-note text-muted-foreground">
              {resultWord} vs {battle.opponent}
              {battle.opening ? ` · ${battle.opening}` : ""}
            </p>
          )}
        </div>

        <div className="grid grid-cols-1 items-start gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-14">

          {/* the board, always the first thing on the page */}
          <div className="mx-auto w-full max-w-[520px]">
            {battle?.fen ? (
              <HeroBoard
                fen={battle.fen}
                from={arrow.from}
                to={arrow.to}
                moveLabel={battle.move_number ? `Move ${battle.move_number}` : "Your game"}
                caption={battle.your_move ? `You played ${battle.your_move} here.` : "Here is where it turned."}
                line={
                  battle.behavior ||
                  (battle.best_move
                    ? `${battle.best_move} was the move that kept your advantage.`
                    : "Open the review and we will walk it through together.")
                }
              />
            ) : (
              // No game read yet. An empty brown square reads as a broken
              // board, so show a real one in the starting position -- it is
              // honest (nothing has happened yet) and the page still looks
              // like a chess product to a brand-new account.
              <HeroBoard
                fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
                from={null}
                to={null}
                moveLabel="Not started"
                caption="Your first read will appear here."
                line="Connect Chess.com or Lichess and the coach begins on your next game."
              />
            )}
          </div>

          {/* the coach */}
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, delay: 0.15, ease: [0.22, 1, 0.36, 1] }}
            className="mt-10 lg:mt-0"
          >
            {habit && (
              <div
                className="rounded-[18px] p-6"
                style={{
                  background: "rgb(var(--cg-accent-rgb) / 0.08)",
                  border: "1px solid rgb(var(--cg-accent-rgb) / 0.22)",
                }}
              >
                <p
                  className="text-meta font-bold uppercase tracking-[0.18em]"
                  style={{ color: "rgb(var(--cg-accent-rgb))" }}
                >
                  What we are working on
                </p>
                <p className="mt-2.5 font-heading text-lead font-bold leading-snug tracking-[-0.02em] text-foreground">
                  {habit}
                </p>
              </div>
            )}

            <div className="mt-6 flex flex-col gap-3 sm:flex-row">
              {battle?.game_id && (
                <PressButton onClick={() => navigate(`/game/${battle.game_id}`)} testId="home-v2-review">
                  Walk it through <ArrowRight className="h-[18px] w-[18px]" />
                </PressButton>
              )}
              <PressButton tone="quiet" onClick={() => navigate("/play-with-coach")} testId="home-v2-play">
                <Swords className="h-[18px] w-[18px]" /> Play a game
              </PressButton>
            </div>

            {ready && !battle && (
              <p className="mt-6 text-note leading-relaxed text-muted-foreground">
                No game has been read yet. Connect Chess.com or Lichess and the
                coach starts on your next one.
              </p>
            )}
          </motion.div>
        </div>
      </div>
    </Layout>
  );
}
