import newReviewHref from "./newReviewLink";

test("a game link opens the new review at the same move", () => {
  expect(newReviewHref("/game/g1?move=24")).toBe("/game/g1?move=24&review=new");
  expect(newReviewHref("/game/g1")).toBe("/game/g1?review=new");
});

test("other links are left alone", () => {
  expect(newReviewHref("/play-with-coach-2")).toBe("/play-with-coach-2");
  expect(newReviewHref(null)).toBe(null);
});
