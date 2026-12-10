/**
 * Which position sits beside the coach's letter, and which insight starts open
 * below it, so the same board is not shown twice when there is another.
 */
export function letterBoard(data) {
  const insights = (data?.player?.dimensions || []).flatMap((d) => d.insights || []);
  const all = [...insights, ...(data?.strengths || [])].flatMap((x) => x.examples || []);
  const meant = data?.note?.links?.[0]?.href;
  const example = data?.note
    ? data.note.example || all.find((e) => meant && e.href === meant) || null
    : null;
  const other = insights.find((i) => i.examples?.length
    && !i.examples.some((e) => example?.href && e.href === example.href));
  return { example, startWith: other?.id };
}
