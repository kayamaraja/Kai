/* Procedural drawing sounds for the Writing canvas (Web Audio, no assets). */
(function () {
  "use strict";

  const DRAW_SOUNDS = [
    { key: "off", label: "Выключен", hint: "Без звука при рисовании (по умолчанию)" },
    { key: "chalk", label: "Мел по доске", hint: "Сухой зернистый скрип мела по доске" },
    { key: "pencil", label: "Карандаш по бумаге", hint: "Мягкий шелест карандаша по бумаге" },
    { key: "pen", label: "Перо по бумаге", hint: "Тонкий царапающий штрих пера" },
    { key: "brush", label: "Кисть по бумаге", hint: "Тихий мягкий шорох кисти" },
    { key: "marker", label: "Маркер", hint: "Мягкий скрип фломастера" },
  ];
  const DEFAULT_DRAW_SOUND = "off";

  function normalizeDrawSound(value) {
    if (typeof value === "string") {
      const raw = value.trim().toLowerCase();
      if (DRAW_SOUNDS.some((item) => item.key === raw)) return raw;
    }
    return DEFAULT_DRAW_SOUND;
  }

  function drawSoundByKey(value) {
    const key = normalizeDrawSound(value);
    return DRAW_SOUNDS.find((item) => item.key === key) || DRAW_SOUNDS[0];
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

  function makeGain(ctx, value) {
    const node = ctx.createGain();
    node.gain.value = value;
    return node;
  }

  function makeFilter(ctx, type, frequency, q, gain) {
    const node = ctx.createBiquadFilter();
    node.type = type;
    node.frequency.value = frequency;
    node.Q.value = q === undefined ? 1 : q;
    if (gain !== undefined) node.gain.value = gain;
    return node;
  }

  // Stereo noise buffers: white for crisp/grainy textures, pink (Paul Kellet
  // filter) for the softer paper and brush sounds.  Deterministic so the
  // same sound is produced on every run.
  const noiseCache = new WeakMap();
  function noiseFor(ctx, kind) {
    let cache = noiseCache.get(ctx);
    if (!cache) {
      cache = {};
      noiseCache.set(ctx, cache);
    }
    if (cache[kind]) return cache[kind];
    const length = Math.floor(ctx.sampleRate * 2);
    const buffer = ctx.createBuffer(2, length, ctx.sampleRate);
    const rng = makeRng(kind === "white" ? 0x51f15e : 0x9e3779b9);
    for (let ch = 0; ch < 2; ch += 1) {
      const data = buffer.getChannelData(ch);
      let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
      for (let i = 0; i < length; i += 1) {
        const white = rng() * 2 - 1;
        if (kind === "white") {
          data[i] = white;
        } else {
          b0 = 0.99886 * b0 + white * 0.0555179;
          b1 = 0.99332 * b1 + white * 0.0750759;
          b2 = 0.969 * b2 + white * 0.153852;
          b3 = 0.8665 * b3 + white * 0.3104856;
          b4 = 0.55 * b4 + white * 0.5329522;
          b5 = -0.7616 * b5 - white * 0.016898;
          data[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.11;
          b6 = white * 0.115926;
        }
      }
    }
    cache[kind] = buffer;
    return buffer;
  }

  // Every sound is a looping noise source through a small filter chain.
  // `tex` carries the grainy flutter (LFOs add to its base gain), `activity`
  // is the stroke-speed envelope (0 = silent, 1 = full) and `out` is the
  // fixed loudness trim of the preset.
  const RECIPES = {
    chalk: {
      noise: "white",
      offset: 0.13,
      trim: 0.36,
      texture: 0.64,
      lfos: [[43, 0.2], [3.1, 0.09]],
      build(ctx, src, tex) {
        const hp = makeFilter(ctx, "highpass", 620, 0.6);
        const bp = makeFilter(ctx, "bandpass", 1900, 0.9);
        const peak = makeFilter(ctx, "peaking", 2900, 1.2, 5);
        const lp = makeFilter(ctx, "lowpass", 4200, 0.5);
        src.connect(hp);
        hp.connect(bp);
        bp.connect(peak);
        peak.connect(lp);
        lp.connect(tex);
        // A faint narrow resonance adds the chalky squeak of the board.
        const squeak = makeFilter(ctx, "bandpass", 1550, 8);
        const squeakGain = makeGain(ctx, 0.28);
        src.connect(squeak);
        squeak.connect(squeakGain);
        squeakGain.connect(tex);
      },
    },
    pencil: {
      noise: "pink",
      offset: 0.41,
      trim: 0.64,
      texture: 0.74,
      lfos: [[27, 0.15], [2.4, 0.08]],
      build(ctx, src, tex) {
        const hp = makeFilter(ctx, "highpass", 480, 0.5);
        const lp = makeFilter(ctx, "lowpass", 3200, 0.5);
        const peak = makeFilter(ctx, "peaking", 1500, 0.9, 4);
        src.connect(hp);
        hp.connect(lp);
        lp.connect(peak);
        peak.connect(tex);
        const scratch = makeFilter(ctx, "bandpass", 2500, 1.3);
        const scratchGain = makeGain(ctx, 0.28);
        src.connect(scratch);
        scratch.connect(scratchGain);
        scratchGain.connect(tex);
      },
    },
    pen: {
      noise: "white",
      offset: 0.27,
      trim: 0.28,
      texture: 0.62,
      lfos: [[61, 0.27], [5.3, 0.1]],
      build(ctx, src, tex) {
        const hp = makeFilter(ctx, "highpass", 1200, 0.6);
        const bp = makeFilter(ctx, "bandpass", 3000, 1.2);
        const peak = makeFilter(ctx, "peaking", 4400, 1.5, 5);
        const lp = makeFilter(ctx, "lowpass", 6800, 0.5);
        src.connect(hp);
        hp.connect(bp);
        bp.connect(peak);
        peak.connect(lp);
        lp.connect(tex);
        const tick = makeFilter(ctx, "bandpass", 2200, 3);
        const tickGain = makeGain(ctx, 0.25);
        src.connect(tick);
        tick.connect(tickGain);
        tickGain.connect(tex);
      },
    },
    brush: {
      noise: "pink",
      offset: 0.63,
      trim: 0.82,
      texture: 0.82,
      lfos: [[8.5, 0.1], [1.7, 0.12]],
      build(ctx, src, tex, graph) {
        const lp = makeFilter(ctx, "lowpass", 1100, 0.5);
        const hp = makeFilter(ctx, "highpass", 220, 0.5);
        src.connect(lp);
        lp.connect(hp);
        hp.connect(tex);
        // Faster strokes open the filter a little, like a brush swish.
        graph.sweep = [{ param: lp.frequency, base: 950, span: 520 }];
      },
    },
    marker: {
      noise: "white",
      offset: 0.52,
      trim: 1.1,
      texture: 0.66,
      lfos: [[14, 0.08], [2.2, 0.06]],
      build(ctx, src, tex, graph) {
        const squeak = makeFilter(ctx, "bandpass", 860, 4.5);
        const squeakGain = makeGain(ctx, 0.85);
        src.connect(squeak);
        squeak.connect(squeakGain);
        squeakGain.connect(tex);
        const upper = makeFilter(ctx, "bandpass", 1720, 6);
        const upperGain = makeGain(ctx, 0.22);
        src.connect(upper);
        upper.connect(upperGain);
        upperGain.connect(tex);
        const hiss = makeFilter(ctx, "lowpass", 1500, 0.5);
        const hissGain = makeGain(ctx, 0.3);
        src.connect(hiss);
        hiss.connect(hissGain);
        hissGain.connect(tex);
        // The felt tip squeaks brighter as the stroke speeds up.
        graph.sweep = [
          { param: squeak.frequency, base: 860, span: 300 },
          { param: upper.frequency, base: 1720, span: 600 },
        ];
      },
    },
  };

  function createGraph(ctx, key, master) {
    const recipe = RECIPES[key];
    if (!recipe) return null;
    const src = ctx.createBufferSource();
    src.buffer = noiseFor(ctx, recipe.noise);
    src.loop = true;
    const tex = makeGain(ctx, recipe.texture);
    const activity = makeGain(ctx, 0);
    const out = makeGain(ctx, recipe.trim);
    const graph = { key, src, tex, activity, out, sweep: [], lfos: [] };
    recipe.build(ctx, src, tex, graph);
    tex.connect(activity);
    activity.connect(out);
    for (let i = 0; i < recipe.lfos.length; i += 1) {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.value = recipe.lfos[i][0];
      const depth = makeGain(ctx, recipe.lfos[i][1]);
      osc.connect(depth);
      depth.connect(tex.gain);
      osc.start();
      graph.lfos.push(osc);
    }
    src.start(0, recipe.offset || 0);
    if (master) out.connect(master);
    return graph;
  }

  /* ------------------------------------------------------------ live player */

  let audioCtx = null;
  let master = null;
  let active = null;
  let silenceTimer = null;
  let lastMoveCheck = -1e9;
  let graphs = null;
  const counters = { strokes: 0, ended: 0, lastKey: "", lastLevel: 0, errors: 0 };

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
      master = makeGain(audioCtx, 1);
      master.connect(audioCtx.destination);
      graphs = {};
    } catch (err) {
      audioCtx = null;
      master = null;
      graphs = null;
      counters.errors += 1;
    }
    return audioCtx;
  }

  function ensureGraph(key) {
    if (!audioCtx || !graphs) return null;
    if (!graphs[key]) graphs[key] = createGraph(audioCtx, key, master);
    return graphs[key] || null;
  }

  function clearSilenceTimer() {
    if (silenceTimer !== null) {
      clearTimeout(silenceTimer);
      silenceTimer = null;
    }
  }

  // When the pointer pauses inside a stroke no pointermove events arrive, so
  // a short timer fades the sound out instead of leaving the last gain on.
  function scheduleSilence() {
    clearSilenceTimer();
    silenceTimer = setTimeout(() => {
      silenceTimer = null;
      if (!active || !audioCtx) return;
      try {
        active.graph.activity.gain.setTargetAtTime(0, audioCtx.currentTime, 0.05);
      } catch (_err) { /* ignore */ }
      counters.lastLevel = 0;
    }, 110);
  }

  function start(value) {
    const key = normalizeDrawSound(value);
    if (active) end();
    if (key === "off") return false;
    const ctx = ensureContext();
    if (!ctx) return false;
    if (ctx.state === "suspended" && typeof ctx.resume === "function") {
      try {
        const pending = ctx.resume();
        if (pending && typeof pending.catch === "function") pending.catch(() => {});
      } catch (_err) { /* ignore */ }
    }
    const graph = ensureGraph(key);
    if (!graph) return false;
    clearSilenceTimer();
    lastMoveCheck = -1e9;
    active = { key, graph };
    try {
      const now = ctx.currentTime;
      const gain = graph.activity.gain;
      gain.cancelScheduledValues(now);
      gain.setValueAtTime(0, now);
      gain.setTargetAtTime(0.28, now, 0.02);
    } catch (_err) {
      graph.activity.gain.value = 0;
    }
    counters.strokes += 1;
    counters.lastKey = key;
    counters.lastLevel = 0.28;
    // A quick tap that never moves still produces a short, soft stroke sound.
    scheduleSilence();
    return true;
  }

  function move(value, speed) {
    if (!active || !audioCtx) return;
    const key = normalizeDrawSound(value);
    if (key !== active.key) return;
    const stamp = nowMs();
    if (stamp - lastMoveCheck < 24) return;
    lastMoveCheck = stamp;
    const s = clamp(Number(speed) || 0, 0, 4);
    const norm = Math.min(1, Math.sqrt(s / 1.1));
    const level = 0.28 + 0.72 * norm;
    const graph = active.graph;
    const now = audioCtx.currentTime;
    try {
      graph.activity.gain.setTargetAtTime(level, now, 0.035);
      for (let i = 0; i < graph.sweep.length; i += 1) {
        const sw = graph.sweep[i];
        sw.param.setTargetAtTime(sw.base + sw.span * norm, now, 0.05);
      }
    } catch (_err) { /* ignore */ }
    counters.lastLevel = level;
    scheduleSilence();
  }

  function end(value) {
    clearSilenceTimer();
    if (!active) return;
    if (value !== undefined && normalizeDrawSound(value) !== active.key) return;
    const graph = active.graph;
    active = null;
    counters.ended += 1;
    counters.lastLevel = 0;
    if (!audioCtx) return;
    try {
      graph.activity.gain.setTargetAtTime(0, audioCtx.currentTime, 0.025);
    } catch (_err) {
      graph.activity.gain.value = 0;
    }
  }

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", () => end());
  }

  window.KaiSound = {
    DRAW_SOUNDS,
    DEFAULT_DRAW_SOUND,
    normalizeDrawSound,
    drawSoundByKey,
    start,
    move,
    end,
    stats() {
      return {
        supported: !!(window.AudioContext || window.webkitAudioContext),
        context: !!audioCtx,
        state: audioCtx ? audioCtx.state || "" : "",
        active: active ? active.key : "",
        graphs: graphs ? Object.keys(graphs) : [],
        strokes: counters.strokes,
        ended: counters.ended,
        lastKey: counters.lastKey,
        lastLevel: counters.lastLevel,
        errors: counters.errors,
      };
    },
    // Used by diagnostics/loudness checks to render one texture offline.
    _createGraph: createGraph,
  };
})();
