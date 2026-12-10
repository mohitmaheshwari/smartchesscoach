/**
 * Everything on Home that is not the teaching moment: what we are working
 * on, what the coach noticed, what happened since last time, and the quiet
 * links out.
 *
 * All of it is optional. A section with nothing in it is left out -- no
 * empty cards, no filler (contract rule 2).
 */
import { motion, useReducedMotion } from "framer-motion";
import { Link } from "react-router-dom";
import { ArrowRight, Sparkles } from "lucide-react";

const EASE = [0.22, 1, 0.36, 1];

function Block({ children, delay = 0 }) {
  const reduce = useReducedMotion();
  return (
    <motion.section
      initial={reduce ? false : { opacity: 0, y: 14 }}
      whileInView={{ opacity: 1, y: 0 }}
      /* Any part on screen is enough. A section taller than the window can
         never reach a percentage threshold, and a reveal that leaves content
         invisible is a bug, not an effect. */
      viewport={{ once: true, margin: "0px 0px -8% 0px" }}
      transition={{ duration: 0.45, delay: reduce ? 0 : delay, ease: EASE }}
      className="mt-8 sm:mt-10"
    >
      {children}
    </motion.section>
  );
}

export function Focus({ focus }) {
  if (!focus) return null;
  return (
    <Block>
      <div data-testid="home-focus" className="rounded-card border border-border bg-card/60 p-5 sm:p-6">
        <p className="cg-eyebrow">What we are working on</p>
        <h2 className="mt-2 font-heading text-xl font-semibold tracking-tight text-foreground">
          {focus.title}
        </h2>
        <p className="mt-3 max-w-[54ch] text-body leading-relaxed text-foreground/90">
          {focus.what_to_do}
        </p>
        {focus.why && (
          <p className="mt-2 max-w-[54ch] text-note leading-relaxed text-muted-foreground">
            {focus.why}
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
          {focus.since && (
            <p className="text-meta uppercase text-muted-foreground">Since {focus.since}</p>
          )}
          {focus.href && (
            <Link
              to={focus.href}
              className="inline-flex items-center gap-1.5 text-note font-semibold text-foreground transition-colors hover:text-primary"
            >
              Practise this
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          )}
        </div>
      </div>
    </Block>
  );
}

export function Noticed({ items }) {
  if (!items?.length) return null;
  /* Something good comes first: the coach notices what went right before it
     notices a habit. */
  const ordered = [...items].sort((a, b) => (a.kind === "good" ? -1 : b.kind === "good" ? 1 : 0));
  return (
    <Block delay={0.05}>
      <p className="cg-eyebrow">What I noticed</p>
      <ul data-testid="home-noticed" className="mt-3 space-y-3">
        {ordered.map((item) => (
          <li key={item.text} className="flex items-start gap-3">
            {item.kind === "good" && (
              <Sparkles className="mt-1 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden />
            )}
            <p className="max-w-[56ch] text-body leading-relaxed text-foreground">
              {item.href ? (
                <Link to={item.href} className="underline-offset-4 hover:underline">
                  {item.text}
                </Link>
              ) : (
                item.text
              )}
            </p>
          </li>
        ))}
      </ul>
    </Block>
  );
}

export function News({ items }) {
  if (!items?.length) return null;
  return (
    <Block delay={0.08}>
      <p className="cg-eyebrow">Since we last met</p>
      <ul data-testid="home-news" className="mt-3 space-y-2">
        {items.map((item) => (
          <li key={item.text}>
            {item.href ? (
              <Link
                to={item.href}
                className="inline-flex items-center gap-1.5 text-body text-foreground underline-offset-4 hover:underline"
              >
                {item.text}
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />
              </Link>
            ) : (
              <span className="text-body text-foreground">{item.text}</span>
            )}
          </li>
        ))}
      </ul>
    </Block>
  );
}

export function More({ items, onTalk, compact = false }) {
  if (!items?.length) return null;
  /* On a page with no board these are the only things on it, so they must
     not read as the main event. */
  const row = compact
    ? "flex flex-wrap gap-2"
    : "grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-1";
  const cell = compact
    ? "inline-flex items-center gap-2 rounded-control border border-border px-3 py-2 text-note text-muted-foreground transition-colors hover:bg-card hover:text-foreground"
    : "group flex w-full items-center justify-between gap-3 rounded-card border border-border px-4 py-3 text-note font-medium text-muted-foreground transition-colors hover:bg-card hover:text-foreground";
  return (
    <Block delay={0.1}>
      <nav data-testid="home-more" aria-label="Elsewhere in the academy">
        <ul className={row}>
          {items.map((item) =>
            item.key === "talk" || !item.href ? (
              <li key={item.key}>
                <button
                  type="button"
                  onClick={onTalk}
                  data-testid="home-more-talk"
                  className={`${cell} text-left`}
                >
                  {item.label}
                  {!compact && (
                    <ArrowRight className="h-4 w-4 shrink-0 transition-transform group-hover:translate-x-0.5" aria-hidden />
                  )}
                </button>
              </li>
            ) : (
              <li key={item.key}>
                <Link
                  to={item.href}
                  className={cell}
                >
                  {item.label}
                  {!compact && (
                    <ArrowRight className="h-4 w-4 shrink-0 transition-transform group-hover:translate-x-0.5" aria-hidden />
                  )}
                </Link>
              </li>
            )
          )}
        </ul>
      </nav>
    </Block>
  );
}
