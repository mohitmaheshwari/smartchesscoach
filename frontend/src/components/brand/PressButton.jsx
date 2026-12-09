import React from "react";

/**
 * The pressable button.
 *
 * Every button in the app was a flat pill, which is why the product read as a
 * document rather than something you operate. A physical control has a lit top
 * face and a darker edge underneath it; pressing it removes the edge and drops
 * the face onto the page. That is the whole trick, and it is the single
 * cheapest way to stop a page looking generated.
 *
 * Colour comes from --cg-accent (the token the boards already use), so this
 * adds no hex and inherits any future palette change for free.
 */
export default function PressButton({
  children,
  onClick,
  type = "button",
  tone = "accent", // accent | quiet
  size = "lg", // lg | md
  className = "",
  testId,
  ...rest
}) {
  const accent = tone === "accent";

  const pad =
    size === "lg"
      ? "min-h-[56px] px-8 text-body"
      : "min-h-[48px] px-6 text-note";

  // The edge under the face. rgb()/alpha, never a new hex.
  const face = accent
    ? "rgb(var(--cg-accent-rgb))"
    : "rgb(255 255 255 / 0.07)";
  const edge = accent
    ? "rgb(var(--cg-accent-rgb) / 0.55)"
    : "rgb(255 255 255 / 0.14)";
  const ink = accent ? "rgb(12 20 10)" : "rgb(255 255 255 / 0.92)";

  return (
    <button
      type={type}
      onClick={onClick}
      data-testid={testId}
      className={`group relative inline-flex select-none items-center justify-center gap-2 rounded-[14px] font-bold tracking-[-0.01em] outline-none transition-[transform,box-shadow] duration-100 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-transparent active:translate-y-[3px] ${pad} ${className}`}
      style={{
        background: face,
        color: ink,
        boxShadow: `0 4px 0 0 ${edge}, 0 10px 24px -8px rgb(0 0 0 / 0.55)`,
        // the active state kills the edge so the face lands on the page
        ["--tw-ring-color"]: "rgb(var(--cg-accent-rgb))",
      }}
      onMouseDown={(e) => {
        e.currentTarget.style.boxShadow = `0 1px 0 0 ${edge}, 0 4px 12px -6px rgb(0 0 0 / 0.5)`;
      }}
      onMouseUp={(e) => {
        e.currentTarget.style.boxShadow = `0 4px 0 0 ${edge}, 0 10px 24px -8px rgb(0 0 0 / 0.55)`;
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.boxShadow = `0 4px 0 0 ${edge}, 0 10px 24px -8px rgb(0 0 0 / 0.55)`;
      }}
      {...rest}
    >
      {children}
    </button>
  );
}
