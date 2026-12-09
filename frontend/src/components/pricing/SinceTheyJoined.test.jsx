/**
 * The "Since they joined" strip.
 *
 * Each test is a rule this panel ships under, not a styling check.
 */

import { act } from "react";
import { createRoot } from "react-dom/client";
import SinceTheyJoined from "./SinceTheyJoined";

let container;
let root;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = (data) => act(async () => { root.render(<SinceTheyJoined data={data} />); });

const curve = (from, to) =>
  Array.from({ length: 24 }, (_, i) => Math.round(from + ((to - from) * i) / 23));

const DATA = {
  schema_version: "rating_journeys.v2",
  counts: { measurable: 55, up: 32, flat: 2, down: 21, no_games_since_joining: 76, too_few_games: 7, placeholder_start: 4 },
  journeys: [
    { site: "chess.com", speed: "rapid", delta: 311, start: 1004, end: 1315, games: 718, curve: curve(1004, 1315) },
    { site: "lichess", speed: "blitz", delta: 199, start: 1579, end: 1778, games: 686, curve: curve(1579, 1778) },
  ],
};

test("shows the curves it was given", async () => {
  await render(DATA);

  expect(container.querySelectorAll('[data-testid="journey-card"]')).toHaveLength(2);
  expect(container.textContent).toContain("+311");
  expect(container.textContent).toContain("1004");
  expect(container.textContent).toContain("1315");
  expect(container.querySelectorAll("polyline")).toHaveLength(2);
});

test("says which rating each card is, so the pair is like for like", async () => {
  await render(DATA);

  const names = [...container.querySelectorAll('[data-testid="journey-rating-name"]')];
  expect(names.map((n) => n.textContent)).toEqual(["Chess.com rapid", "Lichess blitz"]);
});

test("one gain is not called gains", async () => {
  await render({ ...DATA, journeys: DATA.journeys.slice(0, 1) });
  expect(container.textContent).toContain("This is the biggest gain.");
});

test("prints its own denominator beside the winners", async () => {
  // A proof panel you cannot check against its base rate is an advert. Of
  // the 55 measurable players, 21 LOST rating over the same period, and
  // that number is on the page.
  await render(DATA);

  const denom = container.querySelector('[data-testid="journey-denominator"]');
  expect(denom).not.toBeNull();
  expect(denom.textContent).toContain("55");
  expect(denom.textContent).toContain("32 went up");
  expect(denom.textContent).toContain("21 went down");
});

test("never claims we caused it", async () => {
  // One player's rating rose 337 points while their mistake rates barely
  // moved, and most of these accounts predate the coaching features.
  await render(DATA);

  const text = container.textContent.toLowerCase();
  expect(text).toContain("not claiming we caused");
  for (const phrase of ["because of chessguru", "thanks to", "we improved", "our coaching made"]) {
    expect(text).not.toContain(phrase);
  }
});

test("shows no handle, no avatar and no user id", async () => {
  // A chess.com handle is public, but printing it beside our product name
  // asserts this person uses ChessGuru. Nobody consented to that.
  await render(DATA);

  expect(container.querySelectorAll("img")).toHaveLength(0);
  const json = JSON.stringify(DATA);
  expect(json).not.toMatch(/user_id|username|handle|avatar/i);
});

test("draws nothing at all rather than an empty frame while the cache warms", async () => {
  // The first request after the cache is empty returns no journeys instead
  // of holding a public page open for a 15-second computation.
  await render({ schema_version: "rating_journeys.v1", journeys: [], counts: null, warming: true });
  expect(container.textContent).toBe("");

  await render(null);
  expect(container.textContent).toBe("");
});

test("survives a journey with a flat curve", async () => {
  await render({
    ...DATA,
    journeys: [{ delta: 0, start: 1200, end: 1200, games: 40, curve: curve(1200, 1200) }],
  });
  expect(container.querySelector("polyline")).not.toBeNull();
  expect(container.textContent).toContain("1200");
});

/* ------------------------------------------------------------- carousel */

/**
 * Until 2026-11-30 the strip was a bare overflow-x-auto row with no
 * controls: 1,876px of cards in a 976px box, verified on the live page.
 * On a desktop with a mouse there is no gesture for that, so four of the
 * eight cards could not be reached at all. These tests are that fault.
 *
 * jsdom reports every box as 0x0, so the overflow has to be declared
 * before the component can be asked what it does about one.
 */
const EIGHT = {
  ...DATA,
  journeys: Array.from({ length: 8 }, (_, i) => ({
    delta: 900 - i * 50,
    start: 800,
    end: 1700 - i * 50,
    games: 400 + i,
    curve: curve(800, 1700 - i * 50),
  })),
};

/** Give the track a real geometry and a working scrollLeft. */
const makeOverflowing = async (clientWidth = 400, scrollWidth = 1876) => {
  const strip = container.querySelector('[data-testid="journey-strip"]');
  let left = 0;
  Object.defineProperty(strip, "clientWidth", { value: clientWidth, configurable: true });
  Object.defineProperty(strip, "scrollWidth", { value: scrollWidth, configurable: true });
  Object.defineProperty(strip, "scrollLeft", {
    get: () => left,
    set: (v) => {
      left = Math.max(0, Math.min(v, scrollWidth - clientWidth));
    },
    configurable: true,
  });
  strip.scrollTo = (o) => {
    strip.scrollLeft = o.left;
    strip.dispatchEvent(new Event("scroll"));
  };
  await act(async () => {
    window.dispatchEvent(new Event("resize"));
  });
  return strip;
};

const click = async (el) =>
  act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });

test("cards that do not fit get arrows and dots", async () => {
  await render(EIGHT);
  // Nothing overflows yet, so no controls: a carousel with one page of
  // cards and a pair of dead arrows is worse than no carousel.
  expect(container.querySelector('[data-testid="journey-next"]')).toBeNull();

  await makeOverflowing();

  expect(container.querySelector('[data-testid="journey-next"]')).not.toBeNull();
  expect(container.querySelector('[data-testid="journey-prev"]')).not.toBeNull();
  expect(container.querySelectorAll('[data-testid="journey-dots"] button').length).toBeGreaterThan(1);
});

test("the next arrow actually moves the track, and then the previous one works", async () => {
  await render(EIGHT);
  const strip = await makeOverflowing();

  const next = container.querySelector('[data-testid="journey-next"]');
  const prev = container.querySelector('[data-testid="journey-prev"]');
  // At the left edge there is nowhere to go back to.
  expect(prev.disabled).toBe(true);
  expect(next.disabled).toBe(false);

  await click(next);
  expect(strip.scrollLeft).toBeGreaterThan(0);
  expect(container.querySelector('[data-testid="journey-prev"]').disabled).toBe(false);

  await click(container.querySelector('[data-testid="journey-prev"]'));
  expect(strip.scrollLeft).toBe(0);
});

test("the last card can be reached, and the next arrow then stops offering", async () => {
  await render(EIGHT);
  const strip = await makeOverflowing();

  for (let i = 0; i < 12; i++) {
    const next = container.querySelector('[data-testid="journey-next"]');
    if (next.disabled) break;
    await click(next);
  }

  expect(strip.scrollLeft).toBe(1876 - 400);
  expect(container.querySelector('[data-testid="journey-next"]').disabled).toBe(true);
});

test("a dot jumps to its page", async () => {
  await render(EIGHT);
  const strip = await makeOverflowing();

  const dots = container.querySelectorAll('[data-testid="journey-dots"] button');
  await click(dots[dots.length - 1]);
  expect(strip.scrollLeft).toBe(1876 - 400);
});

test("dragging with a mouse scrolls the track", async () => {
  // The desktop gesture people actually try first.
  await render(EIGHT);
  const strip = await makeOverflowing();

  await act(async () => {
    strip.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, clientX: 500 }));
    strip.dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientX: 300 }));
  });
  expect(strip.scrollLeft).toBe(200);

  await act(async () => {
    strip.dispatchEvent(new MouseEvent("pointerup", { bubbles: true, clientX: 300 }));
  });
  expect(strip.classList.contains("is-dragging")).toBe(false);
});

test("arrow keys drive the track once it has focus", async () => {
  await render(EIGHT);
  const strip = await makeOverflowing();

  await act(async () => {
    strip.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
  });
  expect(strip.scrollLeft).toBeGreaterThan(0);
});

/* -------------------------------------------------------------- autoplay */

/**
 * Mohit, 2026-11-30: the strip should move on its own.
 *
 * It arms only off a live IntersectionObserver reading, which is also why
 * the six tests above still describe a still carousel: without one, nothing
 * moves by itself. That is load-bearing, so it is the first test here.
 */
const withObserver = () => {
  const instances = [];
  global.IntersectionObserver = class {
    constructor(cb) {
      this.cb = cb;
      instances.push(this);
    }
    observe(el) {
      this.cb([{ isIntersecting: true, target: el }]);
    }
    disconnect() {}
  };
  return () => {
    delete global.IntersectionObserver;
    instances.length = 0;
  };
};

test("nothing moves on its own when there is no IntersectionObserver", async () => {
  // jsdom, a crawler, a browser with the API missing: the strip holds still
  // rather than scrolling a reader's card away under an API we cannot see.
  jest.useFakeTimers();
  try {
    await render(EIGHT);
    const strip = await makeOverflowing();
    await act(async () => {
      jest.advanceTimersByTime(30000);
    });
    expect(strip.scrollLeft).toBe(0);
  } finally {
    jest.useRealTimers();
  }
});

test("on screen, the strip advances by itself and rewinds at the end", async () => {
  const restore = withObserver();
  jest.useFakeTimers();
  try {
    await render(EIGHT);
    const strip = await makeOverflowing();
    expect(strip.scrollLeft).toBe(0);

    await act(async () => {
      jest.advanceTimersByTime(4600);
    });
    const first = strip.scrollLeft;
    expect(first).toBeGreaterThan(0);

    // Keep going and it must come back to the start rather than stalling on
    // the last card: a reader who never touches it still sees all eight.
    let rewound = false;
    for (let i = 0; i < 12; i++) {
      await act(async () => {
        jest.advanceTimersByTime(4600);
      });
      if (strip.scrollLeft === 0) {
        rewound = true;
        break;
      }
    }
    expect(rewound).toBe(true);
  } finally {
    jest.useRealTimers();
    restore();
  }
});

test("taking over stops it for good, so it never yanks the card away", async () => {
  const restore = withObserver();
  jest.useFakeTimers();
  try {
    await render(EIGHT);
    const strip = await makeOverflowing();

    await click(container.querySelector('[data-testid="journey-next"]'));
    const mine = strip.scrollLeft;
    expect(mine).toBeGreaterThan(0);

    // Thirty seconds of nothing. A carousel that resumes after an idle
    // moment is how the hated version of this pattern behaves.
    await act(async () => {
      jest.advanceTimersByTime(30000);
    });
    expect(strip.scrollLeft).toBe(mine);
  } finally {
    jest.useRealTimers();
    restore();
  }
});

test("a pointer resting on the strip holds it still", async () => {
  const restore = withObserver();
  jest.useFakeTimers();
  try {
    await render(EIGHT);
    const strip = await makeOverflowing();
    const frame = container.querySelector('[data-testid="journey-strip"]').parentElement;

    await act(async () => {
      frame.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
  });
    await act(async () => {
      jest.advanceTimersByTime(14000);
    });
    expect(strip.scrollLeft).toBe(0);
  } finally {
    jest.useRealTimers();
    restore();
  }
});
