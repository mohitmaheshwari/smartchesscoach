/**
 * Board sounds, synthesised.
 *
 * Nothing is shipped as an audio file on purpose. Recorded piece sounds carry
 * the same licensing question as piece artwork, and the Web Audio API can make
 * a convincing wooden click from noise — so there is no asset to attribute, no
 * download, and nothing to add to the bundle.
 *
 * A pure tone reads as a notification chime; a piece landing on a board is a
 * short broadband click with a fast decay. That is what `knock` builds.
 *
 * Every board makes these through components/LichessBoard.jsx (lib/boardSound.js
 * decides which). A page should not call playForSan for a move its board shows:
 * the move would sound twice.
 */

let ctxRef = null;

// Browsers allow sound only after the person has touched the page. Asking
// earlier is worse than silence: a suspended context keeps everything scheduled
// on it and plays the lot at once when it is finally allowed. So nothing is
// scheduled, and no context is made, before a first touch or key.
let touched = false;
let wanted = false; // a board is on screen, so a touch may open the context

const hasTouched = () => {
  if (touched) return true;
  try {
    return Boolean(navigator.userActivation && navigator.userActivation.hasBeenActive);
  } catch {
    return false;
  }
};

const resume = (ctx) => {
  const p = ctx.resume && ctx.resume();
  if (p && p.catch) p.catch(() => {});
  return p;
};

const getCtx = () => {
  if (typeof window === "undefined") return null;
  const Ctor = window.AudioContext || window.webkitAudioContext;
  if (!Ctor || !hasTouched()) return null;
  // NOTHING here may throw. 2026-10-08: playForSan runs on every move in
  // every mode, and `new AudioContext()` can throw -- browsers cap the
  // number of contexts (~6 in Chrome) and block construction without a
  // gesture. That exception propagated through click -> playForSan ->
  // makeMove, and because onPieceDrop must return true for a move to stick,
  // the piece snapped back: SOUND BROKE THE BOARD. Audio is never
  // load-bearing, so failure here must be silence, not a dead board.
  try {
    if (ctxRef && ctxRef.state === "closed") ctxRef = null;
    if (!ctxRef) ctxRef = new Ctor();
  } catch {
    ctxRef = null;
  }
  return ctxRef;
};

const onTouch = () => {
  touched = true;
  try {
    if (isMuted()) return;
    // iOS opens audio only inside the touch itself, and suspends it again when
    // the tab goes to the background, so this stays on for the whole visit.
    const ctx = ctxRef || (wanted ? getCtx() : null);
    if (ctx && ctx.state !== "running") resume(ctx);
  } catch {
    /* audio is never load-bearing */
  }
};

if (typeof window !== "undefined" && window.addEventListener) {
  ["pointerdown", "pointerup", "touchend", "keydown", "click"].forEach((type) =>
    window.addEventListener(type, onTouch, { capture: true, passive: true }));
}

/** A board is on screen: the next touch may open the audio context. */
export const wantSound = () => { wanted = true; };

const MUTE_KEY = "chessguru.board_sound_muted";
const muteListeners = new Set();

/** Sound is on by default; the preference is per-browser. */
export const isMuted = () => {
  try {
    return window.localStorage.getItem(MUTE_KEY) === "true";
  } catch {
    // Private mode, blocked storage: audible rather than silently broken.
    return false;
  }
};

export const setMuted = (muted) => {
  try {
    window.localStorage.setItem(MUTE_KEY, muted ? "true" : "false");
  } catch {
    /* preference simply does not persist */
  }
  muteListeners.forEach((fn) => { try { fn(); } catch { /* ignore */ } });
};

/** Called when the mute preference changes here; returns the unsubscribe. */
export const onMuteChange = (fn) => {
  muteListeners.add(fn);
  return () => { muteListeners.delete(fn); };
};

/**
 * A piece landing on a wooden board, built from what that actually is:
 *
 *   1. a very short broadband TRANSIENT (the contact), ~6ms, high-passed so
 *      it reads as "tap" and not "hiss"
 *   2. a damped low BODY resonance (the board itself ringing), a sine around
 *      150-260Hz falling slightly as it decays
 *
 * The previous version was a single band-passed noise burst at 1100Hz, which
 * is a thin "tick" -- the sound of a fingernail, not of a piece. Mohit,
 * 2026-10-08: "i hear the sound but don't like it". Two layers is the
 * smallest change that makes it read as wood.
 */
const knock = (ctx, { body, bodyEnd, bodyGain, tap, tapGain, duration, at = 0 }) => {
  const now = ctx.currentTime + at;

  // --- 1. contact transient -------------------------------------------
  const tapFrames = Math.floor(ctx.sampleRate * 0.006);
  const tapBuf = ctx.createBuffer(1, tapFrames, ctx.sampleRate);
  const tapData = tapBuf.getChannelData(0);
  for (let i = 0; i < tapFrames; i += 1) {
    tapData[i] = (Math.random() * 2 - 1) * Math.exp((-9 * i) / tapFrames);
  }
  const tapSrc = ctx.createBufferSource();
  tapSrc.buffer = tapBuf;
  const tapHp = ctx.createBiquadFilter();
  tapHp.type = "highpass";
  tapHp.frequency.value = tap;
  const tapVol = ctx.createGain();
  // Also as its resting value: a scheduled start can land a sample before the
  // automation, and a gain rests at 1, which was a full-volume tick.
  tapVol.gain.value = tapGain;
  tapVol.gain.setValueAtTime(tapGain, now);
  tapVol.gain.exponentialRampToValueAtTime(0.0001, now + 0.03);
  tapSrc.connect(tapHp); tapHp.connect(tapVol); tapVol.connect(ctx.destination);
  tapSrc.start(now); tapSrc.stop(now + 0.04);

  // --- 2. board body ---------------------------------------------------
  const osc = ctx.createOscillator();
  osc.type = "sine";
  osc.frequency.setValueAtTime(body, now);
  osc.frequency.exponentialRampToValueAtTime(bodyEnd, now + duration);
  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass";
  lp.frequency.value = 1400;
  const vol = ctx.createGain();
  // Percussive envelope: near-instant attack, exponential fall, no tail.
  vol.gain.setValueAtTime(0.0001, now);
  vol.gain.exponentialRampToValueAtTime(bodyGain, now + 0.004);
  vol.gain.exponentialRampToValueAtTime(0.0001, now + duration);
  osc.connect(lp); lp.connect(vol); vol.connect(ctx.destination);
  osc.start(now); osc.stop(now + duration + 0.02);
};

/** One soft note, `to` being where its pitch slides if it slides. */
const note = (ctx, { freq, to, at = 0, dur, gain, type = "triangle" }) => {
  const now = ctx.currentTime + at;
  const osc = ctx.createOscillator();
  const vol = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, now);
  if (to) osc.frequency.exponentialRampToValueAtTime(to, now + dur);
  vol.gain.setValueAtTime(0.0001, now);
  vol.gain.exponentialRampToValueAtTime(gain, now + 0.012);
  vol.gain.exponentialRampToValueAtTime(0.0001, now + dur);
  osc.connect(vol); vol.connect(ctx.destination);
  osc.start(now); osc.stop(now + dur + 0.02);
};

const MOVE = { body: 190, bodyEnd: 120, bodyGain: 0.26, tap: 2600, tapGain: 0.1, duration: 0.085 };

const SOUNDS = {
  /** A quiet move: a soft knock. */
  move: (ctx) => knock(ctx, MOVE),
  /** Stepping back through a game: the same knock, further away. */
  back: (ctx) => knock(ctx, { ...MOVE, bodyGain: 0.1, tapGain: 0.035 }),
  /** A capture: heavier and a touch longer, so the two are distinguishable. */
  capture: (ctx) =>
    knock(ctx, { body: 150, bodyEnd: 92, bodyGain: 0.34, tap: 1900, tapGain: 0.17, duration: 0.125 }),
  /** Castling: two pieces land, the king and then the rook. */
  castle: (ctx) => {
    knock(ctx, MOVE);
    knock(ctx, { ...MOVE, body: 165, bodyEnd: 105, at: 0.11 });
  },
  /** Check: the knock, then a clear two-note rise. Attention, not alarm. */
  check: (ctx) => {
    knock(ctx, { ...MOVE, bodyEnd: 130, bodyGain: 0.24, duration: 0.08 });
    note(ctx, { freq: 660, at: 0.055, dur: 0.13, gain: 0.075 });
    note(ctx, { freq: 880, at: 0.12, dur: 0.13, gain: 0.075 });
  },
  /** Promotion: the pawn lands and climbs. */
  promotion: (ctx) => {
    knock(ctx, MOVE);
    note(ctx, { freq: 523, at: 0.06, dur: 0.12, gain: 0.06 });
    note(ctx, { freq: 659, at: 0.13, dur: 0.12, gain: 0.06 });
    note(ctx, { freq: 784, at: 0.2, dur: 0.22, gain: 0.07 });
  },
  /** The game is over: the last piece, then a low chord that settles. */
  gameEnd: (ctx) => {
    knock(ctx, { body: 150, bodyEnd: 92, bodyGain: 0.34, tap: 1900, tapGain: 0.17, duration: 0.125 });
    [[392, 0.1], [494, 0.14]].forEach(([freq, at]) => note(ctx, { freq, at, dur: 0.28, gain: 0.05 }));
    [[262, 0.36], [330, 0.38], [392, 0.4]].forEach(([freq, at]) =>
      note(ctx, { freq, at, dur: 0.6, gain: 0.05 }));
  },
  /** A piece going back where it came from: two short dull taps, no scolding. */
  snapback: (ctx) => {
    knock(ctx, { body: 130, bodyEnd: 90, bodyGain: 0.16, tap: 900, tapGain: 0.05, duration: 0.06, at: 0.06 });
    knock(ctx, { body: 110, bodyEnd: 80, bodyGain: 0.16, tap: 900, tapGain: 0.05, duration: 0.07, at: 0.14 });
  },
  /** The answer was right. Waits for the piece to land first. */
  correct: (ctx) => {
    note(ctx, { freq: 587, at: 0.14, dur: 0.14, gain: 0.09 });
    note(ctx, { freq: 880, at: 0.23, dur: 0.24, gain: 0.09 });
  },
  /** The answer was not right: one soft fall. */
  wrong: (ctx) => note(ctx, { freq: 294, to: 220, at: 0.14, dur: 0.26, gain: 0.1, type: "sine" }),
  /**
   * A move that cost material. Deliberately NOT an alarm: a dull low knock and
   * a short fall, so it reads as "that one hurt" rather than a buzzer. Mohit's
   * rule is undramatic coaching -- the sound must not be the loudest thing
   * that happens when a 900 hangs a piece.
   */
  blunder: (ctx) => {
    knock(ctx, { body: 120, bodyEnd: 70, bodyGain: 0.3, tap: 1200, tapGain: 0.12, duration: 0.16 });
    note(ctx, { freq: 300, to: 165, at: 0.04, dur: 0.32, gain: 0.06, type: "sine" });
  },
};

export const SOUND_KINDS = Object.keys(SOUNDS);

/** Draw one sound on a context. For tests and for rendering a sound offline. */
export const drawSound = (ctx, kind) => SOUNDS[kind](ctx);

const LATE_MS = 300;          // a sound later than this no longer belongs to its move
const END_AGAIN_MS = 10000;   // the board's mate and the page's "game over" are one event
let lastEndAt = 0;

/** Play a sound by name. Never throws, and says nothing when muted or not yet allowed. */
export const playSound = (kind) => {
  try {
    const draw = SOUNDS[kind];
    if (!draw || isMuted()) return;
    if (kind === "gameEnd") {
      if (Date.now() - lastEndAt < END_AGAIN_MS) return;
      lastEndAt = Date.now();
    }
    const ctx = getCtx();
    if (!ctx) return;
    if (ctx.state === "running" || ctx.state === undefined) {
      draw(ctx);
      return;
    }
    const asked = Date.now();
    const p = ctx.resume && ctx.resume();
    if (!p || !p.then) return;
    p.then(() => {
      if (ctx.state === "running" && Date.now() - asked < LATE_MS && !isMuted()) draw(ctx);
    }).catch(() => {});
  } catch {
    /* audio is never load-bearing; a failure must not break a move */
  }
};

/** Which sound a move makes, from its notation. The bigger event wins. */
export const soundKindForSan = (san) => {
  const s = typeof san === "string" ? san : "";
  if (s.includes("#")) return "gameEnd";
  if (s.includes("+")) return "check";
  if (s.includes("=")) return "promotion";
  if (s.startsWith("O-O") || s.startsWith("0-0")) return "castle";
  if (s.includes("x")) return "capture";
  return "move";
};

export const playMove = () => playSound("move");
export const playCapture = () => playSound("capture");
export const playCheck = () => playSound("check");
export const playBlunder = () => playSound("blunder");
export const playForSan = (san) => playSound(soundKindForSan(san));

export default playForSan;
