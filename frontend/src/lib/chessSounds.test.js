import {
  SOUND_KINDS, drawSound, isMuted, onMuteChange, playCapture, playCheck, playForSan, playMove, playSound,
  setMuted, soundKindForSan,
} from "./chessSounds";

// jsdom has no Web Audio. That is the point: these assert the module never
// throws when audio is unavailable, because a move must land even if sound
// cannot play.
describe("audio is never load-bearing", () => {
  test("every entry point is safe with no AudioContext", () => {
    expect(() => playMove()).not.toThrow();
    expect(() => playCapture()).not.toThrow();
    expect(() => playCheck()).not.toThrow();
    expect(() => playForSan("e4")).not.toThrow();
    expect(() => playForSan(undefined)).not.toThrow();
    expect(() => playForSan("")).not.toThrow();
    [...SOUND_KINDS, "nonsense", undefined].forEach((k) => expect(() => playSound(k)).not.toThrow());
  });
});

describe("the move decides the sound", () => {
  test.each([
    ["e4", "move"], ["Nf3", "move"], ["exd5", "capture"], ["Rxa8", "capture"],
    ["O-O", "castle"], ["O-O-O", "castle"], ["d8=Q", "promotion"], ["Qh5+", "check"],
    ["Rd8#", "gameEnd"],
    // The bigger event wins.
    ["Nxf7+", "check"], ["exd8=Q", "promotion"], ["exd8=Q+", "check"], ["O-O-O#", "gameEnd"],
  ])("%s is heard as %s", (san, kind) => expect(soundKindForSan(san)).toBe(kind));
});

describe("mute preference", () => {
  afterEach(() => { try { window.localStorage.clear(); } catch {} });

  test("sound is on by default", () => {
    expect(isMuted()).toBe(false);
  });

  test("the preference round-trips, and the buttons hear about it", () => {
    const heard = jest.fn();
    const stop = onMuteChange(heard);
    setMuted(true);
    expect(isMuted()).toBe(true);
    setMuted(false);
    expect(isMuted()).toBe(false);
    expect(heard).toHaveBeenCalledTimes(2);
    stop();
    setMuted(true);
    expect(heard).toHaveBeenCalledTimes(2);
  });
});

/** Enough Web Audio to see what was scheduled. */
const fakeAudio = (state = "running") => {
  const param = () => ({ value: 0, setValueAtTime: jest.fn(), exponentialRampToValueAtTime: jest.fn() });
  const made = [];
  class Ctx {
    constructor() { this.state = state; this.currentTime = 0; this.sampleRate = 8000; this.started = 0;
      this.destination = {}; made.push(this); }
    node(extra) { return { connect: jest.fn(), start: () => { this.started += 1; }, stop: jest.fn(),
      frequency: param(), gain: param(), ...extra }; }
    createOscillator() { return this.node(); }
    createBufferSource() { return this.node(); }
    createGain() { return this.node(); }
    createBiquadFilter() { return this.node(); }
    createBuffer(_, n) { return { getChannelData: () => new Float32Array(n) }; }
    resume() { this.resumed = true; return new Promise(() => {}); }
  }
  return { Ctx, made };
};

describe("the browser's rule: no sound before a touch", () => {
  const load = () => { let m; jest.isolateModules(() => { m = require("./chessSounds"); }); return m; };
  afterEach(() => { delete window.AudioContext; window.localStorage.clear(); });

  test("nothing is made or saved up before a touch, and it plays after one", () => {
    const { Ctx, made } = fakeAudio();
    window.AudioContext = Ctx;
    const m = load();
    m.playSound("move");
    expect(made).toHaveLength(0);
    window.dispatchEvent(new Event("pointerdown"));
    m.playSound("move");
    expect(made).toHaveLength(1);
    expect(made[0].started).toBe(2);   // only the second one: the first was not saved up
  });

  test("a context the browser still holds back gets nothing scheduled on it", () => {
    const { Ctx, made } = fakeAudio("suspended");
    window.AudioContext = Ctx;
    const m = load();
    window.dispatchEvent(new Event("pointerdown"));
    m.playSound("move");
    expect(made[0].resumed).toBe(true);
    expect(made[0].started).toBe(0);
  });

  test("muted makes nothing", () => {
    const { Ctx, made } = fakeAudio();
    window.AudioContext = Ctx;
    const m = load();
    m.setMuted(true);
    window.dispatchEvent(new Event("pointerdown"));
    m.playSound("capture");
    expect(made).toHaveLength(0);
  });

  test("a mate and the page's game over are one sound", () => {
    const { Ctx, made } = fakeAudio();
    window.AudioContext = Ctx;
    const m = load();
    window.dispatchEvent(new Event("pointerdown"));
    m.playSound("gameEnd");
    const once = made[0].started;
    m.playSound("gameEnd");
    expect(made[0].started).toBe(once);
  });

  test("every sound can be drawn", () => {
    const { Ctx } = fakeAudio();
    SOUND_KINDS.forEach((k) => { const c = new Ctx(); drawSound(c, k); expect([k, c.started > 0]).toEqual([k, true]); });
  });
});
