import { applyOf } from "./applyRow";
import { playFrom } from "@/lib/coachFile";

jest.mock("@/App", () => ({ API: "/api" }), { virtual: true });

test("the Apply row is read only with a real day", () => {
  expect(applyOf(new URLSearchParams("apply=play%3Acoach&day=2026-12-14"))).toEqual({ id: "play:coach", day: "2026-12-14" });
  expect(applyOf(new URLSearchParams("apply=play%3Acoach"))).toBeNull();
  expect(applyOf(new URLSearchParams("apply=play%3Acoach&day=today"))).toBeNull();
  expect(applyOf(new URLSearchParams(""))).toBeNull();
});

test("a position opens the page it is given, else the old one", () => {
  const navigate = jest.fn();
  const position = { fen: "8/8/8/8/8/8/8/K6k w - - 0 1", user_color: "white" };
  playFrom(position, navigate, "/play-with-coach-2?mode=practice&apply=play%3Acoach&day=2026-12-14");
  expect(navigate).toHaveBeenLastCalledWith("/play-with-coach-2?mode=practice&apply=play%3Acoach&day=2026-12-14");
  playFrom(position, navigate);
  expect(navigate).toHaveBeenLastCalledWith("/play-with-coach?mode=practice");
  expect(JSON.parse(sessionStorage.getItem("practice_position")).fen).toBe(position.fen);
});
