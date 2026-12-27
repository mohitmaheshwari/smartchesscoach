import { act } from "react";
import { createRoot } from "react-dom/client";
import HeroBoard from "./HeroBoard";

jest.mock("framer-motion", () => {
  const React = require("react");
  const cache = {};
  const motion = new Proxy({}, {
    get: (_, tag) => {
      if (!cache[tag]) {
        cache[tag] = React.forwardRef(({
          children, initial, animate, exit, transition, whileInView,
          whileHover, whileTap, viewport, pathLength, ...props
        }, ref) => React.createElement(tag, { ...props, ref }, children));
      }
      return cache[tag];
    },
  });
  return { motion, AnimatePresence: ({ children }) => children, useReducedMotion: () => true };
});

describe("HeroBoard", () => {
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

  const render = async (props) => { await act(async () => root.render(<HeroBoard {...props} />)); };
  const litSquares = () =>
    [...container.querySelectorAll('[data-testid="hb-lit"]')].map((n) => n.getAttribute("data-square")).sort();

  // The hero board on /v2 must keep working exactly as it did. The landing
  // demo added two props to this component; if either default flips, the
  // product shot loses its arrow or its coach line and nobody would notice.
  it("still draws the arrow and the coach line with no new props", async () => {
    await render({ from: "h1", to: "f1", caption: "You played Rf1 here.", line: "A line." });
    expect(container.querySelector("svg line")).not.toBeNull();
    expect(container.querySelector("figcaption")).not.toBeNull();
    expect(container.textContent).toContain("You played Rf1 here.");
    expect(litSquares()).toEqual(["f1", "h1"]);
  });

  it("lights the named squares and draws nothing else when the demo asks", async () => {
    await render({
      fen: "r4rk1/pp3ppp/2pb1n2/8/7q/2N5/PPP1BPPP/R2Q1RK1 w - - 0 1",
      arrow: false,
      caption: null,
      highlight: ["h4", "d6"],
    });
    expect(container.querySelector("svg line")).toBeNull();
    expect(container.querySelector("figcaption")).toBeNull();
    expect(litSquares()).toEqual(["d6", "h4"]);
  });

  it("reads the FEN it is given", async () => {
    await render({ fen: "8/8/8/8/8/8/8/K6k w - - 0 1", caption: null, arrow: false });
    const pieces = [...container.querySelectorAll('img[src^="/pieces/"]')].map((i) => i.getAttribute("src"));
    expect(pieces).toEqual(["/pieces/white-king.svg", "/pieces/black-king.svg"]);
  });
});
