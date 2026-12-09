/**
 * Two public pages that used to leave a visitor stuck: an unknown address
 * drew nothing at all, and /invite said "invite-only" and "open now" at once.
 */

import { act } from "react";
import { createRoot } from "react-dom/client";
import fs from "fs";
import path from "path";
import NotFound from "./NotFound";
import RequestInvite from "./RequestInvite";

const mockNavigate = jest.fn();
jest.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
  useSearchParams: () => [new URLSearchParams("")],
}), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

let container;
let root;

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
const click = (node) => act(async () => {
  node.dispatchEvent(new MouseEvent("click", { bubbles: true }));
});
const mount = async (Page, fetchImpl) => {
  global.fetch = jest.fn(fetchImpl);
  await act(async () => { root.render(<Page />); });
  await act(async () => { await Promise.resolve(); await Promise.resolve(); });
};
const signups = (open) => () =>
  Promise.resolve({ ok: true, json: () => Promise.resolve({ signups_open: open }) });

describe("an unknown address", () => {
  test("is caught by the router", () => {
    const app = fs.readFileSync(path.join(__dirname, "..", "App.js"), "utf8");
    expect(app).toContain('<Route path="*" element={<NotFound />} />');
  });

  test("sends a visitor to the front page", async () => {
    await mount(NotFound, () => Promise.resolve({ ok: false, status: 401 }));
    expect(container.textContent).toContain("This page isn");
    await click(el("not-found-home"));
    expect(mockNavigate).toHaveBeenCalledWith("/");
  });

  test("sends a student to their own home", async () => {
    await mount(NotFound, () => Promise.resolve({ ok: true, status: 200 }));
    await click(el("not-found-home"));
    expect(mockNavigate).toHaveBeenCalledWith("/home");
  });

  test("still has a way out when the server cannot be reached", async () => {
    await mount(NotFound, () => Promise.reject(new Error("offline")));
    await click(el("not-found-home"));
    expect(mockNavigate).toHaveBeenCalledWith("/");
  });
});

describe("/invite says one thing", () => {
  test("when signups are open it never mentions an invite-only product", async () => {
    await mount(RequestInvite, signups(true));
    expect(container.textContent).not.toMatch(/invite-only|opening soon/i);
    expect(el("invite-form")).toBeNull();
    await click(el("invite-create-account"));
    expect(mockNavigate).toHaveBeenCalledWith("/login?signup=1");
  });

  test("when signups are closed it never says open", async () => {
    await mount(RequestInvite, signups(false));
    expect(el("invite-form")).not.toBeNull();
    expect(container.textContent).not.toMatch(/open now|open to everyone/i);
  });

  test("says neither until it knows", async () => {
    await mount(RequestInvite, () => new Promise(() => {}));
    expect(el("invite-loading")).not.toBeNull();
    expect(container.textContent).not.toMatch(/invite-only|open now/i);
  });

  test("a status that cannot be read counts as closed", async () => {
    await mount(RequestInvite, () => Promise.reject(new Error("offline")));
    expect(el("invite-form")).not.toBeNull();
  });
});
