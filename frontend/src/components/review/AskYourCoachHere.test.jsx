/**
 * The game-review chat asks about the move he is looking at, and says so.
 * ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec.
 */
import { act } from "react";
import { createRoot } from "react-dom/client";

global.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
// A NORMAL fake, never { virtual: true }: lucide-react is installed, and jest
// 27 gives a virtual fake a different module id from a normal one. Whichever
// file a worker reaches first fixes that id for the rest, so faking one
// package both ways across files flakes late in a full run and passes alone.
// See noVirtualMockOfInstalledPackage.test.js.
jest.mock("lucide-react", () => new Proxy({}, { get: () => () => null }));

const AskYourCoachHere = require("./AskYourCoachHere").default;
const { aboutLine, readyQuestions, WHY_BAD, WHAT_INSTEAD, THEIR_THREAT, PLAN, WHOLE_GAME } =
  require("./AskYourCoachHere");

const HIS_MISTAKE = { move_number: 14, move_san: "Nxe4", is_user_move: true };
const THEIRS = { move_number: 14, move_san: "Bb5", is_user_move: false };

let container;
let root;
let sent;
let reply;
let fail;

beforeEach(() => {
  sent = [];
  fail = false;
  reply = { success: true, response: "That knight had nothing holding it.", subject_san: "Nxe4" };
  global.fetch = jest.fn((url, options = {}) => {
    // The gate check is not something said to the coach, so it stays out of
    // `sent`: every count below is about what reached the coach.
    if (String(url).includes("/chat/available")) {
      return Promise.resolve({ ok: true, json: async () => ({ available: true }) });
    }
    sent.push({ url: String(url), body: options.body ? JSON.parse(options.body) : null });
    return fail ? Promise.reject(new Error("down"))
                : Promise.resolve({ ok: true, json: async () => reply });
  });
});

afterEach(async () => {
  await act(async () => root && root.unmount());
  container?.remove();
  delete global.fetch;
});

async function mount(props = {}) {
  container = document.createElement("div");
  document.body.appendChild(container);
  await act(async () => {
    root = createRoot(container);
    root.render(<AskYourCoachHere gameId="g1" {...props} />);
  });
}

async function rerender(props = {}) {
  await act(async () => root.render(<AskYourCoachHere gameId="g1" {...props} />));
}

const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const all = (id) => Array.from(container.querySelectorAll(`[data-testid="${id}"]`));

async function tap(text) {
  const btn = Array.from(container.querySelectorAll("button")).find((b) => b.textContent === text);
  if (!btn) throw new Error(`no button "${text}"`);
  await act(async () => btn.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

async function type(text) {
  const input = q("review-ask-input");
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
  await act(async () => {
    setter.call(input, text);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

// ---------------------------------------------------- what it is about

test("his own move is written the way the move list writes it", () => {
  expect(aboutLine(HIS_MISTAKE, true)).toBe("14.Nxe4");
  expect(aboutLine(HIS_MISTAKE, false)).toBe("14...Nxe4");
});

test("the opponent's move sits on the other side of the dots", () => {
  expect(aboutLine(THEIRS, true)).toBe("14...Bb5");
  expect(aboutLine(THEIRS, false)).toBe("14.Bb5");
});

test("before he steps anywhere there is no move to name", () => {
  expect(aboutLine(null, true)).toBe("");
});

test("the page says which move the question is about", async () => {
  await mount({ move: HIS_MISTAKE, userWhite: false });
  expect(q("review-ask-about").textContent).toContain("About 14...Nxe4");
});

// ------------------------------------------- the ready questions fit the place

test("why it is bad is offered only where the move is faulted", () => {
  expect(readyQuestions(HIS_MISTAKE, true)).toContain(WHY_BAD);
  expect(readyQuestions(HIS_MISTAKE, false)).not.toContain(WHY_BAD);
  expect(readyQuestions(HIS_MISTAKE, false)).toContain(PLAN);
});

test("the card's own why button wins, so he is not asked to pick between two", () => {
  expect(readyQuestions(HIS_MISTAKE, true, true)).not.toContain(WHY_BAD);
  // He is not left with less to ask: the slot goes to a real question.
  expect(readyQuestions(HIS_MISTAKE, true, true)).toHaveLength(3);
  expect(readyQuestions(HIS_MISTAKE, true, true)).toContain(WHAT_INSTEAD);
});

test("with no card button the chat keeps the why", () => {
  expect(readyQuestions(HIS_MISTAKE, true, false)).toContain(WHY_BAD);
});

test("what they are threatening is asked only on their move", () => {
  expect(readyQuestions(THEIRS, false)).toContain(THEIR_THREAT);
  expect(readyQuestions(HIS_MISTAKE, true)).not.toContain(THEIR_THREAT);
});

test("it never offers to tell him what to play on a move that is not his", () => {
  expect(readyQuestions(THEIRS, false)).not.toContain(WHAT_INSTEAD);
});

test("with no move yet, the whole game is the only thing to ask about", () => {
  expect(readyQuestions(null, false)).toEqual([WHOLE_GAME]);
});

// ------------------------------------------------- what reaches the server

test("it sends the move number and whose move, and never a position", async () => {
  await mount({ move: HIS_MISTAKE, faulted: true });
  await tap(WHY_BAD);
  expect(sent.length).toBe(1);
  expect(sent[0].url).toContain("/coach/play/chat");
  expect(sent[0].body.game_id).toBe("g1");
  expect(sent[0].body.move_number).toBe(14);
  expect(sent[0].body.is_user_move).toBe(true);
  expect(sent[0].body.message).toBe(WHY_BAD);
  expect(sent[0].body.surface).toBe("game_review");
  // THE PAGE MUST NOT NAME ITS OWN POSITION. The server walks the game's own
  // PGN; a page that could send a FEN could ask the coach about a game this
  // student never played.
  expect(sent[0].body.fen).toBeUndefined();
  expect(JSON.stringify(sent[0].body)).not.toMatch(/[pnbrqk1-8]{3,}\/[pnbrqk1-8]{3,}/i);
});

test("the conversation so far goes with a follow-up, on the same board", async () => {
  await mount({ move: HIS_MISTAKE, faulted: true });
  await tap(WHY_BAD);
  expect(q("review-ask-answer")).not.toBeNull();
  await type("And if he takes?");
  await tap("Ask");
  expect(sent.length).toBe(2);
  expect(sent[1].body.history).toEqual([
    { role: "user", content: WHY_BAD },
    { role: "coach", content: "That knight had nothing holding it." },
  ]);
  expect(sent[1].body.move_number).toBe(14);
});

test("it asks about the move he has stepped to, not the one he opened on", async () => {
  await mount({ move: HIS_MISTAKE, faulted: true });
  await rerender({ move: { move_number: 21, move_san: "Rd8", is_user_move: true } });
  expect(q("review-ask-about").textContent).toContain("About 21.Rd8");
  await tap(PLAN);
  expect(sent.length).toBe(1);
  expect(sent[0].body.move_number).toBe(21);
});

test("it does not ask twice while the coach is still answering", async () => {
  let release;
  global.fetch = jest.fn((url, options = {}) => {
    // The gate answers at once; only the coach's reply is held open.
    if (String(url).includes("/chat/available")) {
      return Promise.resolve({ ok: true, json: async () => ({ available: true }) });
    }
    sent.push({ url: String(url), body: JSON.parse(options.body) });
    return new Promise((resolve) => {
      release = () => resolve({ ok: true, json: async () => reply });
    });
  });
  await mount({ move: HIS_MISTAKE, faulted: true });
  await tap(WHY_BAD);
  await tap(WHY_BAD);
  expect(sent.length).toBe(1);
  await act(async () => release());
});

// ------------------------------------------------- the answer on the page

test("the coach's words land on the page", async () => {
  await mount({ move: HIS_MISTAKE, faulted: true });
  await tap(WHY_BAD);
  expect(q("review-ask-answer").textContent).toBe("That knight had nothing holding it.");
});

test("a coach who cannot answer says so, and invents nothing", async () => {
  fail = true;
  await mount({ move: HIS_MISTAKE, faulted: true });
  await tap(WHY_BAD);
  expect(q("review-ask-answer").textContent).toContain("could not answer just now");
});

test("the question is kept with the move it was asked on", async () => {
  await mount({ move: HIS_MISTAKE, userWhite: false, faulted: true });
  await tap(WHY_BAD);
  await rerender({ move: { move_number: 21, move_san: "Rd8", is_user_move: true }, userWhite: false });
  // He has stepped on. The answer he already has still names its own move, so
  // a page of answers is never a page of answers to unknown positions.
  expect(all("review-ask-turn")[0].textContent).toContain("(14...Nxe4)");
  expect(q("review-ask-about").textContent).toContain("About 21...Rd8");
});

/* The phone sheet. On a phone the box used to sit under the card, so reading
   an answer pushed the board off the top of the screen -- and the answer is
   about a move he can only follow on the board (20 Dec). */
describe("on a phone", () => {
  test("it shows only the questions until he asks one", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true });
    expect(all("review-ask-ready").length).toBeGreaterThan(0);
    expect(q("review-ask-input")).toBeNull();
    expect(q("review-ask-coach").dataset.sheet).toBeUndefined();
  });

  test("tapping a question opens the sheet and asks it, not one then the other", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true });
    await tap(WHY_BAD);
    expect(q("review-ask-coach").dataset.sheet).toBe("open");
    expect(sent).toHaveLength(1);
    expect(sent[0].body.message).toBe(WHY_BAD);
    expect(q("review-ask-answer").textContent).toContain("nothing holding it");
  });

  test("the sheet does not cover the whole screen", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true });
    await tap(WHY_BAD);
    const cls = q("review-ask-coach").className;
    expect(cls).toContain("fixed");
    expect(cls).toContain("bottom-0");
    // Under 40vh, so the bottom row of the board stays visible: at 52vh the
    // sheet covered it (coordinator, 21 Dec, reading the shots).
    const vh = Number((cls.match(/max-h-\[(\d+)vh\]/) || [])[1]);
    expect(vh).toBeGreaterThan(0);
    expect(vh).toBeLessThanOrEqual(40);
    expect(cls).toContain("overflow-y-auto");
    expect(cls).toContain("env(safe-area-inset-bottom");
  });

  test("it brings the board back into view before opening over it", async () => {
    const scrolled = [];
    const boardRef = { current: { scrollIntoView: (o) => scrolled.push(o) } };
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true, boardRef });
    expect(scrolled).toHaveLength(0);
    await tap(WHY_BAD);
    expect(scrolled).toHaveLength(1);
    expect(scrolled[0].block).toBe("start");
  });

  test("he can close it and get the questions back", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true });
    await tap(WHY_BAD);
    await act(async () => q("review-ask-close")
      .dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(q("review-ask-coach").dataset.sheet).toBeUndefined();
    expect(q("review-ask-input")).toBeNull();
  });

  test("stepping to another move closes it: the question was about the old one", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: true });
    await tap(WHY_BAD);
    expect(q("review-ask-coach").dataset.sheet).toBe("open");
    await rerender({ move: { move_number: 15, move_san: "Bb5", is_user_move: true },
                     faulted: true, phone: true });
    expect(q("review-ask-coach").dataset.sheet).toBeUndefined();
  });

  test("on a wide screen nothing is a sheet", async () => {
    await mount({ move: HIS_MISTAKE, faulted: true, phone: false });
    expect(q("review-ask-input")).not.toBeNull();
    expect(q("review-ask-coach").dataset.sheet).toBeUndefined();
    expect(q("review-ask-coach").className).not.toContain("fixed");
  });
});

describe("which screens get the sheet", () => {
  const widths = (matches) => {
    window.matchMedia = jest.fn().mockImplementation((query) => ({
      matches, media: query,
      addEventListener: jest.fn(), removeEventListener: jest.fn(),
    }));
  };

  afterEach(() => { delete window.matchMedia; });

  it("asks the screen when nothing is passed, and a phone gets the sheet", async () => {
    widths(true);
    await mount({ move: HIS_MISTAKE, faulted: true });
    await tap(WHY_BAD);
    expect(q("review-ask-coach").getAttribute("data-sheet")).toBe("open");
  });

  it("a desktop never gets the sheet, whatever the review's layout is", async () => {
    // `wide` is true only in the new phone review on a computer, so the old
    // phone={!wide} made a 1440px desktop a phone (shot run, 20 Dec).
    widths(false);
    await mount({ move: HIS_MISTAKE, faulted: true });
    expect(q("review-ask-about")).toBeTruthy();
    await tap(WHY_BAD);
    expect(q("review-ask-coach").getAttribute("data-sheet")).toBe(null);
  });
});


it("the typing box comes before the ready questions, so it is never the part cut off", async () => {
  // On a phone the sheet is short and scrolls. The box he types in must be
  // above the questions (coordinator, 21 Dec: it was not visible in the shot).
  await mount({ move: HIS_MISTAKE, phone: true, faulted: true });
  await tap(WHY_BAD);
  const box = q("review-ask-input");
  const first = all("review-ask-ready")[0];
  expect(box && first).toBeTruthy();
  expect(box.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING)
    .toBeTruthy();
});

/* The switch. "Ask your coach" is off on the game-review page until its
   answers pass the bar, so the page must show nothing rather than a coach
   that cannot answer (coordinator, 22 Dec). */

it("renders nothing at all when the route is off", async () => {
  global.fetch = jest.fn((url) => {
    sent.push({ url: String(url), body: null });
    // The gate's own answer: 404, the same as anything that is not there.
    return Promise.resolve({ ok: false, status: 404, json: async () => ({}) });
  });
  await mount({ move: HIS_MISTAKE, faulted: true });
  expect(container.textContent).toBe("");
  expect(q("review-ask-coach")).toBeNull();
});

it("asks whether it is open before it says anything to the coach", async () => {
  global.fetch = jest.fn((url) => {
    sent.push({ url: String(url), body: null });
    return Promise.resolve({ ok: false, status: 404, json: async () => ({}) });
  });
  await mount({ move: HIS_MISTAKE, faulted: true });
  // One GET to the gate, and no chat call at all.
  expect(sent).toHaveLength(1);
  expect(sent[0].url).toContain("/coach/play/chat/available");
  expect(sent.some((s) => s.url.endsWith("/coach/play/chat"))).toBe(false);
});

it("a failed check counts as off, so it fails closed", async () => {
  global.fetch = jest.fn(() => Promise.reject(new Error("down")));
  await mount({ move: HIS_MISTAKE, faulted: true });
  expect(container.textContent).toBe("");
});

it("shows up as usual when the route is open", async () => {
  await mount({ move: HIS_MISTAKE, faulted: true });
  expect(q("review-ask-coach")).not.toBeNull();
});
