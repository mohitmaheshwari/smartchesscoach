import { namedMoments, placeOnWalk } from "./namedMoments";

const move = (n, san, mine) => ({ move_number: n, move_san: san, is_user_move: mine });
const GAME = [move(1, "e4", true), move(1, "e5", false), move(2, "Bxa6", true), move(2, "Bxa6", false), move(3, "Nf3", true)];

test("the named moves are found by number, move and whose it was, in game order", () => {
  const named = namedMoments([
    { move_number: 3, san: "Nf3", side: "you" },
    { move_number: 2, san: "Bxa6", side: "them" },
    { move_number: 9, san: "Qh5", side: "you" },
  ], GAME);
  expect(named.map((m) => m.index)).toEqual([3, 4]);
  expect(namedMoments(undefined, GAME)).toEqual([]);
  expect(namedMoments([{ move_number: 1, san: "e4", side: "you" }], null)).toEqual([]);
});

test("the walk runs from the first named move to the last", () => {
  const named = [{ index: 2 }, { index: 5 }];
  expect(placeOnWalk(named, -1).walking).toBe(false);
  expect(placeOnWalk(named, 2)).toMatchObject({ here: { index: 2 }, next: { index: 5 }, walking: true });
  expect(placeOnWalk(named, 3)).toMatchObject({ here: null, next: { index: 5 }, walking: true });
  expect(placeOnWalk(named, 5)).toMatchObject({ here: { index: 5 }, next: null, walking: true });
  expect(placeOnWalk(named, 6).walking).toBe(false);
  expect(placeOnWalk([], 0).walking).toBe(false);
});
