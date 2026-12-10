/**
 * The gold "Play with Coach" is a call to action, so it wears the accent
 * everywhere -- except on a second page, where the page you are on wears a
 * much fainter tint and the gold would read as the chosen item instead.
 *
 * Fixed for /play-with-coach-2 on 10 Dec; the pictures of the three second
 * pages side by side showed Home 2 and Progress 2 still getting it wrong.
 * These tests hold all three, and hold today's pages unchanged.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

import Layout from "./Layout";

let mockPath = "/home";
jest.mock("react-router-dom", () => ({
  /* A real anchor, because the phone bar's accent is a class on the link
     itself: a Link that drops its props would hide the thing under test. */
  Link: ({ children, to, ...rest }) => <a href={to} {...rest}>{children}</a>,
  useLocation: () => ({ pathname: mockPath }),
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock("@/components/ui/dropdown-menu", () => ({
  DropdownMenu: ({ children }) => <div>{children}</div>,
  DropdownMenuContent: ({ children }) => <div>{children}</div>,
  DropdownMenuItem: ({ children }) => <div>{children}</div>,
  DropdownMenuSeparator: () => <hr />,
  DropdownMenuTrigger: ({ children }) => <div>{children}</div>,
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/context/ThemeContext", () => ({
  useTheme: () => ({ theme: "dark", toggleTheme: jest.fn() }),
}), { virtual: true });
jest.mock("@/lib/personalCurriculum", () => ({
  CURRICULUM_ROUTES: { gameReview: "/game-review" },
  loadPersonalCurriculum: () => Promise.resolve({ enabled: false }),
}), { virtual: true });
jest.mock("@/lib/experience", () => ({ EXPERIENCE_V1_ENABLED: true }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ resetAnalyticsContext: jest.fn() }), { virtual: true });
jest.mock("@capacitor/core", () => ({ Capacitor: { isNativePlatform: () => false } }), { virtual: true });
jest.mock("framer-motion", () => ({
  motion: { div: ({ children, ...props }) => <div {...props}>{children}</div> },
  AnimatePresence: ({ children }) => <>{children}</>,
}));

const GOLD = "experience-coach-cta";          // the sidebar's pill
const GOLD_TILE = "experience-mobile-coach";  // the phone bar's tile

describe("the gold call to action on a second page", () => {
  let container;
  let root;

  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    global.fetch = jest.fn(() => Promise.resolve({
      ok: true, json: () => Promise.resolve({ on: true, pages: ["home_2", "play_2", "progress_2"] }),
    }));
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.restoreAllMocks();
  });

  const accentAt = async (pathname) => {
    mockPath = pathname;
    await act(async () => {
      root.render(<Layout user={{ user_id: "u1", name: "A student", email: "a@b.c" }} />);
    });
    const cta = container.querySelector('[data-testid="nav-play-coach"]');
    expect(cta).not.toBeNull();
    /* The sidebar's gold pill and the phone bar's gold tile are the same
       claim -- "this is where you are" -- so both are checked. */
    const tile = container.querySelector(`.${GOLD_TILE}`);
    return { side: cta.className.includes(GOLD), phone: !!tile };
  };

  it.each(["/home-2", "/play-with-coach-2", "/progress-2"])(
    "is an ordinary link on %s, so only that page looks chosen",
    async (pathname) => {
      expect(await accentAt(pathname)).toEqual({ side: false, phone: false });
    },
  );

  it.each(["/home", "/progress", "/learn", "/play-with-coach"])(
    "is untouched on %s, which is how today's pages already read",
    async (pathname) => {
      expect(await accentAt(pathname)).toEqual({ side: true, phone: true });
    },
  );
});
