import { act } from "react";
import { createRoot } from "react-dom/client";
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
import { HabitProgress } from "./PostGameLesson";

global.IS_REACT_ACT_ENVIRONMENT = true;

// report_2026-12-14: "overconfidence - avoided this game!" on the end screen.
it("shows a habit's name, never one of our ids", () => {
  const container = document.createElement("div");
  const root = createRoot(container);
  const habits = { violations: [], improved: ["Big Mistakes While Winning", "overconfidence", "early_queen"] };
  act(() => root.render(<HabitProgress habits={habits} />));
  const text = container.textContent;
  act(() => root.unmount());
  expect(text).toContain("Big Mistakes While Winning - avoided this game!");
  expect(text).not.toMatch(/overconfidence|early_queen/);
});
