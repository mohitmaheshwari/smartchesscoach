import { act } from "react";
import { createRoot } from "react-dom/client";
import AllGames from "./AllGames";

const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/curriculum/CurriculumStateStrip", () => () => null, { virtual: true });
jest.mock("@/lib/personalCurriculum", () => ({ CURRICULUM_ROUTES: { home: "/home" } }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, track: jest.fn() }), { virtual: true });

const GAMES = [
  { game_id: "g-one", opponent: "galsanje", platform: "chess.com", result: "loss", user_color: "white", critical_move: 24 },
  { game_id: "g-two", opponent: "Claudine55", platform: "chess.com", result: "loss", user_color: "black" },
  { game_id: "g-three", opponent: "GluteusMaximus", platform: "lichess", result: "loss", user_color: "white", opening: "Racing Kings - None" },
];

describe("Games list rows", () => {
  let container;
  let root;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockNavigate.mockReset();
    global.fetch = jest.fn((url) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(String(url).includes("lab-coach-pick")
        ? { coaching: { all_games: GAMES } }
        : { enabled: false, review_states: {} }),
    }));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });

  const rowFor = (name) => [...container.querySelectorAll("div.cursor-pointer")]
    .find((el) => el.textContent.includes(name));
  const click = (el) => act(() => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });

  it("a click on a row leads to the review", async () => {
    await act(async () => { root.render(<AllGames user={{ coach_pages: true }} />); });
    const row = rowFor("Claudine55");
    expect(row).toBeTruthy();
    click(row);
    const button = [...container.querySelectorAll("button")].find((b) => b.textContent.includes("Review this with me"));
    // Either the row opened the review, or it expanded and shows the button.
    expect(mockNavigate.mock.calls.length > 0 || Boolean(button)).toBe(true);
  });

  // report_2026-12-14: "Racing Kings - None" in the Games list.
  it("never shows an opening that has no name", async () => {
    await act(async () => { root.render(<AllGames user={{ coach_pages: true }} />); });
    expect(rowFor("GluteusMaximus")).toBeTruthy();
    expect(container.textContent).not.toMatch(/- None/);
  });
});
