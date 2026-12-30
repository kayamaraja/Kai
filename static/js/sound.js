/* Drawing click for the Writing canvas: one tap on pointerdown, no repeats. */
(function () {
  "use strict";

  // Two bundled clicks (see static/audio/sounds/CREDITS.txt):
  //   soft_wood  — "UI Click Soft Wood V04" by zenosounds (CC BY 4.0)
  //   menu_click — "Videogame Menu BUTTON CLICK" by Christopherderp (CC0 1.0)
  // Off by default; volume 0..100 %; the variant is chosen in Settings.
  const DEFAULT_DRAW_SOUND = false;
  const DRAW_SOUND_VOLUME_MIN = 0;
  const DRAW_SOUND_VOLUME_MAX = 100;
  const DEFAULT_DRAW_SOUND_VOLUME = 80;
  const DRAW_SOUND_STYLES = {
    soft_wood: {
      file: "/static/audio/sounds/soft-wood-tap.wav",
      label: "Мягкий деревянный клик",
      hint: "Мягкий деревянный щелчок от zenosounds (по умолчанию)",
    },
    menu_click: {
      file: "/static/audio/sounds/menu-button-click.wav",
      label: "Щелчок кнопки меню",
      hint: "Короткий щелчок кнопки меню от Christopherderp (CC0)",
    },
  };
  const DRAW_SOUND_STYLE_KEYS = Object.keys(DRAW_SOUND_STYLES);
  const DEFAULT_DRAW_SOUND_STYLE = "soft_wood";
  const PITCH_JITTER = 0.03;

  function normalizeDrawSound(value) {
    if (typeof value === "boolean") return value;
    if (typeof value === "string") {
      const raw = value.trim().toLowerCase();
      if (raw === "true" || raw === "1") return true;
      if (raw === "false" || raw === "0") return false;
    }
    return DEFAULT_DRAW_SOUND;
  }

  function normalizeDrawSoundVolume(value) {
    if (typeof value === "boolean" || value === null || value === undefined) return DEFAULT_DRAW_SOUND_VOLUME;
    const raw = typeof value === "string" ? value.trim() : value;
    if (raw === "") return DEFAULT_DRAW_SOUND_VOLUME;
    const num = typeof raw === "number" ? raw : Number(raw);
    if (!Number.isInteger(num) || num < DRAW_SOUND_VOLUME_MIN || num > DRAW_SOUND_VOLUME_MAX) {
      return DEFAULT_DRAW_SOUND_VOLUME;
    }
    return num;
  }

  function normalizeDrawSoundStyle(value) {
    if (typeof value === "string") {
      const raw = value.trim().toLowerCase();
      if (Object.prototype.hasOwnProperty.call(DRAW_SOUND_STYLES, raw)) return raw;
    }
    return DEFAULT_DRAW_SOUND_STYLE;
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
  const buffers = {};
  const rawPromises = {};
  const pendingDecodes = {};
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

  function soundFile(style) {
    return DRAW_SOUND_STYLES[normalizeDrawSoundStyle(style)].file;
  }

  function loadRaw(style) {
    const key = normalizeDrawSoundStyle(style);
    if (!rawPromises[key]) {
      if (typeof fetch !== "function") return Promise.reject(new Error("fetch unavailable"));
      rawPromises[key] = fetch(soundFile(key), { cache: "force-cache" })
        .then((response) => {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.arrayBuffer();
        })
        .catch((err) => {
          rawPromises[key] = null;
          throw err;
        });
    }
    return rawPromises[key];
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

  function ensureBuffer(ctx, style) {
    const key = normalizeDrawSoundStyle(style);
    if (buffers[key]) return Promise.resolve(buffers[key]);
    if (pendingDecodes[key]) return pendingDecodes[key];
    const task = loadRaw(key)
      .then((raw) => decodeRaw(ctx, raw))
      .then(
        (decoded) => {
          buffers[key] = decoded;
          pendingDecodes[key] = null;
          return decoded;
        },
        (err) => {
          pendingDecodes[key] = null;
          throw err;
        }
      );
    pendingDecodes[key] = task;
    return task;
  }

  // Decode the small WAVs ahead of time through an OfflineAudioContext so it
  // never creates (or unlocks) a live AudioContext before the user acts.
  function preload() {
    const decoder = offlineContext();
    if (!decoder) return; // decoded lazily on the first tap instead
    DRAW_SOUND_STYLE_KEYS.forEach((key) => {
      ensureBuffer(decoder, key).catch(() => {
        counters.errors += 1;
      });
    });
  }

  /* ------------------------------------------------------------ live player */

  let audioCtx = null;
  let active = false;
  const playing = new Set();
  const counters = {
    strokes: 0, ended: 0, taps: 0, lastLevel: 0, lastVolume: 0, lastStyle: "", errors: 0,
  };

  function ensureContext() {
    if (audioCtx) return audioCtx;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioCtx = new Ctor();
    } catch (_err) {
      audioCtx = null;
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

  // Play the selected click once for one pointerdown.  Volume is a whole
  // percentage (0..100); there is no loop and no repeated tapping while the
  // pointer moves.
  function playTap(volume, style) {
    const key = normalizeDrawSoundStyle(style);
    const level = clamp(volume / 100, 0, 1);
    counters.lastVolume = volume;
    counters.lastLevel = level;
    counters.lastStyle = key;
    const buffer = buffers[key];
    if (level <= 0 || !audioCtx || !buffer) return false;
    try {
      const ctx = audioCtx;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.playbackRate.value = 1 + (rng() * 2 - 1) * PITCH_JITTER;
      const gain = ctx.createGain();
      gain.gain.value = level;
      src.connect(gain);
      gain.connect(ctx.destination);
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
    return true;
  }

  function start(value, volume, style) {
    if (active) end();
    if (!normalizeDrawSound(value)) return false;
    const key = normalizeDrawSoundStyle(style);
    const vol = normalizeDrawSoundVolume(volume);
    const ctx = ensureContext();
    if (!ctx) return false;
    wakeContext(ctx);
    active = true;
    counters.strokes += 1;
    if (buffers[key]) {
      playTap(vol, key);
    } else {
      // Normally preloaded; decode on demand once if the preload was not ready.
      ensureBuffer(ctx, key).then(
        (decoded) => {
          if (decoded) playTap(vol, key);
        },
        () => { counters.errors += 1; }
      );
    }
    return true;
  }

  function end(value) {
    if (!active) return;
    if (value !== undefined && !normalizeDrawSound(value)) return;
    active = false;
    counters.ended += 1;
    counters.lastLevel = 0;
  }

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", () => end());
  }

  preload();

  window.KaiSound = {
    DEFAULT_DRAW_SOUND,
    DRAW_SOUND_VOLUME_MIN,
    DRAW_SOUND_VOLUME_MAX,
    DEFAULT_DRAW_SOUND_VOLUME,
    DRAW_SOUND_STYLES,
    DRAW_SOUND_STYLE_KEYS,
    DEFAULT_DRAW_SOUND_STYLE,
    normalizeDrawSound,
    normalizeDrawSoundVolume,
    normalizeDrawSoundStyle,
    start,
    end,
    stats() {
      const loadedStyles = DRAW_SOUND_STYLE_KEYS.filter((key) => !!buffers[key]);
      return {
        supported: !!(window.AudioContext || window.webkitAudioContext),
        context: !!audioCtx,
        state: audioCtx ? audioCtx.state || "" : "",
        active: active ? "on" : "",
        loaded: loadedStyles.length === DRAW_SOUND_STYLE_KEYS.length,
        loadedStyles: loadedStyles,
        taps: counters.taps,
        strokes: counters.strokes,
        ended: counters.ended,
        lastLevel: counters.lastLevel,
        lastVolume: counters.lastVolume,
        lastStyle: counters.lastStyle,
        errors: counters.errors,
      };
    },
  };
})();
