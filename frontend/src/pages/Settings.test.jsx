import { act } from "react";
import { createRoot } from "react-dom/client";
import Settings from "./Settings";

const mockReset = jest.fn();
jest.mock("react-router-dom", () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock("@/App", () => ({ API: "https://api.test/api" }), { virtual: true });
jest.mock("@/lib/analytics", () => ({ resetAnalyticsContext: () => mockReset() }), { virtual: true });
jest.mock("@/components/Layout", () => ({ children }) => <div>{children}</div>, { virtual: true });
jest.mock("@/components/ui/switch", () => ({ Switch: () => null }), { virtual: true });
jest.mock("@/context/ThemeContext", () => ({ useTheme: () => ({ theme: "dark", toggleTheme: () => {} }) }), { virtual: true });
jest.mock("sonner", () => ({ toast: { success: () => {}, error: () => {} } }), { virtual: true });
jest.mock("@capacitor/core", () => ({ Capacitor: { isNativePlatform: () => false } }), { virtual: true });

describe("sign out of all devices", () => {
  let container; let root; let reply;
  beforeEach(async () => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    mockReset.mockReset();
    window.localStorage.setItem("session_token", "kept");
    reply = { ok: true, status: 200 };
    global.fetch = jest.fn((url) => {
      if (!String(url).includes("/auth/")) return Promise.resolve({ ok: true, json: async () => ({ notifications: {} }) });
      return reply instanceof Error ? Promise.reject(reply) : Promise.resolve({ json: async () => ({}), ...reply });
    });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => { root.render(<Settings user={{ email: "g@example.com", has_password: false }} />); });
  });
  afterEach(() => { act(() => root.unmount()); container.remove(); });

  const el = (id) => container.querySelector(`[data-testid="${id}"]`);
  const press = (node) => act(async () => { node.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
  const sent = () => global.fetch.mock.calls.filter(([u]) => String(u).endsWith("/auth/logout-all"));

  test("is offered to a Google student, who has no password to change", () => {
    expect(el("change-password-btn")).toBeNull();
    expect(el("logout-all-btn")).not.toBeNull();
  });

  test("says it includes this device, and waits to be sure", async () => {
    await press(el("logout-all-btn"));
    expect(container.textContent).toContain("including here");
    expect(sent()).toHaveLength(0);
    await press([...container.querySelectorAll("button")].find((b) => b.textContent === "Stay signed in"));
    expect(el("logout-all-form")).toBeNull();
    expect(sent()).toHaveLength(0);
  });

  test("signs this device out too", async () => {
    await press(el("logout-all-btn"));
    await press(el("logout-all-confirm"));
    expect(sent()).toHaveLength(1);
    expect(sent()[0][1]).toMatchObject({ method: "POST", credentials: "include" });
    expect(window.localStorage.getItem("session_token")).toBeNull();
    expect(mockReset).toHaveBeenCalled();
  });

  test.each([
    ["the server failed", { ok: false, status: 500 }, "still signed in"],
    ["no connection", new Error("offline"), "may still be signed in"],
    ["already signed out here", { ok: false, status: 401 }, "Sign in again"],
  ])("never claims it worked when %s", async (_, answer, says) => {
    reply = answer;
    await press(el("logout-all-btn"));
    await press(el("logout-all-confirm"));
    expect(container.textContent).toContain(says);
    expect(el("logout-all-confirm").disabled).toBe(false);
    expect(window.localStorage.getItem("session_token")).toBe("kept");
  });
});
