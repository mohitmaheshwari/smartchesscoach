import { createRoot } from "react-dom/client";
import { act, StrictMode } from "react";
import ConfirmEmail from "@/components/ConfirmEmail";

jest.mock("@/App", () => ({ API: "http://test/api" }));

let container; let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.pushState({}, "", "/settings");
});
afterEach(() => { act(() => root.unmount()); container.remove(); delete global.fetch; });

const reply = (body, ok = true) => Promise.resolve({ ok, json: async () => body });
const show = (user) => act(async () => { root.render(<StrictMode><ConfirmEmail user={user} /></StrictMode>); });
const button = () => container.querySelector("[data-testid=send-confirm-email]");
const press = () => act(async () => { button().click(); });

test.each([[{ email_confirmed: true }], [{ email_confirmed: null }], [{}], [null]])(
  "nothing is shown when there is nothing to confirm: %p", async (user) => {
    await show(user);
    expect(container.textContent).toBe("");
  });

test("send the link, then send it again", async () => {
  global.fetch = jest.fn(() => reply({ confirmed: false, sent: true }));
  await show({ email_confirmed: false });
  expect(button().textContent).toBe("Send link");
  await press();
  expect(global.fetch.mock.calls[0][0]).toBe("http://test/api/auth/send-confirm-email");
  expect(container.textContent).toContain("spam folder");
  expect(button().textContent).toBe("Send again");
  await press();
  expect(global.fetch).toHaveBeenCalledTimes(2);
});

test("a failed send says why and can be tried again", async () => {
  global.fetch = jest.fn(() => reply({ detail: "We could not send the email. Please try again." }, false));
  await show({ email_confirmed: false });
  await press();
  expect(container.querySelector("[role=alert]").textContent).toContain("could not send");
  expect(button().disabled).toBe(false);
});

test("the link confirms once and leaves the address bar clean", async () => {
  window.history.pushState({}, "", "/settings?confirm_email=abc");
  global.fetch = jest.fn(() => reply({ confirmed: true }));
  await show({ email_confirmed: false });
  expect(global.fetch).toHaveBeenCalledTimes(1);
  expect(JSON.parse(global.fetch.mock.calls[0][1].body)).toEqual({ code: "abc" });
  expect(container.textContent).toBe("Your email is confirmed.");
  expect(window.location.search).toBe("");
});

test("an old link says so and offers a new one", async () => {
  window.history.pushState({}, "", "/settings?confirm_email=old");
  global.fetch = jest.fn(() => reply({ detail: "This link is old." }, false));
  await show({ email_confirmed: false });
  expect(container.querySelector("[role=alert]").textContent).toBe("This link is old.");
  expect(button().textContent).toBe("Send link");
});
