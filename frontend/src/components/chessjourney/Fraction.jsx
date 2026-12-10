/**
 * "9 of 12 times", drawn. Up to thirty chances get one mark each, so the size
 * of the evidence is visible before a word is read; more than that is a bar.
 * The words always carry both numbers. There is no percentage anywhere.
 */
const MARKS = 30;

export const sayFraction = (n, of) => `${n} of ${of}`;

export default function Fraction({ n, of, label, unit, tone, testId }) {
  if (!Number.isFinite(n) || !Number.isFinite(of) || of < 1) return null;
  const took = Math.max(0, Math.min(n, of));
  const fill = tone === "good" ? "var(--jy-jade)"
    : tone === "care" ? "var(--jy-copper)"
      : tone === "earlier" ? "var(--jy-earlier)" : undefined;
  return (
    <div className="jy-frac" style={fill ? { "--jy-fill": fill } : undefined} data-testid={testId}>
      <div className="jy-frac-top">
        {label && <span className="jy-frac-label">{label}</span>}
        <span className="jy-frac-value">{sayFraction(took, of)}{unit ? ` ${unit}` : ""}</span>
      </div>
      {of <= MARKS ? (
        <div className="jy-ticks" aria-hidden="true">
          {Array.from({ length: of }, (_, i) => (
            <i key={i} className={i < took ? "on" : undefined} style={{ "--i": i }} />
          ))}
        </div>
      ) : (
        <div className="jy-bar" aria-hidden="true"><i style={{ width: `${(took / of) * 100}%` }} /></div>
      )}
    </div>
  );
}
