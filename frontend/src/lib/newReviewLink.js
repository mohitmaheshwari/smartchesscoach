// A game link from a page-2 page (Home 2, Progress 2) opens the new review.
// Without this the student landed on the old review and its long wait
// (tester, 14 Dec 2026). The review page only honours it for accounts that
// have the new review; for everyone else the link is the same as before.
export default function newReviewHref(href) {
  if (typeof href !== "string" || !href.startsWith("/game/")) return href;
  const [path, query = ""] = href.split("?");
  const params = new URLSearchParams(query);
  params.set("review", "new");
  return `${path}?${params.toString()}`;
}
