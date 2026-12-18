import React, { act } from "react";
import { createRoot } from "react-dom/client";

import ClockRunStep from "./ClockRunStep";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
jest.mock("@/components/ui/button", () => ({
  Button: ({ children, ...rest }) => <button {...rest}>{children}</button>,
}), { virtual: true });

const END = {
  most: "You kept it safe and fast in most of them. Next game: keep doing exactly that.",
  some: "Some were safe and fast. Next game: safe first, then fast.",
  none: "Not yet. Next game: first find a move that keeps you safe, then play it quickly.",
};
const run = [{}, {}, {}];

function mount(objective, onNext) {
  const host = document.createElement("div");
  const root = createRoot(host);
  act(() => root.render(<ClockRunStep objective={objective} onNext={onNext} />));
  return { host, root };
}

test("a run that is not over offers the next position", () => {
  const onNext = jest.fn();
  const { host } = mount({ run, index: 0, results: ["safe_fast"], endLines: END }, onNext);
  act(() => host.querySelector('[data-testid="clock-next"]').click());
  expect(onNext).toHaveBeenCalled();
  expect(host.querySelector('[data-testid="clock-end"]')).toBeNull();
});

test("the last position ends with one line about the run, never a number", () => {
  const cases = [
    [["safe_fast", "safe_fast", "safe_slow"], END.most],
    [["safe_slow", "safe_fast", "fast_unsafe"], END.some],
    [["safe_slow"], END.none],
  ];
  for (const [results, line] of cases) {
    const { host } = mount({ run, index: 2, results, endLines: END });
    const end = host.querySelector('[data-testid="clock-end"]');
    expect(end.textContent).toBe(line);
    expect(end.textContent).not.toMatch(/\d/);
    expect(host.querySelector('[data-testid="clock-next"]')).toBeNull();
  }
});
