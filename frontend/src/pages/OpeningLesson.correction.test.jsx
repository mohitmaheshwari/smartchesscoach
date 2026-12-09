/** A correction rewrites the lesson for every student: only an admin sees it. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";
import OpeningLesson from "./OpeningLesson";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("react-router-dom", () => ({
  useParams: () => ({ openingKey: "k" }),
  useNavigate: () => mockNavigate,
  useLocation: () => ({ search: "", state: null }),
}), { virtual: true });
const mockNavigate = jest.fn();
jest.mock("chessground", () => ({ Chessground: jest.fn(() => ({ set() {}, destroy() {} })) }));
jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ ANALYTICS_EVENTS: {}, trackCurriculum: jest.fn() }), { virtual: true });
jest.mock("sonner", () => ({ toast: { error: jest.fn() } }));
jest.mock("@/components/ChessLoader", () => () => null, { virtual: true });
jest.mock("@/components/openings/InteractivePractice", () => () => null, { virtual: true });
jest.mock("@/components/openings/TrapPractice", () => () => null, { virtual: true });
jest.mock("@/components/openings/GuidedOpeningLesson", () => () => <div data-testid="lesson" />, { virtual: true });
jest.mock("@/components/openings/OpeningCorrectionDialog", () => ({
  OpeningCorrectionDialog: () => <div data-testid="correct" />,
}), { virtual: true });

let root;
let container;
async function show(user) {
  window.scrollTo = jest.fn();
  global.fetch = jest.fn(async (url) => ({
    ok: !url.includes("lesson-plan"),
    json: async () => ({ opening: { name: "Italian Game", color: "white", main_line: [] } }),
  }));
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<OpeningLesson user={user} />));
  await act(async () => {});
}
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const has = (id) => Boolean(container.querySelector(`[data-testid="${id}"]`));

test("a student is not offered it", async () => {
  await show({ user_id: "u", role: "user" });
  expect(has("lesson")).toBe(true);
  expect(has("correct")).toBe(false);
});

test("no user known: not offered", async () => {
  await show(undefined);
  expect(has("correct")).toBe(false);
});

test("an admin is", async () => {
  await show({ user_id: "u", role: "admin" });
  expect(has("correct")).toBe(true);
});
