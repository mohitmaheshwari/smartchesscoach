/**
 * The player file is read once per page, not once per card.
 *
 * Home mounts three readers of the same file (CoachPlanCard,
 * BetweenGamesPanel and the day card). Each used to send its own GET, and
 * the server BUILDS that document, so three cards meant three builds of the
 * same thing on every page load.
 */
import React, { act } from "react";
import { createRoot } from "react-dom/client";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("@/App", () => ({ API: "https://api.test" }), { virtual: true });

const { useCoachFile } = require("./coachFile");

function Reader({ path }) {
  const file = useCoachFile(path);
  return <span>{file ? file.state : "none"}</span>;
}

const ready = () => ({ ok: true, json: () => Promise.resolve({ enabled: true, state: "ready" }) });

async function mount(ui) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(ui);
  });
  return { host, root, text: () => host.textContent };
}

describe("useCoachFile shares one request per path", () => {
  afterEach(() => {
    delete global.fetch;
    document.body.innerHTML = "";
    jest.useRealTimers();
  });

  test("three cards on one page send one GET, and all three get the file", async () => {
    global.fetch = jest.fn(() => Promise.resolve(ready()));

    const page = await mount(
      <>
        <Reader path="/one-get" />
        <Reader path="/one-get" />
        <Reader path="/one-get" />
      </>,
    );

    expect(page.text()).toBe("readyreadyready");
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  test("two different paths are two different files, so two GETs", async () => {
    global.fetch = jest.fn(() => Promise.resolve(ready()));

    const page = await mount(
      <>
        <Reader path="/mine" />
        <Reader path="/academy/student/s1/coach-file" />
      </>,
    );

    expect(page.text()).toBe("readyready");
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  test("a later read is a fresh request, not the answer already given", async () => {
    global.fetch = jest.fn(() => Promise.resolve(ready()));

    const first = await mount(<Reader path="/later" />);
    expect(global.fetch).toHaveBeenCalledTimes(1);
    await act(async () => {
      first.root.unmount();
    });

    const second = await mount(<Reader path="/later" />);
    expect(second.text()).toBe("ready");
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  test("a read that fails leaves the page standing, and is not kept as the answer", async () => {
    global.fetch = jest.fn(() => Promise.reject(new Error("offline")));

    const page = await mount(<Reader path="/fails" />);
    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(page.text()).toBe("none");

    global.fetch = jest.fn(() => Promise.resolve(ready()));
    const again = await mount(<Reader path="/fails" />);
    expect(again.text()).toBe("ready");
  });

  test("a file still being built is asked for again once, not once per card", async () => {
    jest.useFakeTimers();
    let calls = 0;
    global.fetch = jest.fn(() => {
      calls += 1;
      const state = calls <= 1 ? "building" : "ready";
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true, state }) });
    });

    const page = await mount(
      <>
        <Reader path="/building" />
        <Reader path="/building" />
      </>,
    );

    expect(page.text()).toBe("buildingbuilding");
    expect(global.fetch).toHaveBeenCalledTimes(1);

    await act(async () => {
      jest.advanceTimersByTime(6000);
    });

    // Both cards waited on the same build, so the retry is one request too.
    expect(global.fetch).toHaveBeenCalledTimes(2);
    expect(page.text()).toBe("readyready");
  });
});
