import { act } from "react";
import { createRoot } from "react-dom/client";
import LandingCoach from "./LandingCoach";
import { DEMO_FEN, DEMO_ANSWER } from "@/components/landing4/DemoMoment";

const mockNavigate = jest.fn();
const mockTrack = jest.fn();

jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("framer-motion", () => {
  const React = require("react");
  const cache = {};
  const motion = new Proxy({}, {
    get: (_, tag) => {
      if (!cache[tag]) {
        cache[tag] = React.forwardRef(({
          children, initial, animate, exit, transition, whileInView,
          whileHover, whileTap, viewport, ...props
        }, ref) => React.createElement(tag, { ...props, ref }, children));
      }
      return cache[tag];
    },
  });
  return { motion, AnimatePresence: ({ children }) => children, useReducedMotion: () => true };
});
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: {
    FUNNEL_LANDING_VIEWED: "funnel_landing_viewed",
    FUNNEL_LANDING_CTA_CLICKED: "funnel_landing_cta_clicked",
  },
  track: (...args) => mockTrack(...args),
}), { virtual: true });

describe("the public landing page", () => {
  let container;
  let root;

  const render = async ({ signupsOpen = true } = {}) => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ signups_open: signupsOpen, auth_url: "https://google.test/oauth" }),
    });
    await act(async () => root.render(<LandingCoach />));
  };

  const click = async (testId) => {
    const el = container.querySelector(`[data-testid="${testId}"]`);
    if (!el) throw new Error(`no element with data-testid="${testId}"`);
    await act(async () => {
      el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
  };

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockReset();
    mockTrack.mockReset();
    window.sessionStorage.clear();
    Element.prototype.scrollIntoView = jest.fn();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("leads with the coach knowing the student's own game", async () => {
    await render();
    expect(container.querySelector("h1").textContent).toContain("A chess coach who knows");
    expect(container.querySelector("h1").textContent).toContain("your game");
  });

  // If the position is edited, this fails on purpose. Re-run
  // backend/scripts/verify_landing_demo_position.py before changing it: the
  // board on the landing page must not be a drawing that looks like chess.
  it("shows the position that was proved with the engine, and no other", async () => {
    await render();
    expect(DEMO_FEN).toBe("r4rk1/pp3ppp/2pb1n2/8/7q/2N5/PPP1BPPP/R2Q1RK1 w - - 0 1");
    expect(DEMO_ANSWER).toBe("h2");
    // the pieces of that FEN really reached the DOM
    const pieces = [...container.querySelectorAll('img[src^="/pieces/"]')].map((i) => i.getAttribute("src"));
    expect(pieces).toContain("/pieces/black-queen.svg");
    expect(pieces).toContain("/pieces/black-bishop.svg");
  });

  it("gives a reason, not just a tick, when the student picks the right square", async () => {
    await render();
    expect(container.querySelector('[data-testid="demo-reply"]')).toBeNull();
    await click("demo-option-h2");
    const reply = container.querySelector('[data-testid="demo-reply"]');
    expect(reply).not.toBeNull();
    expect(reply.textContent).toContain("where the two lines cross");
  });

  it("tells a near miss why it is a near miss", async () => {
    await render();
    await click("demo-option-f2");
    const reply = container.querySelector('[data-testid="demo-reply"]').textContent;
    expect(reply).toContain("never reaches f2");
    expect(reply).not.toContain("where the two lines cross");
  });

  it("asks for an invite, not Google, while signups are closed", async () => {
    await render({ signupsOpen: false });
    await click("hero-meet-coach");
    expect(mockNavigate).toHaveBeenCalledWith("/invite?from=hero");
    expect(global.fetch).not.toHaveBeenCalledWith(
      expect.stringContaining("/auth/google/login"),
      expect.anything(),
    );
  });

  it("starts sign-in when signups are open", async () => {
    await render({ signupsOpen: true });
    await click("hero-meet-coach");
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/auth/google/login"),
      expect.anything(),
    );
    expect(mockNavigate).not.toHaveBeenCalledWith("/invite?from=hero");
  });

  it("keeps a way in for academies and parents", async () => {
    await render({ signupsOpen: true });
    await click("academy-link");
    expect(mockNavigate).toHaveBeenCalledWith(
      `/login?signup=1&redirect_to=${encodeURIComponent("/academy/start?who=parent")}`,
    );
  });

  // The look Mohit picked: serif headlines whose accent words are a real
  // italic element, not a coloured span. If someone flattens the headings back
  // to plain text this fails.
  it("writes the accent words as italic inside the serif headlines", async () => {
    await render();
    const heads = [...container.querySelectorAll(".lc-display")];
    expect(heads.length).toBeGreaterThan(5);
    const accents = [...container.querySelectorAll(".lc-display em")].map((e) => e.textContent.trim());
    expect(accents).toEqual(expect.arrayContaining([
      "your game.", "knowing why.", "Think it through.",
      "one step at a time.", "a rating.", "first move.",
      "thoughtful chess player.",
    ]));
  });

  // The demo card is white and sits on the green band. The band paints its
  // headings white, so without this marker the question was white text on a
  // white card -- a real bug that shipped past every DOM test, because the
  // words were in the DOM the whole time. The marker is what makes it legible.
  it("marks the demo card so the green band does not paint its words white", async () => {
    await render();
    const band = container.querySelector(".lc-band");
    expect(band).not.toBeNull();
    const card = band.querySelector(".lc-on-white");
    expect(card).not.toBeNull();
    expect(card.textContent).toContain("what is Black threatening");
    // the question really is inside the marked card, not merely on the page
    expect(card.querySelector(".lc-display").textContent).toContain("what is Black threatening");
    // and the card's plain text is inside it too. The first fix named the
    // heading classes one at a time and left a bare <span> white on white.
    expect(card.textContent).toContain("Your coach");
    expect(card.textContent).toContain("Threat awareness");
  });

  // The landing page has its own look. It must not leak into the rest of the
  // app, which is dark. Every selector in its stylesheet stays under .lc-.
  it("keeps its styles to itself", () => {
    const fs = require("fs");
    const path = require("path");
    const css = fs.readFileSync(
      path.join(__dirname, "..", "styles", "landing-coach.css"), "utf8",
    );
    const selectors = css
      .replace(/\/\*[\s\S]*?\*\//g, "")        // drop comments
      .split("}")
      .map((block) => block.split("{")[0].trim())
      .filter(Boolean)
      .flatMap((group) => group.split(",").map((one) => one.trim()))
      .filter(Boolean);
    expect(selectors.length).toBeGreaterThan(10);
    const leaks = selectors.filter((sel) => !sel.startsWith(".lc-"));
    expect(leaks).toEqual([]);
  });

  // The page may only promise what the code does. These are the three things
  // the reference design asked for that could not be proved -- see
  // chessguru_tasks/LANDING/claims_table.md.
  it("promises nothing the code cannot do today", async () => {
    await render();
    await click("faq-4");
    const text = container.textContent;
    // the positive anchor, so this test cannot pass on an empty page
    expect(text).toContain("a coaching game each day");
    expect(text).toContain("Pro is not open yet");
    expect(text).not.toMatch(/unlimited/i);
    expect(text).not.toContain("how you think");
    expect(text).not.toContain("What were you trying to do");
  });
});
