/* §06, §08, §13, §14, §15 — the editorial spine of the page.
 *
 * None of these is a card grid. §06 is a sequence that deliberately breaks on
 * its third beat; §08 arranges six observations around one object; §13 is a
 * two-column comparison with a shared rule; §14 is a ruled timeline; §15 is an
 * index, set like the back matter of a book.
 */
import React from "react";
import { motion, useReducedMotion } from "framer-motion";
import LiveBoard from "@/components/brand/LiveBoard";
import { Band, Figure, Hold, MaskedLines, Mark, PieceSilhouette, Rise, Tag, useInView } from "./v3shared";

/* ══════════ §06 Why do mistakes return? ══════════ */

const FORK_DIAGRAM = "6k1/5ppp/8/8/3n4/8/5P1P/3RQ1K1 b - - 0 1";
const FORK_IN_GAME = "r4rk1/pp3ppp/2p5/8/3n4/2P5/PP3P1P/R2RQ1K1 b - - 0 1";

export function MistakesReturn() {
  const reduce = useReducedMotion();
  const [ref, seen] = useInView({ threshold: 0.3 });

  return (
    <Band tone="parchment" id="why" className="relative py-20 sm:py-28 lg:py-32">
      <Hold>
        <div className="lg:grid lg:grid-cols-[minmax(0,42%)_minmax(0,1fr)] lg:gap-20">
          {/* left: the heading and the large still */}
          <div className="lg:sticky lg:top-24 lg:h-fit lg:self-start">
            <Mark tone="copper">The problem</Mark>
            <MaskedLines className="v3-section-h mt-6" style={{ color: "var(--v3-ink)" }}
                         lines={["You've solved", "the puzzles."]} />
            <MaskedLines className="v3-section-h" delay={0.08} style={{ color: "var(--v3-ink)" }}
                         lines={["You've learned", "the tactics."]} />
            <MaskedLines className="v3-section-h italic" delay={0.16} style={{ color: "var(--v3-copper)" }}
                         lines={["So why do the same", "mistakes keep", "returning?"]} />
            <p className="v3-lead v3-measure mt-8" style={{ color: "var(--v3-body)" }}>
              Because knowing a pattern and finding it are two different skills,
              and almost nothing you can buy trains the second one.
            </p>
          </div>

          {/* right: three moments. The third one breaks the rhythm. */}
          <ol ref={ref} className="mt-14 lg:mt-0">
            {/* 01 */}
            <li className="v3-rule pb-10 pt-10 first:pt-0">
              <div className="flex items-start gap-6">
                <span className="v3-mark v3-tnum shrink-0 pt-1.5" style={{ color: "var(--v3-muted)" }}>01</span>
                <div className="min-w-0 flex-1">
                  <h3 className="v3-feature-h" style={{ color: "var(--v3-ink)" }}>You know what a fork is.</h3>
                  <p className="v3-text v3-measure mt-3" style={{ color: "var(--v3-body)" }}>
                    A knight attacking two things at once. You could explain it to someone else.
                  </p>
                </div>
                <Figure className="hidden w-[170px] shrink-0 sm:block lg:w-[205px]">
                  <LiveBoard fen={FORK_DIAGRAM} moves={["Nf3+"]} ply={1} frame={false}
                             glows={[{ square: "f3", tone: "primary" }]} showLast={false} />
                </Figure>
              </div>
            </li>
            {/* 02 */}
            <li className="v3-rule pb-10 pt-10">
              <div className="flex items-start gap-6">
                <span className="v3-mark v3-tnum shrink-0 pt-1.5" style={{ color: "var(--v3-muted)" }}>02</span>
                <div className="min-w-0 flex-1">
                  <h3 className="v3-feature-h" style={{ color: "var(--v3-ink)" }}>You solve it in training.</h3>
                  <p className="v3-text v3-measure mt-3" style={{ color: "var(--v3-body)" }}>
                    Eight seconds. The board is clean, and you already know a tactic is there — that is
                    what a puzzle tells you before you look.
                  </p>
                </div>
                <Figure className="hidden w-[170px] shrink-0 sm:block lg:w-[205px]">
                  <LiveBoard fen={FORK_DIAGRAM} moves={["Nf3+"]} ply={1} frame={false}
                             glows={[{ square: "f3", tone: "primary" }, { square: "e1", tone: "primary" }]} showLast={false} />
                </Figure>
              </div>
            </li>

            {/* 03 — the break. Full width, darker, bigger board, no number
                alignment with the two above. The rhythm is supposed to fail
                here, because this is where the player's chess fails. */}
            <motion.li
              initial={reduce ? false : { opacity: 0, y: 26 }}
              animate={reduce || seen ? { opacity: 1, y: 0 } : { opacity: 0, y: 26 }}
              transition={{ duration: 0.7, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}
              className="relative mt-10 lg:-mr-10"
            >
              <div className="relative overflow-hidden rounded-[14px] p-7 sm:p-9"
                   style={{ background: "var(--v3-navy)" }}>
                <span aria-hidden="true" className="pointer-events-none absolute inset-0 opacity-40"
                      style={{ backgroundImage: "url(/art/shaft.svg)", backgroundSize: "cover" }} />
                <div className="relative sm:flex sm:items-start sm:gap-8">
                  <div className="min-w-0 flex-1">
                    <span className="v3-mark v3-tnum" style={{ color: "var(--v3-gold)" }}>03 — in a real game</span>
                    <h3 className="v3-feature-h mt-4" style={{ color: "var(--v3-navy-text)" }}>
                      The same fork. You played something else.
                    </h3>
                    <p className="v3-text v3-measure mt-4" style={{ color: "var(--v3-navy-muted)" }}>
                      Same knight, same two targets, one extra rank of pieces and nobody
                      telling you to look. This is the position that decides your rating,
                      and it is the one nothing you practise looks like.
                    </p>
                    <p className="v3-lead mt-6 italic v3-display" style={{ color: "var(--v3-navy-text)" }}>
                      “What happened differently when you had to find it during your game?”
                    </p>
                    <p className="v3-cap mt-3" style={{ color: "var(--v3-navy-muted)" }}>
                      That is the question the whole product is built to answer.
                    </p>
                  </div>
                  <div className="mt-7 w-full shrink-0 sm:mt-0 sm:w-[210px] v3-dark">
                    <LiveBoard fen={FORK_IN_GAME} ply={0} showLast={false} light />
                  </div>
                </div>
              </div>
            </motion.li>
          </ol>
        </div>
      </Hold>
    </Band>
  );
}

/* ══════════ §08 The player behind every move ══════════ */

const DIMENSIONS = [
  { k: "understanding", label: "Chess understanding", note: "What you genuinely know, as opposed to what you have read." },
  { k: "decisions", label: "Decision-making", note: "How a move gets chosen once more than one looks playable." },
  { k: "attention", label: "Attention", note: "What you were looking at, and what was off to the side of it." },
  { k: "preferences", label: "Playing preferences", note: "The kind of position you steer towards when nobody is watching." },
  { k: "habits", label: "Thinking habits", note: "The things you do every game without deciding to." },
  { k: "learning", label: "Learning development", note: "Whether a lesson held up the second time, unprompted." },
];

const OBSERVATIONS = [
  "You often find promising attacking ideas.",
  "You may benefit from checking the opponent's response before committing.",
  "Let's explore why you preferred the safer continuation here.",
];

export function PlayerBehind() {
  return (
    <Band tone="ivory" id="player" className="relative py-20 sm:py-28 lg:py-32">
      <span aria-hidden="true" className="pointer-events-none absolute inset-0"
            style={{ backgroundImage: "url(/art/paper.svg)", backgroundSize: "300px", opacity: 0.35, mixBlendMode: "multiply" }} />
      <Hold className="relative">
        <div className="max-w-[760px]">
          <Mark>What the coach is reading</Mark>
          <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }}
                       lines={["There is a player", "behind every move."]} />
          <p className="v3-lead mt-7" style={{ color: "var(--v3-body)" }}>
            An engine evaluates the position. A coach is trying to work out what
            you were thinking when you were standing in it.
          </p>
        </div>

        {/* One object, observations around it. Not six cards. */}
        <div className="relative mt-16 lg:mt-24">
          <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,370px)_minmax(0,1fr)] lg:items-center lg:gap-12">
            {/* left three */}
            <ul className="space-y-10">
              {DIMENSIONS.slice(0, 3).map((d, i) => (
                <Rise key={d.k} delay={i * 0.07}>
                  <li className="lg:text-right">
                    <h3 className="v3-feature-h" style={{ color: "var(--v3-ink)" }}>{d.label}</h3>
                    <p className="v3-text mt-2 lg:ml-auto v3-measure-tight" style={{ color: "var(--v3-body)" }}>{d.note}</p>
                  </li>
                </Rise>
              ))}
            </ul>

            {/* the object */}
            <Rise delay={0.12} className="relative my-14 lg:my-0">
              <div className="relative mx-auto w-[230px] sm:w-[280px] lg:w-full">
                <span aria-hidden="true" className="absolute inset-x-6 bottom-3 h-10 rounded-[50%]"
                      style={{ background: "rgb(23 28 38 / 0.22)", filter: "blur(22px)" }} />
                <span aria-hidden="true" className="absolute inset-0 -z-10 rounded-full"
                      style={{ background: "radial-gradient(60% 55% at 58% 28%, rgb(255 255 255), rgb(246 243 236 / 0) 72%)" }} />
                <PieceSilhouette piece="white-knight" tone="stone" className="relative mx-auto w-full" />
              </div>
              <p className="v3-cap mt-5 text-center" style={{ color: "var(--v3-muted)" }}>
                Six things a coach watches. One student.
              </p>
            </Rise>

            {/* right three */}
            <ul className="space-y-10">
              {DIMENSIONS.slice(3).map((d, i) => (
                <Rise key={d.k} delay={0.2 + i * 0.07}>
                  <li>
                    <h3 className="v3-feature-h" style={{ color: "var(--v3-ink)" }}>{d.label}</h3>
                    <p className="v3-text v3-measure-tight mt-2" style={{ color: "var(--v3-body)" }}>{d.note}</p>
                  </li>
                </Rise>
              ))}
            </ul>
          </div>
        </div>

        {/* what it sounds like */}
        <div className="v3-rule mt-16 pt-10 lg:mt-24">
          <div className="lg:grid lg:grid-cols-[minmax(0,32%)_minmax(0,1fr)] lg:gap-16">
            <p className="v3-mark" style={{ color: "var(--v3-cobalt)" }}>What it sounds like</p>
            <ul className="mt-6 space-y-5 lg:mt-0">
              {OBSERVATIONS.map((o, i) => (
                <Rise key={o} delay={i * 0.06}>
                  <li className="v3-display italic" style={{ color: "var(--v3-ink)", fontSize: "clamp(1.25rem,2vw,1.6rem)", lineHeight: 1.45 }}>
                    “{o}”
                  </li>
                </Rise>
              ))}
            </ul>
          </div>
        </div>

        <div className="mt-12 lg:grid lg:grid-cols-[minmax(0,32%)_minmax(0,1fr)] lg:gap-16">
          <div />
          <div>
            <p className="v3-feature-h v3-measure" style={{ color: "var(--v3-ink)" }}>
              Your coach is learning how to coach you —{" "}
              <em className="italic" style={{ color: "var(--v3-cobalt)" }}>not assigning you a personality score.</em>
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <Tag kind="illustration" />
              <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
                Observations like these come from detectors that read your moves, and
                the coach reasons about what they mean. They are written here as
                examples. Not every behaviour we want to read is built yet, and the
                ones that are have to clear an accuracy bar before they are allowed
                to say anything to you.
              </p>
            </div>
          </div>
        </div>
      </Hold>
    </Band>
  );
}

/* ══════════ §13 Strengths and individuality ══════════ */

const STUDENTS = [
  {
    k: "attacker",
    name: "Student A",
    strength: "Enjoys active, attacking play",
    watch: "May underestimate the counterplay it allows",
    objective: "Keep the attacking creativity. Add one pass over their reply before committing.",
    piece: "white-queen",
  },
  {
    k: "solid",
    name: "Student B",
    strength: "Prefers solid, well-defended positions",
    watch: "May let active opportunities go by",
    objective: "Keep the positional discipline. Practise taking the chances already on the board.",
    piece: "black-bishop",
  },
];

export function TwoStudents() {
  return (
    <Band tone="parchment" id="individuality" className="py-20 sm:py-28 lg:py-32">
      <Hold>
        <div className="max-w-[760px]">
          <Mark tone="copper">Individuality</Mark>
          <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }}
                       lines={["Become a better version", "of your own chess player."]} />
          <p className="v3-lead mt-7" style={{ color: "var(--v3-body)" }}>
            Two students at the same rating. The same coach. Almost nothing in
            common about what they should work on next.
          </p>
        </div>

        <div className="mt-14 grid gap-px sm:grid-cols-2" style={{ background: "var(--v3-border)" }}>
          {STUDENTS.map((s, i) => (
            <Rise key={s.k} delay={i * 0.1}>
              <div className="h-full px-6 py-9 sm:px-9 sm:py-12" style={{ background: "var(--v3-ivory)" }}>
                <div className="flex items-start justify-between gap-5">
                  <div>
                    <p className="v3-mark" style={{ color: "var(--v3-muted)" }}>{s.name}</p>
                    <p className="v3-cap mt-1.5" style={{ color: "var(--v3-muted)" }}>Same rating as the other</p>
                  </div>
                  <PieceSilhouette piece={s.piece} tone={s.piece.startsWith("white") ? "ivory" : "walnut"}
                                   className="w-16 shrink-0 sm:w-20" />
                </div>

                <h3 className="v3-feature-h mt-8" style={{ color: "var(--v3-ink)" }}>{s.strength}</h3>
                <p className="v3-text mt-3" style={{ color: "var(--v3-body)" }}>{s.watch}</p>

                <div className="v3-rule mt-8 pt-6">
                  <p className="v3-mark" style={{ color: "var(--v3-cobalt)" }}>Coaching objective</p>
                  <p className="v3-lead mt-3" style={{ color: "var(--v3-ink)" }}>{s.objective}</p>
                </div>
              </div>
            </Rise>
          ))}
        </div>

        <div className="mt-10 flex flex-wrap items-baseline gap-x-4 gap-y-3">
          <p className="v3-section-h" style={{ color: "var(--v3-ink)" }}>
            Same rating. Different players.{" "}
            <em className="italic" style={{ color: "var(--v3-copper)" }}>Different coaching.</em>
          </p>
        </div>
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <Tag kind="illustration" />
          <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
            Two written examples. Neither way of playing is the better one, and
            the coach's job is not to turn the first student into the second.
          </p>
        </div>
      </Hold>
    </Band>
  );
}

/* ══════════ §14 Your Chess Journey ══════════ */

const MILESTONES = [
  { when: "Week one", what: "Your games come in and get read", detail: "Every game you have already played is material. Nothing needs to be re-played for the coach to start." },
  { when: "Early on", what: "One habit gets named", detail: "Not a list of nine weaknesses. The one that is costing you the most games right now." },
  { when: "With help", what: "You find it when prompted", detail: "The coach sets the position up and asks. Getting it right here is a good sign and not yet the result." },
  { when: "Unprompted", what: "You find it on your own", detail: "The same shape turns up in a new game, nobody says anything, and you see it. This is the one that counts." },
  { when: "After that", what: "The teaching moves on", detail: "A habit that has closed stops being mentioned, and the next one takes its place." },
];

export function JourneyV3() {
  return (
    <Band tone="ivory" id="journey" className="relative py-20 sm:py-28 lg:py-32">
      <Hold>
        <div className="lg:grid lg:grid-cols-[minmax(0,40%)_minmax(0,1fr)] lg:gap-20">
          <div className="lg:sticky lg:top-24 lg:h-fit lg:self-start">
            <Mark>Your chess journey</Mark>
            <MaskedLines className="v3-major mt-6" style={{ color: "var(--v3-ink)" }}
                         lines={["See the player", "you're becoming."]} />
            <p className="v3-lead v3-measure mt-7" style={{ color: "var(--v3-body)" }}>
              A rating graph tells you the score. It does not tell you what
              changed about the way you play, which is the part you can act on.
            </p>
            <div className="mt-8 border-l-2 pl-5" style={{ borderColor: "var(--v3-copper)" }}>
              <p className="v3-display italic" style={{ color: "var(--v3-ink)", fontSize: "clamp(1.15rem,1.6vw,1.4rem)", lineHeight: 1.5 }}>
                “You are not losing to tactics any more. You are losing the
                positions you were already winning. That is a different problem,
                and a better one to have.”
              </p>
              <p className="v3-cap mt-3" style={{ color: "var(--v3-muted)" }}>How a coach's note would read</p>
            </div>
          </div>

          <ol className="relative mt-14 lg:mt-0">
            <span aria-hidden="true" className="absolute bottom-4 left-[7px] top-4 w-px" style={{ background: "var(--v3-border)" }} />
            {MILESTONES.map((m, i) => {
              const independent = m.when === "Unprompted";
              return (
                <Rise key={m.what} delay={i * 0.06}>
                  <li className="relative py-7 pl-10 first:pt-0">
                    <span aria-hidden="true" className="absolute left-0 top-[34px] h-[15px] w-[15px] rounded-full border-2 first:top-[6px]"
                          style={{
                            background: independent ? "var(--v3-cobalt)" : "var(--v3-ivory)",
                            borderColor: independent ? "var(--v3-cobalt)" : "var(--v3-border)",
                          }} />
                    <p className="v3-mark" style={{ color: independent ? "var(--v3-cobalt)" : "var(--v3-muted)" }}>{m.when}</p>
                    <h3 className="v3-feature-h mt-2" style={{ color: "var(--v3-ink)" }}>{m.what}</h3>
                    <p className="v3-text v3-measure mt-2" style={{ color: "var(--v3-body)" }}>{m.detail}</p>
                  </li>
                </Rise>
              );
            })}
          </ol>
        </div>

        <div className="v3-rule mt-14 pt-8">
          <div className="flex flex-wrap items-center gap-3">
            <Tag kind="preview" />
            <p className="v3-cap v3-measure" style={{ color: "var(--v3-muted)" }}>
              A Progress page exists in the product today. The journey view composed
              above — a coach's note, milestones, and the difference between finding
              something when prompted and finding it on your own — is how we intend
              it to read, not a screenshot of what ships right now. No timeframe and
              no rating gain is promised anywhere on this page.
            </p>
          </div>
        </div>
      </Hold>
    </Band>
  );
}

/* ══════════ §15 Product breadth — an index, not a grid ══════════ */

const INDEX = [
  { name: "Game Review", note: "Your last game read move by move, under two tabs: The game, and Carry forward.", state: "live" },
  { name: "Play With Coach", note: "A full game against an engine set near your level, with the coach watching.", state: "live" },
  { name: "Practice from your games", note: "Positions pulled out of your own blunders, served back later.", state: "live" },
  { name: "Opening learning", note: "Lessons and quizzes on the openings that keep appearing in your games.", state: "live" },
  { name: "Progress", note: "Where your habits and chances are tracked over time.", state: "live" },
  { name: "Watch With Coach", note: "A game replayed with the coach stopping to explain. On per account.", state: "restricted" },
  { name: "Coaching conversation", note: "Answering the coach in your own words inside a review. Pilot, one account.", state: "restricted" },
];

const STATE_COPY = { live: "Available today", restricted: "Limited pilot" };

export function ProductIndex() {
  return (
    <Band tone="white" id="product" className="py-20 sm:py-24 lg:py-28">
      <Hold>
        <div className="lg:grid lg:grid-cols-[minmax(0,34%)_minmax(0,1fr)] lg:gap-16">
          <div>
            <Mark>What is in it</Mark>
            <h2 className="v3-section-h mt-5" style={{ color: "var(--v3-ink)" }}>One coach. Several rooms.</h2>
            <p className="v3-text v3-measure mt-5" style={{ color: "var(--v3-body)" }}>
              These are not separate products with separate scores. They are
              places the same coaching relationship happens.
            </p>
            <div className="v3-rule mt-10 pt-6">
              <p className="v3-mark" style={{ color: "var(--v3-muted)" }}>Not on this list</p>
              <p className="v3-cap v3-measure-tight mt-3" style={{ color: "var(--v3-muted)" }}>
                A chat surface exists in the codebase but no page opens it, so it
                is not a feature you could use and we have left it off. The same
                rule applied to everything else here: if nothing routes to it, it
                is not on the list.
              </p>
            </div>
          </div>

          <ul className="mt-10 lg:mt-0">
            {INDEX.map((f) => (
              <li key={f.name} className="v3-rowhover v3-rule py-5 first:border-t-0 first:pt-0 sm:flex sm:items-baseline sm:gap-6">
                <h3 className="v3-ui shrink-0 font-bold sm:w-[200px]" style={{ color: "var(--v3-ink)" }}>{f.name}</h3>
                <p className="v3-text mt-1 flex-1 sm:mt-0" style={{ color: "var(--v3-body)" }}>{f.note}</p>
                <span className="v3-cap mt-2 inline-block shrink-0 font-semibold sm:mt-0 sm:w-[110px] sm:text-right"
                      style={{ color: f.state === "live" ? "var(--v3-positive)" : "var(--v3-muted)" }}>
                  {STATE_COPY[f.state]}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </Hold>
    </Band>
  );
}
