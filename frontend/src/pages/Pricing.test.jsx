/**
 * The pricing page.
 *
 * Every test here is a fault the page actually shipped with until
 * 2026-11-28, not a hypothetical.
 */

import { act } from "react";
import { createRoot } from "react-dom/client";
import Pricing from "./Pricing";

const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({ useNavigate: () => mockNavigate }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({
  ANALYTICS_EVENTS: { PRICING_VIEWED: "pricing_viewed" },
  track: jest.fn(),
}), { virtual: true });
jest.mock("@/components/pricing/SinceTheyJoined", () => () => null, { virtual: true });

const CONFIG_OFF = {
  enabled: false,
  currency: "INR",
  amount: 14900,
  plan_name: "ChessGuru Pro — Monthly",
  test_mode: false,
};

let container;
let root;
let posted;

const mount = async (config) => {
  posted = [];
  global.fetch = jest.fn((url, options) => {
    const path = String(url);
    if (options && options.method === "POST") {
      posted.push({ path, body: JSON.parse(options.body) });
    }
    const json = (d) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(d) });
    if (path.includes("/billing/config")) return json(config);
    if (path.includes("/auth/me")) return Promise.resolve({ ok: false, status: 401, json: async () => ({}) });
    if (path.includes("/waitlist")) return json({ ok: true });
    return json({});
  });
  await act(async () => { root.render(<Pricing />); });
  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
};

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  mockNavigate.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete global.fetch;
});

const el = (id) => container.querySelector(`[data-testid="${id}"]`);

test("the price slot holds a price, even before checkout opens", async () => {
  // It used to render the string "Subscriptions temporarily unavailable"
  // at 4xl bold, where the number belongs — making an error message the
  // most prominent thing on a pricing page.
  await mount(CONFIG_OFF);

  expect(el("pro-price").textContent).toBe("₹149");
  expect(container.textContent).not.toMatch(/temporarily unavailable/i);
});

test("the price comes from the server, never a hardcoded number", async () => {
  await mount({ ...CONFIG_OFF, amount: 49900 });
  expect(el("pro-price").textContent).toBe("₹499");
});

test("nothing unbuyable is labelled Recommended", async () => {
  await mount(CONFIG_OFF);
  expect(el("pro-badge").textContent).toBe("Opens soon");

  await act(async () => root.unmount());
  container.remove();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await mount({ ...CONFIG_OFF, enabled: true });
  expect(el("pro-badge").textContent).toBe("Recommended");
});

test("the Pro action is a real action, not a disabled dead end", async () => {
  // The most-wanted button on the page used to be disabled and to repeat
  // the card's own headline.
  await mount(CONFIG_OFF);

  expect(el("notify-form")).not.toBeNull();
  expect(el("subscribe-button")).toBeNull();
  const submit = el("notify-submit");
  expect(submit.disabled).toBe(false);
  expect(submit.textContent).toMatch(/tell me when/i);
});

test("the waitlist actually records where the person came from", async () => {
  await mount(CONFIG_OFF);

  const input = container.querySelector("#notify-email");
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype, "value"
    ).set;
    setter.call(input, "player@example.com");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => {
    el("notify-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });

  const call = posted.find((p) => p.path.includes("/waitlist"));
  expect(call).toBeDefined();
  expect(call.body).toEqual({ email: "player@example.com", source: "pricing_pro" });
  expect(el("notify-done")).not.toBeNull();
});

test("someone told to wait is told that, not that their address is wrong", async () => {
  await mount(CONFIG_OFF);
  const wait = "Too many requests from here just now. Please wait ten minutes and try again.";
  global.fetch = jest.fn(() =>
    Promise.resolve({ ok: false, status: 429, json: () => Promise.resolve({ detail: wait }) })
  );

  const input = container.querySelector("#notify-email");
  const type = (value) => act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype, "value"
    ).set;
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await type("player@example.com");
  await act(async () => {
    el("notify-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });

  expect(el("notify-busy").textContent).toBe(wait);
  expect(container.textContent).not.toMatch(/check the address/i);
  expect(el("notify-submit").disabled).toBe(false);

  await type("player2@example.com");
  expect(el("notify-busy")).toBeNull();
});

test("a bad address is refused here rather than at the server", async () => {
  await mount(CONFIG_OFF);
  await act(async () => {
    el("notify-form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  expect(posted.find((p) => p.path.includes("/waitlist"))).toBeUndefined();
});

test("the reason Pro is not on sale is said once, quietly, not as a headline", async () => {
  await mount(CONFIG_OFF);

  const why = el("why-not-on-sale");
  expect(why).not.toBeNull();
  expect(why.textContent).toMatch(/not taking money until/i);
  // and it is not in a heading
  for (const h of container.querySelectorAll("h1,h2,h3")) {
    expect(h.textContent).not.toMatch(/not on sale|unavailable|why not/i);
  }
});

test("it answers the questions people actually hesitate on, and promises no rating", async () => {
  await mount(CONFIG_OFF);

  const faq = el("pricing-faq");
  expect(faq).not.toBeNull();
  expect(faq.textContent).toMatch(/password/i);
  expect(faq.textContent).toMatch(/stop whenever/i);
  // The one answer that must never become a promise.
  expect(faq.textContent).toMatch(/cannot promise/i);
});

test("the features are in plain English, not ours", async () => {
  // "LLM commentary & deep narratives" and "Priority Stockfish analysis
  // queue" were engineering vocabulary on a page that sells to a parent.
  await mount(CONFIG_OFF);

  const text = container.textContent;
  for (const jargon of ["LLM", "Stockfish", "Auto-sync", "analyses"]) {
    expect(text).not.toContain(jargon);
  }
  expect(text).toContain("A coach beside you while you play");
});
