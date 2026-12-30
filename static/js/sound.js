/* Drawing taps for the Writing canvas (Web Audio + one bundled soft wood click). */
(function () {
  "use strict";

  // One sound, one on/off setting.  "UI Click Soft Wood V04" by zenosounds
  // (CC BY 4.0, see static/audio/sounds/CREDITS.txt) is on by default.
  const DEFAULT_DRAW_SOUND = true;
  const SOUND_FILE = "/static/audio/sounds/soft-wood-tap.wav";
  const MASTER_GAIN = 0.8;
  const PITCH_JITTER = 0.04;
  // While the pointer keeps moving inside a stroke, lighter taps repeat at
  // a calm tempo; faster movement makes them a little quicker and louder.
  const TAP_INTERVAL_SLOW_MS = 180;
  const TAP_INTERVAL_FAST_MS = 100;

  function normalizeDrawSound(value) {
    if (typeof value === "boolean") return value;
    if (typeof value === "string") {
      const raw = value.trim().toLowerCase();
      if (raw === "true" || raw === "1") return true;
      if (raw === "false" || raw === "0") return false;
    }
    return DEFAULT_DRAW_SOUND;
  }

  function clamp(value, lo, hi) {
    return value < lo ? lo : (value > hi ? hi : value);
  }

  function makeRng(seed) {
    let a = seed >>> 0;
    return function next() {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* --------------------------------------------------------- sample loading */

  const rng = makeRng(0x5a17c0de);
  let buffer = null;
  let rawPromise = null;
  let pending = null;
  let decodeCtx = null;

  function offlineContext() {
    if (decodeCtx) return decodeCtx;
    const Ctor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!Ctor) return null;
    try {
      decodeCtx = new Ctor(1, 1, 44100);
    } catch (_err) {
      decodeCtx = null;
    }
    return decodeCtx;
  }

  function loadRaw() {
    if (!rawPromise) {
      if (typeof fetch !== "function") return Promise.reject(new Error("fetch unavailable"));
      rawPromise = fetch(SOUND_FILE, { cache: "force-cache" })
        .then((response) => {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.arrayBuffer();
        })
        .catch((err) => {
          rawPromise = null;
          throw err;
        });
    }
    return rawPromise;
  }

  function decodeRaw(ctx, raw) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const ok = (decoded) => {
        if (settled) return;
        settled = true;
        resolve(decoded);
      };
      const fail = (err) => {
        if (settled) return;
        settled = true;
        reject(err || new Error("decode failed"));
      };
      try {
        // decodeAudioData may detach the buffer it receives, so hand it a copy:
        // the raw bytes stay reusable if a retry with the live context is needed.
        const result = ctx.decodeAudioData(raw.slice(0), ok, fail);
        if (result && typeof result.then === "function") result.then(ok, fail);
      } catch (err) {
        fail(err);
      }
    });
  }

  function ensureBuffer(ctx) {
    if (buffer) return Promise.resolve(buffer);
    if (pending) return pending;
    const task = loadRaw()
      .then((raw) => decodeRaw(ctx, raw))
      .then(
        (decoded) => {
          buffer = decoded;
          pending = null;
          return decoded;
        },
        (err) => {
          pending = null;
          throw err;
        }
      );
    pending = task;
    return task;
  }

  // Decode the small WAV ahead of time through an OfflineAudioContext so it
  // never creates (or unlocks) a live AudioContext before the user acts.
  function preload() {
    const decoder = offlineContext();
    if (!decoder) return; // decoded lazily on the first tap instead
    ensureBuffer(decoder).catch(() => {
      counters.errors += 1;
    });
  }

  /* ------------------------------------------------------------ live player */

  let audioCtx = null;
  let master = null;
  let active = null;
  const playing = new Set();
  const counters = { strokes: 0, ended: 0, taps: 0, lastKey: "", lastLevel: 0, errors: 0 };

  function nowMs() {
    if (typeof performance !== "undefined" && performance.now) return performance.now();
    return Date.now();
  }

  function ensureContext() {
    if (audioCtx) return audioCtx;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioCtx = new Ctor();
      master = audioCtx.createGain();
      master.gain.value = MASTER_GAIN;
      master.connect(audioCtx.destination);
    } catch (_err) {
      audioCtx = null;
      master = null;
      counters.errors += 1;
    }
    return audioCtx;
  }

  function wakeContext(ctx) {
    if (ctx.state === "suspended" && typeof ctx.resume === "function") {
      try {
        const pendingResume = ctx.resume();
        if (pendingResume && typeof pendingResume.catch === "function") pendingResume.catch(() => {});
      } catch (_err) { /* ignore */ }
    }
  }

  function playTap(level) {
    if (!audioCtx || !master || !buffer) return false;
    try {
      const ctx = audioCtx;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.playbackRate.value = 1 + (rng() * 2 - 1) * PITCH_JITTER;
      const gain = ctx.createGain();
      gain.gain.value = clamp(level * (0.94 + rng() * 0.12), 0, 1.5);
      src.connect(gain);
      gain.connect(master);
      playing.add(src);
      src.onended = function () {
        playing.delete(src);
        try { src.disconnect(); } catch (_err) { /* ignore */ }
        try { gain.disconnect(); } catch (_err) { /* ignore */ }
      };
      src.start(ctx.currentTime + 0.002);
    } catch (_err) {
      counters.errors += 1;
      return false;
    }
    counters.taps += 1;
    counters.lastLevel = level;
    return true;
  }

  function start(value) {
    if (active) end();
    if (!normalizeDrawSound(value)) return false;
    const ctx = ensureContext();
    if (!ctx) return false;
    wakeContext(ctx);
    active = { lastTapAt: nowMs() };
    counters.strokes += 1;
    counters.lastKey = "on";
    if (buffer) {
      playTap(1);
    } else {
      // Normally preloaded; decode on demand if the preload was not ready.
      ensureBuffer(ctx).then(
        (decoded) => {
          if (decoded && active) playTap(1);
        },
        () => { counters.errors += 1; }
      );
    }
    return true;
  }

  function move(value, speed) {
    if (!active || !audioCtx || !normalizeDrawSound(value)) return;
    const s = clamp(Number(speed) || 0, 0, 4);
    if (s < 0.015) return; // pointer jitter or a pause: no extra tap
    const norm = Math.min(1, Math.sqrt(s / 0.9));
    const stamp = nowMs();
    const interval = TAP_INTERVAL_SLOW_MS - (TAP_INTERVAL_SLOW_MS - TAP_INTERVAL_FAST_MS) * norm;
    if (stamp - active.lastTapAt < interval) return;
    active.lastTapAt = stamp;
    const level = 0.3 + 0.42 * norm;
    if (buffer) playTap(level);
  }

  function end(value) {
    if (!active) return;
    if (value !== undefined && !normalizeDrawSound(value)) return;
    active = null;
    counters.ended += 1;
    counters.lastLevel = 0;
  }

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", () => end());
  }

  preload();

  window.KaiSound = {
    DEFAULT_DRAW_SOUND,
    normalizeDrawSound,
    start,
    move,
    end,
    stats() {
      return {
        supported: !!(window.AudioContext || window.webkitAudioContext),
        context: !!audioCtx,
        state: audioCtx ? audioCtx.state || "" : "",
        active: active ? "on" : "",
        loaded: !!buffer,
        taps: counters.taps,
        strokes: counters.strokes,
        ended: counters.ended,
        lastKey: counters.lastKey,
        lastLevel: counters.lastLevel,
        errors: counters.errors,
      };
    },
  };
})();
