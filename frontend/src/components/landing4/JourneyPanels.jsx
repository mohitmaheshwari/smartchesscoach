import HeroBoard from "@/components/brand/HeroBoard";

/**
 * The four little pictures on the journey cards.
 *
 * These are DRAWINGS OF OUR OWN SURFACES, not screenshots and not photographs.
 * They are built from plain markup here rather than captured, so they cannot
 * go stale against a page that has since changed, and so nothing on the public
 * page is a picture whose rights we cannot account for.
 *
 * The caption under the four cards tells the visitor they are illustrations.
 * Nothing in them states a fact about a real student.
 */

function Stage({ children }) {
  return (
    <div className="lc-mock-stage flex h-[132px] items-center justify-center overflow-hidden px-4">
      {children}
    </div>
  );
}

export function ReviewPanel() {
  return (
    <Stage>
      <div className="lc-mock w-full max-w-[210px] p-2.5">
        <p className="lc-mock-label">Game review</p>
        <div className="mt-2 flex items-center gap-2">
          <span aria-hidden="true" className="grid h-9 w-9 shrink-0 grid-cols-4 overflow-hidden rounded-[3px]">
            {Array.from({ length: 16 }, (_, i) => (
              <span key={i} style={{
                background: (Math.floor(i / 4) + i) % 2
                  ? "var(--lc-sq-dark)" : "var(--lc-sq-light)",
              }} />
            ))}
          </span>
          <span className="min-w-0">
            <span className="block truncate font-bold" style={{ color: "var(--lc-ink)" }}>
              Look at their reply.
            </span>
            <span className="block truncate" style={{ color: "var(--lc-muted)" }}>
              Revisit a key decision.
            </span>
          </span>
        </div>
      </div>
    </Stage>
  );
}

export function LessonPanel() {
  const steps = [
    { label: "Explore the idea", state: "done" },
    { label: "Work out a line", state: "now" },
    { label: "Practise independently", state: "todo" },
  ];
  return (
    <Stage>
      <div className="lc-mock w-full max-w-[200px] p-2.5">
        <p className="lc-mock-label">Today&rsquo;s learning</p>
        <ul className="mt-2 space-y-1.5">
          {steps.map((step) => (
            <li
              key={step.label}
              className="flex items-center gap-1.5 rounded-[4px] px-1.5 py-1"
              style={
                step.state === "now"
                  ? { background: "var(--lc-green)", color: "var(--lc-white)" }
                  : { color: step.state === "done" ? "var(--lc-ink)" : "var(--lc-muted)" }
              }
            >
              <span aria-hidden="true">
                {step.state === "done" ? "\u2713" : step.state === "now" ? "\u25CF" : "\u25CB"}
              </span>
              <span className="truncate">{step.label}</span>
            </li>
          ))}
        </ul>
      </div>
    </Stage>
  );
}

export function BoardPanel() {
  return (
    <Stage>
      <div className="lc-board relative w-full max-w-[112px]">
        <HeroBoard
          fen="r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1"
          arrow={false}
          caption={null}
          plain
        />
        <span
          className="lc-mock-pill absolute -bottom-2 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full px-2.5 py-1"
        >
          Play with Coach
        </span>
      </div>
    </Stage>
  );
}

export function ProgressPanel() {
  const rows = [
    ["Guided practice", "\u2713"],
    ["Independent try", "\u2713"],
    ["Review in games", "\u2304"],
  ];
  return (
    <Stage>
      <div className="lc-mock w-full max-w-[200px] p-2.5">
        <p className="lc-mock-label">Learning progress</p>
        <ul className="mt-2 space-y-1.5">
          {rows.map(([label, mark]) => (
            <li
              key={label}
              className="flex items-center justify-between gap-2 pb-1"
              style={{ borderBottom: "1px solid var(--lc-line)", color: "var(--lc-muted)" }}
            >
              <span className="truncate">{label}</span>
              <span aria-hidden="true" style={{ color: "var(--lc-accent)" }}>{mark}</span>
            </li>
          ))}
        </ul>
      </div>
    </Stage>
  );
}
