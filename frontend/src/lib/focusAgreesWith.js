/**
 * One piece of advice on a screen. The new review has the game's own lesson
 * (useGameOpening), and that is the one that stays: the focus box is there only
 * when both say the same thing, or the game has no lesson. A focus told in the
 * words of a habit read from his games may be about something else entirely.
 */
export default function focusAgreesWith(opening, context) {
  if (!opening) return false;               // not known yet: no box that then goes
  if (!opening.closing) return true;
  const focus = context?.primary_focus;
  return Boolean(opening.about) && opening.about === focus?.topic_key
    && !String(focus?.instruction_source || "").startsWith("game_read");
}
