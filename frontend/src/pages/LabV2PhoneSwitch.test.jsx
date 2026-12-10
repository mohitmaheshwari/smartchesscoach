import React, { act } from "react";
import { createRoot } from "react-dom/client";

import LabV2 from "./LabV2";

const mockNavigate = jest.fn();

jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useParams: () => ({ gameId: "game-1" }),
  useSearchParams: () => [new URLSearchParams(), jest.fn()],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: { FUNNEL_REVIEW_OPENED: "review_opened" },
  track: jest.fn(),
}), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/LichessBoard", () => ({ fen }) => <div data-testid="lab-board">{fen}</div>, { virtual: true });
jest.mock("@/components/FeedbackModal", () => () => null, { virtual: true });
jest.mock("@/components/GameDecryptionV5", () => ({ phoneTwo, wide, reviewEnd }) => (
  <div data-testid="decrypt-view" data-new={String(Boolean(phoneTwo))} data-wide={String(Boolean(wide))}>
    {reviewEnd?.({ words: [], moments: [], closing: "Look at every check.", about: "king_safety" })}
  </div>
), { virtual: true });
jest.mock("@/components/Lab/CoachInsightPanel", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachSession", () => () => null, { virtual: true });
jest.mock("@/components/Lab/CoachAction", () => () => null, { virtual: true });
jest.mock("@/components/coach/CoachMovePanel", () => () => null, { virtual: true });
jest.mock("@/components/experience/CanonicalReviewFocus", () => () => null, { virtual: true });
jest.mock("@/components/shared/FlagMoveDialog", () => ({ InlineFlag: () => null }), { virtual: true });
jest.mock("@/hooks/usePuzzleSubmissionIdentity", () => () => ["submission-1", jest.fn()], { virtual: true });
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));
jest.mock("framer-motion", () => ({
  motion: new Proxy({}, { get: () => ({ children, ...props }) => <div {...props}>{children}</div> }),
}));

const response = (body) => ({ ok: true, status: 200, json: () => Promise.resolve(body) });

describe("the new phone review is a second page", () => {
  let container;
  let root;
  const el = (id) => container.querySelector(`[data-testid="${id}"]`);

  const open = async ({ userId, on = true, phone = true }) => {
    window.matchMedia = () => ({ matches: phone, addEventListener: jest.fn(), removeEventListener: jest.fn() });
    global.fetch = jest.fn((url) => Promise.resolve(response(
      url.endsWith("/page-two") ? { on, pages: on ? ["review_2"] : [] }
        : url.endsWith("/games/game-1") ? { user_color: "white", opponent_name: "Opponent", result: "1-0", pgn: "1. e4 e5 *" }
          : {})));
    root = createRoot(container);
    await act(async () => root.render(<LabV2 user={{ user_id: userId }} />));
    await act(async () => { for (let i = 0; i < 16; i += 1) await Promise.resolve(); });
  };
  const again = async (options) => { act(() => root.unmount()); await open(options); };

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    window.scrollTo = jest.fn();
    window.localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    delete window.matchMedia;
    delete global.fetch;
  });

  test("the usual review opens first; each has a link to the other, and the choice is kept", async () => {
    await open({ userId: "pilot" });
    expect(el("decrypt-view").dataset.new).toBe("false");
    expect(el("view-mode-tabs")).not.toBeNull();
    expect(el("phone-review-switch").textContent).toBe("Try the new phone review");

    act(() => el("phone-review-switch").click());
    expect(el("decrypt-view").dataset.new).toBe("true");
    expect(el("decrypt-view").dataset.wide).toBe("false");
    expect(el("phone-review-header")).not.toBeNull();
    expect(el("phone-review-switch").textContent).toBe("Back to the usual review");

    await again({ userId: "pilot" });
    expect(el("decrypt-view").dataset.new).toBe("true");

    act(() => el("phone-review-switch").click());
    expect(el("decrypt-view").dataset.new).toBe("false");
    await again({ userId: "pilot" });
    expect(el("decrypt-view").dataset.new).toBe("false");
  });

  test("a computer has its own switch and its own choice", async () => {
    window.localStorage.setItem("cg-phone-review-2:pilot", "1");
    await open({ userId: "pilot", phone: false });
    expect(el("decrypt-view").dataset.new).toBe("false");
    expect(el("view-mode-tabs")).not.toBeNull();
    expect(el("phone-review-switch").textContent).toBe("Try the new review");

    act(() => el("phone-review-switch").click());
    expect(el("decrypt-view").dataset).toMatchObject({ new: "true", wide: "true" });
    expect(el("phone-review-header").textContent).toContain("Back to the usual review");
    await again({ userId: "pilot", phone: false });
    expect(el("decrypt-view").dataset.new).toBe("true");

    act(() => el("phone-review-switch").click());
    expect(el("decrypt-view").dataset.new).toBe("false");
    await again({ userId: "pilot", phone: true });
    expect(el("decrypt-view").dataset.new).toBe("true");
  });

  test("a stored choice means nothing for any other account", async () => {
    window.localStorage.setItem("cg-phone-review-2:student", "1");
    window.localStorage.setItem("cg-review-2:student", "1");
    await open({ userId: "student", on: false, phone: false });
    expect(el("phone-review-switch")).toBeNull();
    expect(el("decrypt-view").dataset.new).toBe("false");
    await again({ userId: "student", on: false });
    expect(el("phone-review-switch")).toBeNull();
    expect(el("decrypt-view").dataset.new).toBe("false");
  });
});
