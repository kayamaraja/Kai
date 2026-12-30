/* Kai brush engine.
 *
 * The default "pen" is the pressure-sensitive ink pen drawn with
 * perfect-freehand v1.2.3 (MIT, tldraw/Excalidraw):
 * https://github.com/steveruizok/perfect-freehand
 *
 * The nine other brushes are a browser port of Krita presets from the
 * CC-0 Krita 4 Default Resources bundle (Wet Bristles Rough, Wet Bristles,
 * Charcoal Pencil Thin, Chalk Soft, Chalk Grains, Dry Textured Creases,
 * Dry Brushing, Bristles-5 Flat, Bristles-4 Glaze).  They use the real brush
 * tips and texture patterns from that bundle, the pressure curves,
 * spacing, scatter, rotation, texture masks and masking brush settings from
 * the .kpp presets.
 *
 * All coordinates are in the 256 x 256 logical cell space.  The dab engine
 * rasterises at 512 x 512 (2 reference pixels per logical unit), which is
 * independent of the display canvas size and makes live rendering and a
 * full replay deterministic.  The optional third point coordinate is
 * pressure (0..1) captured from pointer speed or a stylus.
 */
(function () {
  "use strict";

  const PF = window.PerfectFreehand;

  const WRITE_ZOOMS = [100, 125, 150, 175, 200, 225, 250, 275, 300];
  const WRITE_FULLSCREEN_SIZES = [0, 800, 1000, 1200, 1400, 1600];

  const BRUSH_SIZE_MIN = 20;
  const BRUSH_SIZE_MAX = 400;
  const DEFAULT_BRUSH_SIZE = 100;
  const BRUSH_OPACITY_MIN = 1;
  const BRUSH_OPACITY_MAX = 100;
  const DEFAULT_BRUSH_OPACITY = 100;

  // baseSize is the effective engine scale at 100 % on the brush size slider.
  // Every brush has its own scale, so the default 100 % gives a comfortable
  // writing size for each brush; 20..400 % multiplies that base.
  const BRUSH_STYLES = [
    {
      key: "pen",
      label: "Перо",
      hint: "Лёгкая линия с нажимом — прежнее перо Kai",
      baseSize: 125,
    },
    {
      key: "wet_bristles_rough",
      label: "Wet Bristles Rough",
      hint: "Жёсткая щетина: зернистый след и размытые края",
      baseSize: 20,
    },
    {
      key: "wet_bristles",
      label: "Wet Bristles",
      hint: "Мокрая плоская кисть с гладким размывом",
      baseSize: 20,
    },
    {
      key: "charcoal_pencil_thin",
      label: "Charcoal Pencil Thin",
      hint: "Тонкий угольный карандаш с зернистой текстурой",
      baseSize: 450,
    },
    {
      key: "chalk_soft",
      label: "Chalk Soft",
      hint: "Мягкая пастель с зернистым штрихом",
      baseSize: 15,
    },
    {
      key: "chalk_grainy",
      label: "Chalk Grainy",
      hint: "Зернистый мелок: фактура камня и неровный край",
      baseSize: 15,
    },
    {
      key: "dry_textured_creases",
      label: "Dry Textured Creases",
      hint: "Сухая кисть с выраженными складками и потёртостями",
      baseSize: 15,
    },
    {
      key: "dry_brushing",
      label: "Dry Brushing",
      hint: "Сухой мазок с бумажной фактурой",
      baseSize: 40,
    },
    {
      key: "bristles_5_flat",
      label: "Bristles-5 Flat",
      hint: "Широкая плоская кисть с ровным плотным мазком",
      baseSize: 30,
    },
    {
      key: "bristles_4_glaze",
      label: "Bristles-4 Glaze",
      hint: "Мягкая кисть для полупрозрачной лессировки",
      baseSize: 30,
    },
  ];
  const DEFAULT_BRUSH_STYLE = "pen";

  // Four base colours keep Settings compact; any other colour can be picked
  // with the free colour palette (stored as a #rrggbb hex string).
  const BRUSH_COLORS = [
    { hex: "#ece9f4", label: "Светлый" },
    { hex: "#f2c14e", label: "Золотой" },
    { hex: "#ff7a6b", label: "Коралловый" },
    { hex: "#5cc8ff", label: "Небесный" },
  ];
  const DEFAULT_BRUSH_COLOR = BRUSH_COLORS[0].hex;
  // Values saved by Kai 1.4.0 (fixed palette keys) are migrated to hex.
  const LEGACY_BRUSH_COLORS = {
    light: "#ece9f4",
    white: "#ffffff",
    gold: "#f2c14e",
    amber: "#f59e42",
    coral: "#ff7a6b",
    pink: "#f47bb5",
    violet: "#a78bfa",
    sky: "#5cc8ff",
    mint: "#5fe0c0",
    green: "#6fd67a",
  };

  function normalizeBrushColor(value) {
    const raw = String(value === null || value === undefined ? "" : value).trim().toLowerCase();
    if (LEGACY_BRUSH_COLORS[raw]) return LEGACY_BRUSH_COLORS[raw];
    return /^#[0-9a-f]{6}$/.test(raw) ? raw : DEFAULT_BRUSH_COLOR;
  }

  function parseRgb(hex) {
    const h = normalizeBrushColor(hex);
    return [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
  }

  function brushStyleByKey(key) {
    const wanted = String(key || "").toLowerCase();
    return BRUSH_STYLES.find((item) => item.key === wanted) || BRUSH_STYLES[0];
  }

  function brushColorByKey(key) {
    const hex = normalizeBrushColor(key);
    const preset = BRUSH_COLORS.find((item) => item.hex === hex);
    return { key: hex, hex, label: preset ? preset.label : "Свой цвет" };
  }

  function clampNumber(value, lo, hi) {
    return value < lo ? lo : value > hi ? hi : value;
  }

  function normalizeBrushSize(value) {
    const num = Number(value);
    if (!Number.isInteger(num) || num < BRUSH_SIZE_MIN || num > BRUSH_SIZE_MAX) return DEFAULT_BRUSH_SIZE;
    return num;
  }

  // Converts the shared 20..400 % slider value into the engine percentage
  // using the brush's own base scale (100 % = baseSize).
  function effectiveBrushSize(styleKey, size) {
    const style = brushStyleByKey(styleKey);
    return (normalizeBrushSize(size) / 100) * style.baseSize;
  }

  // Engine percentages may exceed 400 % (Charcoal Pencil Thin starts at 450 %).
  function normalizeEngineSize(value) {
    const num = Number(value);
    if (!Number.isFinite(num) || num <= 0) return 100;
    return clampNumber(num, 0.5, 5000);
  }

  function normalizeBrushOpacity(value) {
    const num = Number(value);
    if (!Number.isInteger(num) || num < BRUSH_OPACITY_MIN || num > BRUSH_OPACITY_MAX) return DEFAULT_BRUSH_OPACITY;
    return num;
  }

  function cleanPoints(raw) {
    const out = [];
    if (!raw || !raw.length) return out;
    for (let i = 0; i < raw.length; i += 1) {
      const pt = raw[i];
      if (!pt || pt.length < 2) continue;
      const x = Number(pt[0]);
      const y = Number(pt[1]);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      const p = pt.length > 2 ? Number(pt[2]) : NaN;
      out.push(Number.isFinite(p) ? [x, y, Math.max(0.05, Math.min(1, p))] : [x, y]);
    }
    return out;
  }

  // Old strokes (and programmatic strokes without timing) have no pressure.
  // Give them a natural loaded start that eases into the body pressure.
  function withPressure(pts) {
    const n = pts.length;
    let missing = false;
    for (let i = 0; i < n; i += 1) {
      if (pts[i].length < 3) {
        missing = true;
        break;
      }
    }
    if (!missing) return pts;
    return pts.map((pt, i) => {
      if (pt.length >= 3) return pt;
      const t = n > 1 ? i / (n - 1) : 0;
      const load = 0.56 + 0.27 * Math.exp(-t * 15);
      const drift = 0.035 * Math.sin(t * Math.PI * 2.1);
      return [pt[0], pt[1], Math.max(0.2, Math.min(0.95, load + drift))];
    });
  }

  /* ------------------------------------------------------------ curves */

  // Natural cubic spline through the control points (the same interpolation
  // KisCubicCurve uses).  X is clamped to the first/last point, Y to [0, 1].
  function makeCurve(points) {
    if (!points || !points.length) return null;
    const pts = points.map((p) => [Number(p[0]), Number(p[1])]).sort((a, b) => a[0] - b[0]);
    if (pts.length === 1) {
      return { xs: [pts[0][0]], ys: [pts[0][1]], ms: [0] };
    }
    const n = pts.length;
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const ms = new Array(n).fill(0);
    if (n > 2) {
      const h = new Array(n - 1);
      for (let i = 0; i < n - 1; i += 1) h[i] = Math.max(1e-9, xs[i + 1] - xs[i]);
      // Thomas algorithm for the natural cubic spline (M0 = M(n-1) = 0).
      const m = n - 2;
      const lower = new Array(m).fill(0);
      const diag = new Array(m).fill(0);
      const upper = new Array(m).fill(0);
      const rhs = new Array(m).fill(0);
      for (let i = 0; i < m; i += 1) {
        const k = i + 1;
        lower[i] = h[k - 1];
        diag[i] = 2 * (h[k - 1] + h[k]);
        upper[i] = h[k];
        rhs[i] = 6 * ((ys[k + 1] - ys[k]) / h[k] - (ys[k] - ys[k - 1]) / h[k - 1]);
      }
      for (let i = 1; i < m; i += 1) {
        const w = lower[i] / diag[i - 1];
        diag[i] -= w * upper[i - 1];
        rhs[i] -= w * rhs[i - 1];
      }
      const sol = new Array(m).fill(0);
      if (m > 0) {
        sol[m - 1] = rhs[m - 1] / diag[m - 1];
        for (let i = m - 2; i >= 0; i -= 1) {
          sol[i] = (rhs[i] - upper[i] * sol[i + 1]) / diag[i];
        }
      }
      for (let i = 0; i < m; i += 1) ms[i + 1] = sol[i];
    }
    return { xs, ys, ms };
  }

  function evalCurve(curve, x) {
    if (!curve) return clampNumber(x, 0, 1);
    const xs = curve.xs;
    const ys = curve.ys;
    const n = xs.length;
    if (n === 1) return clampNumber(ys[0], 0, 1);
    if (x <= xs[0]) return clampNumber(ys[0], 0, 1);
    if (x >= xs[n - 1]) return clampNumber(ys[n - 1], 0, 1);
    let i = 0;
    while (i < n - 2 && x > xs[i + 1]) i += 1;
    const h = xs[i + 1] - xs[i];
    const a = (xs[i + 1] - x) / h;
    const b = (x - xs[i]) / h;
    const ms = curve.ms;
    let y =
      a * ys[i] + b * ys[i + 1] +
      ((a * a * a - a) * ms[i] + (b * b * b - b) * ms[i + 1]) * (h * h) / 6;
    if (y < 0) y = 0;
    else if (y > 1) y = 1;
    return y;
  }

  /* -------------------------------------------------------- brush specs */

  function curveOpt(points) {
    return { checked: true, useCurve: true, value: 1, curve: makeCurve(points) };
  }
  function constOpt(value) {
    return { checked: true, useCurve: false, value: value === undefined ? 1 : value, curve: null };
  }
  function identityOpt() {
    return { checked: true, useCurve: true, value: 1, curve: null };
  }

  // All diameters are "logical Krita pixels" at the 512x512 reference
  // resolution (1 logical Krita unit = 2 reference pixels, like Kai's
  // 512 px cell backing).  baseW/baseH are the tip dimensions at 100 %.
  const BRUSH_SPECS = {
    wet_bristles_rough: {
      tip: { type: "image", asset: "chalk_round_hard", native: 80, baseAngle: 0 },
      spacing: { base: 0.05, checked: false },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: curveOpt([[0, 0.668122], [0.772152, 1]]),
      opacity: curveOpt([[0, 0.305675], [0.253871, 1]]),
      flow: null,
      scatter: { checked: true, useCurve: false, value: 0.12, curve: null, axisX: true, axisY: false },
      rotation: { checked: false },
      texture: null,
      smudge: {
        colorRate: curveOpt([[0.50623, 0], [0.723618, 0.59799], [0.772152, 1]]),
        smudgeRate: curveOpt([[0, 1], [0.485944, 0.947791], [1, 0.795181]]),
      },
      masking: null,
    },
    wet_bristles: {
      tip: { type: "image", asset: "chisel_knife", native: 90, baseAngle: 0 },
      spacing: { base: 0.03, checked: true, value: 1, curve: makeCurve([[0.0708261, 0.36214], [0.196204, 1]]) },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: { checked: false },
      opacity: curveOpt([[0, 0.201005], [0.427136, 1]]),
      flow: null,
      scatter: {
        checked: true, useCurve: true, value: 0.08,
        curve: makeCurve([[0.126483, 1], [0.340245, 0.492462]]),
        axisX: true, axisY: false,
      },
      rotation: { checked: true, follow: true },
      texture: null,
      smudge: {
        colorRate: curveOpt([[0.506329, 0], [0.632911, 0.19214], [0.759493, 1]]),
        smudgeRate: curveOpt([[0, 0.301508], [0.169362, 1]]),
      },
      masking: null,
    },
    charcoal_pencil_thin: {
      tip: { type: "gauss", asset: "charcoal_gauss", native: 6, ratio: 0.8, baseAngle: 5.39307 },
      spacing: { base: 0.2, checked: false },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: curveOpt([[0, 0.497817], [1, 1]]),
      opacity: curveOpt([[0, 0], [0.128414, 0.100402], [0.473896, 0.710843], [1, 1]]),
      flow: identityOpt(),
      scatter: null,
      rotation: { checked: false },
      texture: {
        pattern: "dotted", scale: 0.35, brightness: 0, contrast: 1, invert: true, mode: 0,
        randomOffsetX: true, randomOffsetY: true, offsetX: 58, offsetY: 87, strength: constOpt(1),
      },
      smudge: null,
      masking: {
        masterSizeCoeff: 0.5,
        opacity: curveOpt([[0.60804, 0], [0.81407, 0.40201], [0.879397, 0.753769]]),
      },
    },
    chalk_soft: {
      tip: { type: "image", asset: "oil_bristle", native: 135, baseAngle: 0 },
      spacing: { base: 0.06, checked: false },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: { checked: false },
      opacity: constOpt(1),
      flow: curveOpt([[0, 0], [0.425121, 0.266332], [0.797101, 0.98995]]),
      scatter: null,
      rotation: { checked: false },
      texture: {
        pattern: "dotted", scale: 1, brightness: 0.55, contrast: 0.6, invert: false, mode: 1,
        randomOffsetX: false, randomOffsetY: false, offsetX: 0, offsetY: 0,
        strength: curveOpt([[0, 0.427136], [0.306931, 0.467337], [0.579208, 0.688442], [0.886139, 1]]),
      },
      smudge: null,
      masking: null,
    },
    chalk_grainy: {
      tip: { type: "image", asset: "rock_pitted", native: 90, baseAngle: 0, animated: true },
      spacing: { base: 0.12, checked: true, value: 1, curve: makeCurve([[0.658228, 1], [0.892405, 0.502184]]) },
      autoSpacing: false, autoCoeff: 1, isotropic: true,
      size: { checked: false },
      opacity: curveOpt([[0, 0], [0.25, 0.1], [0.75, 0.9], [1, 1]]),
      flow: constOpt(1),
      scatter: null,
      rotation: { checked: true, follow: true },
      texture: null,
      smudge: null,
      masking: null,
    },
    dry_textured_creases: {
      tip: { type: "image", asset: "abominable_snowman", native: 110, baseAngle: 0 },
      spacing: { base: 0.07, checked: false },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: { checked: false },
      opacity: curveOpt([[0, 0], [0.533919, 0.643719], [1, 1]]),
      flow: constOpt(1),
      scatter: null,
      rotation: { checked: true, follow: true },
      texture: {
        pattern: "tex9", scale: 1.5, brightness: 0.18, contrast: 1.3, invert: false, mode: 1,
        randomOffsetX: false, randomOffsetY: false, offsetX: 0, offsetY: 0,
        strength: curveOpt([[0, 0], [0.443629, 0.331658], [0.732673, 0.98995]]),
      },
      smudge: null,
      masking: null,
    },
    dry_brushing: {
      tip: { type: "image", asset: "random_particles", native: 70, baseAngle: 0 },
      spacing: { base: 0.1, checked: false },
      autoSpacing: true, autoCoeff: 0.16, isotropic: false,
      size: { checked: false },
      opacity: curveOpt([[0, 0], [0.316063, 0.200873], [0.761658, 1]]),
      flow: constOpt(1),
      scatter: null,
      rotation: { checked: false },
      texture: {
        pattern: "paper", scale: 1, brightness: 0, contrast: 1, invert: false, mode: 1,
        randomOffsetX: false, randomOffsetY: false, offsetX: 0, offsetY: 0,
        strength: identityOpt(),
      },
      smudge: null,
      masking: null,
    },
    bristles_5_flat: {
      tip: { type: "image", asset: "rake_flat", native: 67.5, baseAngle: 1.5708 },
      spacing: { base: 0.06, checked: false },
      autoSpacing: false, autoCoeff: 1, isotropic: false,
      size: { checked: false },
      opacity: curveOpt([[0, 0], [0.445596, 0.113537], [1, 1]]),
      flow: constOpt(1),
      scatter: null,
      rotation: { checked: false },
      texture: null,
      smudge: null,
      masking: null,
    },
    bristles_4_glaze: {
      tip: { type: "image", asset: "random_particles", native: 70, baseAngle: 0 },
      spacing: { base: 0.1, checked: false },
      autoSpacing: true, autoCoeff: 0.13, isotropic: false,
      size: { checked: false },
      opacity: curveOpt([[0, 0], [0.321844, 0.111737], [0.839196, 1]]),
      flow: constOpt(1),
      scatter: null,
      rotation: { checked: false },
      texture: null,
      smudge: null,
      masking: null,
    },
  };

  function optionValue(opt, pressure) {
    if (!opt || !opt.checked) return 1;
    const base = opt.value === undefined || opt.value === null ? 1 : opt.value;
    if (opt.useCurve === false) return base;
    return base * evalCurve(opt.curve, pressure);
  }

  /* --------------------------------------------------------- random */

  // Small deterministic PRNG (mulberry32).  Seed is derived from the cell,
  // stroke index and start point by the caller, so a live stroke and a
  // rebuild after undo/resize produce identical dabs.
  function makeRng(seed) {
    let a = seed >>> 0;
    return function next() {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // The seed depends only on the cell, the stroke index and the first
  // point, so the incrementally drawn live stroke and the deterministic
  // replay of the stored stroke (after pointerup, undo, resize) use the
  // very same sequence of random dabs.  It never depends on pointermove
  // batching, timing or the final point count.
  function seedForStroke(cellIndex, strokeIndex, points) {
    let h = 2166136261 >>> 0;
    const mix = (v) => {
      h ^= (v >>> 0);
      h = Math.imul(h, 16777619) >>> 0;
    };
    mix((Number(cellIndex) || 0) + 1);
    mix(((Number(strokeIndex) || 0) + 1) * 2654435761);
    if (points && points.length) {
      const first = points[0];
      mix(Math.round(Number(first[0]) * 16));
      mix(Math.round(Number(first[1]) * 16));
      mix(Math.round(Number(first[2] !== undefined ? first[2] : 0.5) * 1000));
    }
    return h >>> 0;
  }

  /* ---------------------------------------------------------- assets */

  const ASSET_ROOT = "/static/brushes/";
  const TIP_FILES = {
    chalk_round_hard: { url: "tips/chalk_round_hard.png", w: 300, h: 300 },
    chisel_knife: { url: "tips/chisel_knife.png", w: 300, h: 300 },
    oil_bristle: { url: "tips/oil_bristle.png", w: 300, h: 300 },
    abominable_snowman: { url: "tips/abominable_snowman.png", w: 300, h: 300 },
    random_particles: { url: "tips/random_particles.png", w: 256, h: 256 },
    rake_flat: { url: "tips/rake_flat.png", w: 12, h: 27 },
  };
  const ROCK_FILE = { url: "tips/rock_pitted.png", frameW: 300, frameH: 300, frames: 7 };
  const PATTERN_FILES = {
    dotted: { url: "patterns/dotted.png", w: 512, h: 512 },
    tex9: { url: "patterns/tex9.png", w: 500, h: 500 },
    paper: { url: "patterns/paper.png", w: 280, h: 280 },
  };

  const assets = {
    loaded: false,
    tips: {},
    patterns: {},
    textures: {},
  };

  // Padded image pyramid: border of zeroes lets bilinear sampling run without
  // per-pixel bounds checks.  level.data[(y + 1) * stride + (x + 1)] = value.
  function buildPyramid(raw, w, h) {
    const levels = [];
    let cw = w;
    let ch = h;
    let cur = raw;
    for (;;) {
      const stride = cw + 2;
      const padded = new Uint8Array((ch + 2) * stride);
      for (let y = 0; y < ch; y += 1) {
        padded.set(cur.subarray(y * cw, (y + 1) * cw), (y + 1) * stride + 1);
      }
      levels.push({ w: cw, h: ch, stride, data: padded });
      if (Math.max(cw, ch) <= 24) break;
      const nw = Math.max(1, Math.floor(cw / 2));
      const nh = Math.max(1, Math.floor(ch / 2));
      const next = new Uint8Array(nw * nh);
      for (let y = 0; y < nh; y += 1) {
        const y0 = Math.min(ch - 1, y * 2);
        const y1 = Math.min(ch - 1, y * 2 + 1);
        for (let x = 0; x < nw; x += 1) {
          const x0 = Math.min(cw - 1, x * 2);
          const x1 = Math.min(cw - 1, x * 2 + 1);
          const sum = cur[y0 * cw + x0] + cur[y0 * cw + x1] + cur[y1 * cw + x0] + cur[y1 * cw + x1];
          next[y * nw + x] = (sum + 2) >> 2;
        }
      }
      cw = nw;
      ch = nh;
      cur = next;
    }
    return levels;
  }

  function makeImageTip(frames, frameW, frameH, native) {
    const unit = native / Math.max(frameW, frameH);
    return {
      kind: "image",
      native,
      baseAngle: 0,
      baseW: frameW * unit,
      baseH: frameH * unit,
      frames: frames.map((raw) => ({ levels: buildPyramid(raw, frameW, frameH) })),
    };
  }

  function makeGaussTip(native, ratio) {
    return {
      kind: "gauss",
      native,
      baseAngle: 0,
      baseW: native,
      baseH: native * ratio,
      frames: null,
    };
  }

  function fallbackDisc(w, h, power) {
    const out = new Uint8Array(w * h);
    const cx = (w - 1) / 2;
    const cy = (h - 1) / 2;
    for (let y = 0; y < h; y += 1) {
      for (let x = 0; x < w; x += 1) {
        const dx = (x - cx) / (w / 2);
        const dy = (y - cy) / (h / 2);
        const r = Math.sqrt(dx * dx + dy * dy);
        if (r < 1) {
          const t = 1 - r;
          const v = power > 1 ? Math.pow(t, power) : t * t * (3 - 2 * t);
          out[y * w + x] = Math.round(255 * v);
        }
      }
    }
    return out;
  }

  function fallbackParticles(w, h) {
    const out = new Uint8Array(w * h);
    const rng = makeRng(0x51f15e);
    for (let i = 0; i < 220; i += 1) {
      const cx = rng() * w;
      const cy = rng() * h;
      const rx = 1 + rng() * (w / 38);
      const ry = 1 + rng() * (h / 38);
      const value = 120 + Math.floor(rng() * 135);
      const x0 = Math.max(0, Math.floor(cx - rx));
      const x1 = Math.min(w - 1, Math.ceil(cx + rx));
      const y0 = Math.max(0, Math.floor(cy - ry));
      const y1 = Math.min(h - 1, Math.ceil(cy + ry));
      for (let y = y0; y <= y1; y += 1) {
        for (let x = x0; x <= x1; x += 1) {
          const dx = (x - cx) / rx;
          const dy = (y - cy) / ry;
          const d = dx * dx + dy * dy;
          if (d < 1) {
            const v = Math.round(value * (1 - d));
            const k = y * w + x;
            if (v > out[k]) out[k] = v;
          }
        }
      }
    }
    return out;
  }

  function fallbackPattern(w, h) {
    const out = new Uint8Array(w * h);
    let seed = 0x1234567;
    for (let i = 0; i < out.length; i += 1) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      out[i] = 96 + ((seed >>> 24) % 128);
    }
    return out;
  }

  // Install simple procedural stand-ins first so the engine is usable even
  // before the PNGs finish loading (or if an asset request fails).
  function installFallbackAssets() {
    assets.tips.chalk_round_hard = makeImageTip([fallbackDisc(300, 300, 2)], 300, 300, 80);
    assets.tips.chisel_knife = makeImageTip([fallbackDisc(300, 300, 2)], 300, 300, 90);
    assets.tips.oil_bristle = makeImageTip([fallbackDisc(300, 300, 2)], 300, 300, 135);
    assets.tips.abominable_snowman = makeImageTip([fallbackDisc(300, 300, 2)], 300, 300, 110);
    assets.tips.random_particles = makeImageTip([fallbackParticles(256, 256)], 256, 256, 70);
    assets.tips.rake_flat = makeImageTip([fallbackDisc(12, 27, 2)], 12, 27, 67.5);
    const rockFrames = [];
    for (let i = 0; i < 7; i += 1) rockFrames.push(fallbackParticles(300, 300));
    assets.tips.rock_pitted = makeImageTip(rockFrames, 300, 300, 90);
    assets.tips.charcoal_gauss = makeGaussTip(6, 0.8);

    const nameToFile = {
      dotted: PATTERN_FILES.dotted,
      tex9: PATTERN_FILES.tex9,
      paper: PATTERN_FILES.paper,
    };
    Object.keys(nameToFile).forEach((name) => {
      const f = nameToFile[name];
      assets.patterns[name] = { w: f.w, h: f.h, data: fallbackPattern(f.w, f.h) };
    });
    rebuildTextureCache();
  }

  // Pattern variables are pre-scaled and pre-processed with the preset's
  // brightness / contrast / invert settings (Krita's KisTextureMaskInfo).
  function rebuildTextureCache() {
    const keyToSpec = {
      dotted: [
        { key: "charcoal_pencil_thin", spec: BRUSH_SPECS.charcoal_pencil_thin.texture },
        { key: "chalk_soft", spec: BRUSH_SPECS.chalk_soft.texture },
      ],
      tex9: [{ key: "dry_textured_creases", spec: BRUSH_SPECS.dry_textured_creases.texture }],
      paper: [{ key: "dry_brushing", spec: BRUSH_SPECS.dry_brushing.texture }],
    };
    Object.keys(keyToSpec).forEach((patternName) => {
      const pattern = assets.patterns[patternName];
      if (!pattern) return;
      keyToSpec[patternName].forEach((item) => {
        const spec = item.spec;
        const scale = spec.scale || 1;
        const sw = Math.max(2, Math.round(pattern.w * scale));
        const sh = Math.max(2, Math.round(pattern.h * scale));
        const data = new Uint8Array(sw * sh);
        const pw = pattern.w;
        const ph = pattern.h;
        const src = pattern.data;
        for (let y = 0; y < sh; y += 1) {
          const sy = clampNumber((y + 0.5) / scale - 0.5, 0, ph - 1);
          const y0 = Math.floor(sy);
          const y1 = Math.min(ph - 1, y0 + 1);
          const fy = sy - y0;
          for (let x = 0; x < sw; x += 1) {
            const sx = clampNumber((x + 0.5) / scale - 0.5, 0, pw - 1);
            const x0 = Math.floor(sx);
            const x1 = Math.min(pw - 1, x0 + 1);
            const fx = sx - x0;
            const top = src[y0 * pw + x0] + (src[y0 * pw + x1] - src[y0 * pw + x0]) * fx;
            const bot = src[y1 * pw + x0] + (src[y1 * pw + x1] - src[y1 * pw + x0]) * fx;
            const gray = (top + (bot - top) * fy) / 255;
            let m = gray - spec.brightness;
            m = (m - 0.5) * spec.contrast + 0.5;
            if (m < 0) m = 0;
            else if (m > 1) m = 1;
            if (spec.invert) m = 1 - m;
            if (m < 0) m = 0;
            else if (m > 1) m = 1;
            data[y * sw + x] = Math.round(m * 255);
          }
        }
        assets.textures[item.key] = { w: sw, h: sh, data, mode: spec.mode };
      });
    });
  }

  function loadGrayImage(url) {
    return new Promise((resolve) => {
      if (typeof Image === "undefined") {
        resolve(null);
        return;
      }
      const img = new Image();
      img.onload = () => {
        try {
          const w = img.naturalWidth || img.width;
          const h = img.naturalHeight || img.height;
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d", { willReadFrequently: true });
          ctx.drawImage(img, 0, 0);
          const rgba = ctx.getImageData(0, 0, w, h).data;
          const out = new Uint8Array(w * h);
          for (let i = 0, p = 0; i < out.length; i += 1, p += 4) out[i] = rgba[p];
          resolve({ w, h, data: out });
        } catch (err) {
          resolve(null);
        }
      };
      img.onerror = () => resolve(null);
      img.src = ASSET_ROOT + url;
    });
  }

  let resolveReady = null;
  const ready = new Promise((resolve) => {
    resolveReady = resolve;
  });

  function loadRealAssets() {
    const jobs = [];
    Object.keys(TIP_FILES).forEach((name) => {
      const def = TIP_FILES[name];
      const native = {
        chalk_round_hard: 80,
        chisel_knife: 90,
        oil_bristle: 135,
        abominable_snowman: 110,
        random_particles: 70,
        rake_flat: 67.5,
      }[name];
      jobs.push(
        loadGrayImage(def.url).then((img) => {
          if (!img) return;
          assets.tips[name] = makeImageTip([img.data], img.w, img.h, native);
        })
      );
    });
    jobs.push(
      loadGrayImage(ROCK_FILE.url).then((img) => {
        if (!img) return;
        const fw = ROCK_FILE.frameW;
        const fh = ROCK_FILE.frameH;
        const frames = [];
        const count = Math.max(1, Math.floor(img.w / fw));
        for (let fi = 0; fi < count; fi += 1) {
          const frame = new Uint8Array(fw * fh);
          for (let y = 0; y < fh; y += 1) {
            const row = img.data.subarray(y * img.w + fi * fw, y * img.w + (fi + 1) * fw);
            frame.set(row, y * fw);
          }
          frames.push(frame);
        }
        assets.tips.rock_pitted = makeImageTip(frames, fw, fh, 90);
      })
    );
    Object.keys(PATTERN_FILES).forEach((name) => {
      const def = PATTERN_FILES[name];
      jobs.push(
        loadGrayImage(def.url).then((img) => {
          if (!img) return;
          assets.patterns[name] = { w: img.w, h: img.h, data: img.data };
        })
      );
    });
    return Promise.all(jobs).then(() => {
      rebuildTextureCache();
      assets.loaded = true;
      if (resolveReady) resolveReady(window.KaiBrush || true);
    });
  }

  installFallbackAssets();
  loadRealAssets();

  /* ------------------------------------------------------- dab engine */

  const W = 512;
  const H = 512;
  const NPIX = W * H;

  let sharedCanvas = null;
  let sharedCtx = null;
  function getScratchCanvas() {
    if (!sharedCanvas) {
      sharedCanvas = document.createElement("canvas");
      sharedCanvas.width = W;
      sharedCanvas.height = H;
      sharedCtx = sharedCanvas.getContext("2d");
    }
    return sharedCanvas;
  }
  function getScratchCtx() {
    getScratchCanvas();
    return sharedCtx;
  }

  function makeImageData() {
    if (typeof ImageData !== "undefined") {
      try {
        return new ImageData(W, H);
      } catch (err) {
        /* fall through to context-created ImageData */
      }
    }
    const ctx = getScratchCtx();
    return ctx.createImageData(W, H);
  }

  function pickLevel(levels, target) {
    let chosen = levels[0];
    for (let i = 0; i < levels.length; i += 1) {
      const lv = levels[i];
      if (Math.max(lv.w, lv.h) >= target) chosen = lv;
      else break;
    }
    return chosen;
  }

  function charSize(tip, scale) {
    const bw = tip.baseW * scale;
    const bh = tip.baseH * scale;
    const c = Math.abs(Math.cos(tip.baseAngle || 0));
    const s = Math.abs(Math.sin(tip.baseAngle || 0));
    return {
      bw,
      bh,
      charW: bw * c + bh * s,
      charH: bw * s + bh * c,
    };
  }

  function gapForPressure(spec, tip, sizePct, pressure) {
    const sizeFactor = optionValue(spec.size, pressure);
    const scale = (sizePct / 100) * sizeFactor;
    const dims = charSize(tip, scale);
    const sp = spec.spacing || { base: 0.1, checked: false };
    let spFactor = 1;
    if (sp.checked) {
      spFactor = (sp.value === undefined || sp.value === null ? 1 : sp.value) * evalCurve(sp.curve || null, pressure);
    }
    const autoFn = (v) => (v < 1 ? v : Math.sqrt(v));
    let step;
    if (spec.isotropic) {
      const dim = Math.max(dims.charW, dims.charH);
      step = spec.autoSpacing ? spec.autoCoeff * autoFn(dim) : dim * (sp.base || 0.1) * spFactor;
    } else {
      step = spec.autoSpacing ? spec.autoCoeff * autoFn(dims.charW) : dims.charW * (sp.base || 0.1) * spFactor;
    }
    if (!Number.isFinite(step) || step < 0.15) step = 0.15;
    return step;
  }

  // A renderer owns its 512x512 alpha workspace and can be reused for every
  // stroke in one cell (begin -> addPoint* -> flushTo).  Coordinates passed
  // to addPoint are logical 256x256 cell coordinates.
  function createRenderer() {
    return new Renderer();
  }

  function Renderer() {
    this.bufMain = new Uint8Array(NPIX);
    this.bufMask = null;
    this.imageData = null;
    this.smudgeCopy = null;
    this.dirtyX0 = W;
    this.dirtyY0 = H;
    this.dirtyX1 = 0;
    this.dirtyY1 = 0;
    this.spec = null;
    this.tip = null;
    this.tex = null;
    this.styleKey = "pen";
    this.color = [236, 233, 244];
    this.sizePct = 100;
    this.opacityPct = 100;
    this.seed = 1;
    this.started = false;
  }

  Renderer.prototype.resetDirty = function resetDirty() {
    this.dirtyX0 = W;
    this.dirtyY0 = H;
    this.dirtyX1 = 0;
    this.dirtyY1 = 0;
  };

  Renderer.prototype.markDirty = function markDirty(x0, y0, x1, y1) {
    if (x0 < this.dirtyX0) this.dirtyX0 = x0;
    if (y0 < this.dirtyY0) this.dirtyY0 = y0;
    if (x1 > this.dirtyX1) this.dirtyX1 = x1;
    if (y1 > this.dirtyY1) this.dirtyY1 = y1;
  };

  Renderer.prototype.hasDirty = function hasDirty() {
    return this.dirtyX1 > this.dirtyX0 && this.dirtyY1 > this.dirtyY0;
  };

  Renderer.prototype.begin = function begin(styleKey, options) {
    const style = brushStyleByKey(styleKey);
    if (!BRUSH_SPECS[style.key]) return false;
    const opts = options || {};
    this.styleKey = style.key;
    this.spec = BRUSH_SPECS[style.key];
    this.tip = assets.tips[this.spec.tip.asset] || makeGaussTip(6, 0.8);
    this.tex = this.spec.texture ? assets.textures[style.key] || null : null;
    this.color = parseRgb(opts.color);
    this.sizePct = normalizeEngineSize(effectiveBrushSize(style.key, opts.size));
    this.opacityPct = normalizeBrushOpacity(opts.opacity);
    this.seed = (opts.seed === undefined || opts.seed === null ? 1 : Number(opts.seed)) >>> 0;
    this.bufMain.fill(0);
    if (this.spec.masking) {
      if (!this.bufMask) this.bufMask = new Uint8Array(NPIX);
      else this.bufMask.fill(0);
    }
    this.resetDirty();
    const strokeRng = makeRng(this.seed);
    this.texOffX = 0;
    this.texOffY = 0;
    if (this.spec.texture && this.tex) {
      const ts = this.spec.texture;
      if (ts.randomOffsetX) this.texOffX = Math.floor(strokeRng() * this.tex.w);
      else this.texOffX = Math.round((ts.offsetX || 0) * (ts.scale || 1));
      if (ts.randomOffsetY) this.texOffY = Math.floor(strokeRng() * this.tex.h);
      else this.texOffY = Math.round((ts.offsetY || 0) * (ts.scale || 1));
    }
    this.dabRng = makeRng((this.seed ^ 0x9e3779b9) >>> 0);
    this.started = false;
    this.lastInput = null;
    this.distToNext = 0;
    this.currentAngle = 0;
    this.lastSmudgeCenter = null;
    return true;
  };

  Renderer.prototype.addPoint = function addPoint(x, y, pressure) {
    if (!this.spec) return false;
    const lx = Number(x);
    const ly = Number(y);
    if (!Number.isFinite(lx) || !Number.isFinite(ly)) return false;
    const X = lx * 2;
    const Y = ly * 2;
    let P = Number(pressure);
    if (!Number.isFinite(P)) P = 0.6;
    P = clampNumber(P, 0.05, 1);
    if (!this.started) {
      this.started = true;
      this.lastInput = { x: X, y: Y, p: P };
      this.placeAt(X, Y, P, 0);
      this.distToNext = gapForPressure(this.spec, this.tip, this.sizePct, P);
      return true;
    }
    const prev = this.lastInput;
    const dx = X - prev.x;
    const dy = Y - prev.y;
    const L = Math.sqrt(dx * dx + dy * dy);
    if (L < 1e-4) {
      prev.p = P;
      return false;
    }
    const angle = Math.atan2(dy, dx);
    this.currentAngle = angle;
    let pos = this.distToNext;
    let count = 0;
    let placed = false;
    const limit = L + 1e-9;
    while (pos <= limit && count < 24000) {
      const t = pos / L;
      const px = prev.x + dx * t;
      const py = prev.y + dy * t;
      const pp = prev.p + (P - prev.p) * t;
      this.placeAt(px, py, pp, angle);
      pos += gapForPressure(this.spec, this.tip, this.sizePct, pp);
      count += 1;
      placed = true;
    }
    this.distToNext = pos - L;
    this.lastInput = { x: X, y: Y, p: P };
    return placed;
  };

  Renderer.prototype.placeAt = function placeAt(x, y, pressure, drawingAngle) {
    const spec = this.spec;
    const tip = this.tip;
    const sizeFactor = optionValue(spec.size, pressure);
    const scale = (this.sizePct / 100) * sizeFactor;
    const stampW = tip.baseW * scale;
    const stampH = tip.baseH * scale;
    if (stampW < 0.05 || stampH < 0.05) return;
    let cx = x;
    let cy = y;

    // Scatter (KisScatterOption::apply): the RNG is consumed for every dab
    // whenever scatter is enabled, whether or not the curve gives zero.
    const sc = spec.scatter;
    if (sc && sc.checked && (sc.axisX || sc.axisY)) {
      const sf = optionValue(sc, pressure);
      const diam = Math.max(stampW, stampH);
      let jx = 0;
      let jy = 0;
      if (sc.axisX && sc.axisY) {
        jx = (2 * this.dabRng() - 1) * diam * sf;
        jy = (2 * this.dabRng() - 1) * diam * sf;
        cx += jx;
        cy += jy;
      } else {
        const j = (2 * this.dabRng() - 1) * diam * sf;
        if (sc.axisX) {
          cx += Math.cos(drawingAngle) * j;
          cy += Math.sin(drawingAngle) * j;
        } else {
          cx += -Math.sin(drawingAngle) * j;
          cy += Math.cos(drawingAngle) * j;
        }
      }
    }

    // Random frame of an animated GIH tip (rock_pitted.gih, 7 frames).
    let frameIndex = 0;
    if (tip.frames && tip.frames.length > 1) {
      frameIndex = Math.floor(this.dabRng() * tip.frames.length);
      if (frameIndex >= tip.frames.length) frameIndex = tip.frames.length - 1;
    }

    const angle = (tip.baseAngle || 0) + (spec.rotation && spec.rotation.checked ? drawingAngle : 0);

    if (spec.smudge) {
      this.stampSmudge(cx, cy, pressure, angle, stampW, stampH, frameIndex);
      return;
    }

    const baseFactor = clampNumber(optionValue(spec.opacity, pressure) * optionValue(spec.flow, pressure), 0, 1);
    let texStrength = 0;
    if (this.tex && spec.texture) {
      texStrength = clampNumber(optionValue(spec.texture.strength, pressure), 0, 1);
    }
    if (tip.kind === "gauss") {
      this.stampGauss(cx, cy, angle, stampW, stampH, baseFactor, texStrength, this.bufMain);
    } else if (tip.frames) {
      this.stampImage(cx, cy, angle, stampW, stampH, tip.frames[frameIndex].levels, baseFactor, texStrength, this.bufMain);
    }

    // Masking brush of Charcoal Pencil Thin: a small soft circle along the
    // same path, with its own opacity curve, added via linear_dodge later.
    if (spec.masking) {
      const maskD = stampW * spec.masking.masterSizeCoeff;
      const maskFactor = clampNumber(optionValue(spec.masking.opacity, pressure), 0, 1);
      if (maskD > 0.05 && maskFactor > 0) this.stampMaskCircle(cx, cy, maskD, maskFactor);
    }
  };

  Renderer.prototype.sampleTip = null;

  Renderer.prototype.stampImage = function stampImage(cx, cy, angle, stampW, stampH, levels, baseFactor, texStrength, buf) {
    if (baseFactor <= 0) return;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const halfW = 0.5 * Math.sqrt(stampW * stampW * cos * cos + stampH * stampH * sin * sin);
    const halfH = 0.5 * Math.sqrt(stampW * stampW * sin * sin + stampH * stampH * cos * cos);
    const x0 = Math.max(0, Math.floor(cx - halfW));
    const y0 = Math.max(0, Math.floor(cy - halfH));
    const x1 = Math.min(W, Math.ceil(cx + halfW));
    const y1 = Math.min(H, Math.ceil(cy + halfH));
    if (x1 <= x0 || y1 <= y0) return;
    this.markDirty(x0, y0, x1, y1);

    const level = pickLevel(levels, Math.max(stampW, stampH));
    const tw = level.w;
    const th = level.h;
    const stride = level.stride;
    const tipData = level.data;
    const kx = tw / stampW;
    const ky = th / stampH;

    const dx0 = x0 + 0.5 - cx;
    const dy0 = y0 + 0.5 - cy;
    const lx0 = cos * dx0 + sin * dy0;
    const ly0 = -sin * dx0 + cos * dy0;
    let gxRow = lx0 * kx + (tw + 1) / 2;
    let gyRow = ly0 * ky + (th + 1) / 2;
    const rowGx = sin * kx;
    const rowGy = cos * ky;
    const colGx = cos * kx;
    const colGy = -sin * ky;
    const gxMax = tw + 1;
    const gyMax = th + 1;

    const tex = this.tex;
    const useTex = !!(tex && this.styleKey && this.spec.texture);
    let texW = 0;
    let texH = 0;
    let texData = null;
    let texMode = 0;
    let texRow = 0;
    let texXStart = 0;
    if (useTex) {
      texW = tex.w;
      texH = tex.h;
      texData = tex.data;
      texMode = tex.mode;
      texRow = ((y0 - this.texOffY) % texH + texH) % texH;
      texXStart = ((x0 - this.texOffX) % texW + texW) % texW;
    }

    const ts = texStrength;
    const oneMinusTs = 1 - ts;
    for (let y = y0; y < y1; y += 1) {
      let gx = gxRow;
      let gy = gyRow;
      let rowBase = y * W;
      let tx = texXStart;
      let tbase = texRow * texW;
      for (let x = x0; x < x1; x += 1) {
        if (gx > 0 && gx < gxMax && gy > 0 && gy < gyMax) {
          const ix = gx | 0;
          const iy = gy | 0;
          const fx = gx - ix;
          const fy = gy - iy;
          const p = iy * stride + ix;
          const v0 = tipData[p] + (tipData[p + 1] - tipData[p]) * fx;
          const v1 = tipData[p + stride] + (tipData[p + stride + 1] - tipData[p + stride]) * fx;
          const a0 = (v0 + (v1 - v0) * fy) * (1 / 255) * baseFactor;
          if (a0 > 0.0005) {
            let a = a0;
            if (useTex) {
              const t = texData[tbase + tx] * (1 / 255);
              if (texMode === 1) {
                a -= t * ts;
                if (a <= 0) a = 0;
              } else {
                a *= oneMinusTs + ts * t;
              }
            }
            if (a > 0) {
              if (a > 1) a = 1;
              const idx = rowBase + x;
              const da = buf[idx];
              buf[idx] = (a * 255 + da * (1 - a) + 0.5) | 0;
            }
          }
        }
        gx += colGx;
        gy += colGy;
        if (useTex) {
          tx += 1;
          if (tx === texW) tx = 0;
        }
      }
      gxRow += rowGx;
      gyRow += rowGy;
      if (useTex) {
        texRow += 1;
        if (texRow === texH) texRow = 0;
      }
    }
  };

  // Analytic soft gaussian ellipse for the Charcoal Pencil Thin auto brush
  // (circle diameter 6, ratio 0.8, hfade/vfade 0.5, angle 5.39307).
  Renderer.prototype.stampGauss = function stampGauss(cx, cy, angle, stampW, stampH, baseFactor, texStrength, buf) {
    if (baseFactor <= 0) return;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const halfW = 0.5 * Math.sqrt(stampW * stampW * cos * cos + stampH * stampH * sin * sin) + 0.5;
    const halfH = 0.5 * Math.sqrt(stampW * stampW * sin * sin + stampH * stampH * cos * cos) + 0.5;
    const x0 = Math.max(0, Math.floor(cx - halfW));
    const y0 = Math.max(0, Math.floor(cy - halfH));
    const x1 = Math.min(W, Math.ceil(cx + halfW));
    const y1 = Math.min(H, Math.ceil(cy + halfH));
    if (x1 <= x0 || y1 <= y0) return;
    this.markDirty(x0, y0, x1, y1);

    const invHw = 2 / stampW;
    const invHh = 2 / stampH;
    const tex = this.tex;
    const useTex = !!(tex && this.spec.texture);
    let texW = 0;
    let texH = 0;
    let texData = null;
    let texMode = 0;
    let texRow = 0;
    let texXStart = 0;
    if (useTex) {
      texW = tex.w;
      texH = tex.h;
      texData = tex.data;
      texMode = tex.mode;
      texRow = ((y0 - this.texOffY) % texH + texH) % texH;
      texXStart = ((x0 - this.texOffX) % texW + texW) % texW;
    }
    const ts = texStrength;
    const oneMinusTs = 1 - ts;
    for (let y = y0; y < y1; y += 1) {
      const dy = y + 0.5 - cy;
      let tx = texXStart;
      const tbase = texRow * texW;
      for (let x = x0; x < x1; x += 1) {
        const dx = x + 0.5 - cx;
        const lx = (cos * dx + sin * dy) * invHw;
        const ly = (-sin * dx + cos * dy) * invHh;
        const r2 = lx * lx + ly * ly;
        if (r2 < 1) {
          const u = 1 - Math.sqrt(r2);
          let a = u * u * (3 - 2 * u) * baseFactor;
          if (useTex) {
            const t = texData[tbase + tx] * (1 / 255);
            if (texMode === 1) {
              a -= t * ts;
              if (a <= 0) a = 0;
            } else {
              a *= oneMinusTs + ts * t;
            }
          }
          if (a > 0) {
            if (a > 1) a = 1;
            const idx = y * W + x;
            const da = buf[idx];
            buf[idx] = (a * 255 + da * (1 - a) + 0.5) | 0;
          }
        }
        if (useTex) {
          tx += 1;
          if (tx === texW) tx = 0;
        }
      }
      if (useTex) {
        texRow += 1;
        if (texRow === texH) texRow = 0;
      }
    }
  };

  Renderer.prototype.stampMaskCircle = function stampMaskCircle(cx, cy, diameter, baseFactor) {
    const r = diameter / 2;
    if (r <= 0.05) return;
    const x0 = Math.max(0, Math.floor(cx - r));
    const y0 = Math.max(0, Math.floor(cy - r));
    const x1 = Math.min(W, Math.ceil(cx + r));
    const y1 = Math.min(H, Math.ceil(cy + r));
    if (x1 <= x0 || y1 <= y0) return;
    this.markDirty(x0, y0, x1, y1);
    const buf = this.bufMask;
    const invR = 1 / r;
    for (let y = y0; y < y1; y += 1) {
      const dy = (y + 0.5 - cy) * invR;
      for (let x = x0; x < x1; x += 1) {
        const dx = (x + 0.5 - cx) * invR;
        const rr = Math.sqrt(dx * dx + dy * dy);
        if (rr >= 1) continue;
        let a;
        if (rr <= 0.5) {
          a = 1;
        } else {
          const t = (1 - rr) / 0.5;
          a = t * t * (3 - 2 * t);
        }
        a *= baseFactor;
        if (a <= 0) continue;
        if (a > 1) a = 1;
        const idx = y * W + x;
        const da = buf[idx];
        buf[idx] = (a * 255 + da * (1 - a) + 0.5) | 0;
      }
    }
  };

  // Krita color smudge (Wet Bristles / Wet Bristles Rough) approximated on
  // the single-colour alpha buffer.  The first dab only records its center;
  // every next dab smears paint from the previous position, lays fresh
  // color in with colorRate^2 * opacity and masks the result with the tip.
  Renderer.prototype.stampSmudge = function stampSmudge(cx, cy, pressure, angle, stampW, stampH, frameIndex) {
    const spec = this.spec;
    const prev = this.lastSmudgeCenter;
    this.lastSmudgeCenter = { x: cx, y: cy };
    const localOpacity = clampNumber(optionValue(spec.opacity, pressure), 0, 1);
    const colorRate = clampNumber(optionValue(spec.smudge.colorRate, pressure), 0, 1);
    const smudgeRate = clampNumber(optionValue(spec.smudge.smudgeRate, pressure), 0, 1);
    if (!prev) return;
    const colorOp = clampNumber(colorRate * colorRate * localOpacity, 0, 1);
    const smearOp = clampNumber(smudgeRate * localOpacity, 0, 1);
    if (colorOp <= 0 && smearOp <= 0) return;

    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    const halfW = 0.5 * Math.sqrt(stampW * stampW * cos * cos + stampH * stampH * sin * sin);
    const halfH = 0.5 * Math.sqrt(stampW * stampW * sin * sin + stampH * stampH * cos * cos);
    const x0 = Math.max(0, Math.floor(cx - halfW));
    const y0 = Math.max(0, Math.floor(cy - halfH));
    const x1 = Math.min(W, Math.ceil(cx + halfW));
    const y1 = Math.min(H, Math.ceil(cy + halfH));
    if (x1 <= x0 || y1 <= y0) return;
    this.markDirty(x0, y0, x1, y1);

    const bw = x1 - x0;
    const bh = y1 - y0;
    const buf = this.bufMain;
    const copy = this.smudgeCopy || (this.smudgeCopy = new Uint8Array(NPIX));
    const shx = Math.round(prev.x - cx);
    const shy = Math.round(prev.y - cy);
    const area = bw * bh;
    copy.fill(0, 0, area);
    if (shx !== 0 || shy !== 0) {
      for (let y = y0; y < y1; y += 1) {
        const sy = y + shy;
        if (sy < 0 || sy >= H) continue;
        const dstRow = (y - y0) * bw;
        for (let x = x0; x < x1; x += 1) {
          const sx = x + shx;
          if (sx >= 0 && sx < W) copy[dstRow + (x - x0)] = buf[sy * W + sx];
        }
      }
    }

    const tip = this.tip;
    const level = pickLevel(tip.frames[frameIndex].levels, Math.max(stampW, stampH));
    const tw = level.w;
    const th = level.h;
    const stride = level.stride;
    const tipData = level.data;
    const kx = tw / stampW;
    const ky = th / stampH;
    const dx0 = x0 + 0.5 - cx;
    const dy0 = y0 + 0.5 - cy;
    const lx0 = cos * dx0 + sin * dy0;
    const ly0 = -sin * dx0 + cos * dy0;
    let gxRow = lx0 * kx + (tw + 1) / 2;
    let gyRow = ly0 * ky + (th + 1) / 2;
    const rowGx = sin * kx;
    const rowGy = cos * ky;
    const colGx = cos * kx;
    const colGy = -sin * ky;
    const gxMax = tw + 1;
    const gyMax = th + 1;
    const inv255 = 1 / 255;

    for (let y = y0; y < y1; y += 1) {
      let gx = gxRow;
      let gy = gyRow;
      const rowBase = y * W;
      const copyRow = (y - y0) * bw;
      for (let x = x0; x < x1; x += 1) {
        if (gx > 0 && gx < gxMax && gy > 0 && gy < gyMax) {
          const ix = gx | 0;
          const iy = gy | 0;
          const fx = gx - ix;
          const fy = gy - iy;
          const p = iy * stride + ix;
          const v0 = tipData[p] + (tipData[p + 1] - tipData[p]) * fx;
          const v1 = tipData[p + stride] + (tipData[p + stride + 1] - tipData[p + stride]) * fx;
          const mask = (v0 + (v1 - v0) * fy) * inv255;
          if (mask > 0.0005) {
            const idx = rowBase + x;
            const dst = buf[idx] * inv255;
            let cur = dst;
            if (smearOp > 0) {
              const sm = copy[copyRow + (x - x0)] * inv255;
              if (sm > 0) {
                const a = sm * smearOp;
                cur = a + cur * (1 - a);
              }
            }
            if (colorOp > 0) cur = colorOp + cur * (1 - colorOp);
            const dabA = cur * mask;
            if (dabA > 0) {
              buf[idx] = (dabA * 255 + buf[idx] * (1 - dabA) + 0.5) | 0;
            }
          }
        }
        gx += colGx;
        gy += colGy;
      }
      gxRow += rowGx;
      gyRow += rowGy;
    }
  };

  Renderer.prototype.syncImageData = function syncImageData(x0, y0, x1, y1) {
    if (!this.imageData) this.imageData = makeImageData();
    const out = this.imageData.data;
    const r = this.color[0];
    const g = this.color[1];
    const b = this.color[2];
    const main = this.bufMain;
    const mask = this.spec.masking ? this.bufMask : null;
    for (let y = y0; y < y1; y += 1) {
      let idx = y * W + x0;
      let o = idx * 4;
      for (let x = x0; x < x1; x += 1, idx += 1, o += 4) {
        let a = main[idx];
        if (mask) {
          if (a > 0) {
            a += mask[idx];
            if (a > 255) a = 255;
          } else {
            a = 0;
          }
        }
        out[o] = r;
        out[o + 1] = g;
        out[o + 2] = b;
        out[o + 3] = a;
      }
    }
  };

  // Writes only the changed rectangle into a 512x512 canvas context.
  Renderer.prototype.flushTo = function flushTo(ctx) {
    if (!ctx || !this.hasDirty()) return false;
    const x0 = this.dirtyX0;
    const y0 = this.dirtyY0;
    const x1 = this.dirtyX1;
    const y1 = this.dirtyY1;
    this.syncImageData(x0, y0, x1, y1);
    ctx.putImageData(this.imageData, 0, 0, x0, y0, x1 - x0, y1 - y0);
    this.resetDirty();
    return true;
  };

  // Renders a complete list of points and composites the stroke onto a
  // logical-space context with the given layer opacity (used by Settings
  // previews, tests and the public drawBrushStroke helper).
  function paintDabStroke(ctx, styleKey, pts, color, sizePct, opacityPct, seed) {
    const renderer = getSharedRenderer();
    if (!renderer.begin(styleKey, { color, size: sizePct, opacity: opacityPct, seed })) return false;
    const ptsP = withPressure(pts);
    for (let i = 0; i < ptsP.length; i += 1) {
      renderer.addPoint(ptsP[i][0], ptsP[i][1], ptsP[i][2]);
    }
    if (!renderer.hasDirty()) return true;
    const scratch = getScratchCtx();
    // The renderer keeps its own ImageData; flushTo only writes dirty rects,
    // so clear the scratch canvas first to avoid leftovers from a previous
    // stroke when the new stroke covers a smaller area.
    scratch.clearRect(0, 0, W, H);
    renderer.flushTo(scratch);
    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = clampNumber(opacityPct / 100, 0, 1);
    ctx.drawImage(getScratchCanvas(), 0, 0, W, H, 0, 0, 256, 256);
    ctx.restore();
    return true;
  }

  let sharedRenderer = null;
  function getSharedRenderer() {
    if (!sharedRenderer) sharedRenderer = createRenderer();
    return sharedRenderer;
  }

  /* --------------------------------------------------------------- pen */

  function drawPenPolygon(ctx, outline) {
    if (!outline || outline.length < 2) return;
    ctx.beginPath();
    ctx.moveTo(outline[0][0], outline[0][1]);
    for (let i = 1; i < outline.length; i += 1) ctx.lineTo(outline[i][0], outline[i][1]);
    ctx.closePath();
    ctx.fill();
  }

  function traceSmooth(ctx, pts) {
    if (!pts.length) return;
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    if (pts.length === 2) {
      ctx.lineTo(pts[1][0], pts[1][1]);
      return;
    }
    for (let i = 1; i < pts.length - 1; i += 1) {
      const mx = (pts[i][0] + pts[i + 1][0]) / 2;
      const my = (pts[i][1] + pts[i + 1][1]) / 2;
      ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
    }
    const last = pts[pts.length - 1];
    ctx.lineTo(last[0], last[1]);
  }

  // perfect-freehand options. "size" is the full stroke width in cell units
  // at 100 % size; the optional third point coordinate is pressure (0..1).
  const PEN_SPEC = {
    size: 5.2,
    thinning: 0.34,
    smoothing: 0.66,
    streamline: 0.56,
    simulatePressure: false,
    last: true,
    start: { taper: 2.5, cap: true },
    end: { taper: 10, cap: true },
  };

  function drawPenStroke(ctx, pts, color, sizePct, opacityPct) {
    const width = PEN_SPEC.size * (sizePct / 100);
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.globalAlpha = clampNumber(opacityPct / 100, 0, 1);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (PF && typeof PF.getStroke === "function") {
      const spec = Object.assign({}, PEN_SPEC, { size: width });
      drawPenPolygon(ctx, PF.getStroke(withPressure(pts), spec));
      return;
    }
    // Ultra-defensive fallback (the vendor script is always bundled).
    ctx.lineWidth = width;
    traceSmooth(ctx, pts);
    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0][0], pts[0][1], width / 2, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.stroke();
    }
  }

  function drawBrushStroke(ctx, rawPts, styleKey, colorValue, options) {
    const pts = cleanPoints(rawPts);
    if (!pts.length) return;
    const style = brushStyleByKey(styleKey);
    const color = brushColorByKey(colorValue).hex;
    const opts = options || {};
    const sizePct = normalizeBrushSize(opts.size);
    const opacityPct = normalizeBrushOpacity(opts.opacity);
    if (style.key === "pen") {
      ctx.save();
      ctx.globalCompositeOperation = "source-over";
      drawPenStroke(ctx, pts, color, effectiveBrushSize(style.key, sizePct), opacityPct);
      ctx.restore();
      return;
    }
    const seed = opts.seed === undefined || opts.seed === null
      ? seedForStroke(opts.cellIndex || 0, opts.strokeIndex || 0, pts)
      : opts.seed;
    paintDabStroke(ctx, style.key, pts, color, sizePct, opacityPct, seed);
  }

  // Gentle pressure profile shared by both preview strokes: a slightly
  // loaded start that eases into a steady middle and end.  It stays in the
  // upper range of every brush pressure curve (so chalk/charcoal/dry brushes
  // show their textures, not a thin tail) and keeps the smudge-based wet
  // brushes in their stable full-colour range.
  function previewPressure(t) {
    const load = 0.8 + 0.08 * Math.exp(-t * 6) - 0.04 * t;
    const drift = 0.025 * Math.sin(t * Math.PI * 3.2 - 0.4);
    return Math.max(0.25, Math.min(0.95, load + drift));
  }

  // A smooth wave used by the Settings pen preview (240 x 72 logical space),
  // centred vertically with a loaded start and gentle pressure variation.
  // At the maximum 400 % thickness the pen is 26 logical units wide, so the
  // wave keeps >10 logical units of clearance to the top and bottom edges.
  function previewStrokePoints() {
    const pts = [];
    for (let i = 0; i <= 72; i += 1) {
      const t = i / 72;
      const x = 16 + t * 208;
      const y = 36 + Math.sin(t * Math.PI * 1.55 - 0.45) * 13;
      pts.push([x, y, previewPressure(t)]);
    }
    return pts;
  }

  // Layout for the Settings preview canvas: returns the context transform
  // and stroke points for the chosen brush and size.  The pen keeps the
  // 240 x 72 logical preview space; dab brushes are drawn in the engine's
  // 256 x 256 space and auto-fitted so the whole stroke (including the
  // widest 400 % footprint) stays inside the strip.  The dab path ends are
  // inset by the estimated dab radius because the 512 px engine buffer
  // clips stamps at its 256-logical border.
  function previewLayout(styleKey, size, canvasW, canvasH) {
    const style = brushStyleByKey(styleKey);
    const width = Number(canvasW) || 480;
    const height = Number(canvasH) || 144;
    if (style.key === "pen") {
      return {
        mode: "pen",
        a: width / 240,
        d: height / 72,
        tx: 0,
        ty: 0,
        points: previewStrokePoints(),
      };
    }
    const spec = BRUSH_SPECS[style.key] || BRUSH_SPECS.wet_bristles;
    const tip = assets.tips[spec.tip.asset];
    let nativeLogical = spec.tip.type === "gauss" ? spec.tip.native / 2 : 35;
    if (tip) nativeLogical = Math.max(tip.baseW, tip.baseH) / 2;
    const sizePct = effectiveBrushSize(style.key, size);
    // Upper bound of the dab footprint radius in the 256-logical engine
    // space (pressure size curves only shrink it; 1.12 covers scatter and
    // soft texture fringes).
    const radius = Math.max(0.5, nativeLogical * (sizePct / 100) * 1.12);
    // At zoom 1 one logical unit maps to width / 256 pixels, matching the
    // 512 px engine buffer rendered into the 480 px preview canvas (1:1).
    const base = width / 256;
    const pad = Math.max(4, Math.min(width, height) * 0.045);
    const maxRadiusPx = height / 2 - pad;
    const fullRadiusPx = radius * base;
    const idealWavePx = height * 0.15;
    const minWavePx = Math.max(4, height * 0.04);
    let wavePx = idealWavePx;
    let pxPerLogical = base;
    if (fullRadiusPx + wavePx > maxRadiusPx) {
      const room = maxRadiusPx - fullRadiusPx;
      if (room >= minWavePx) {
        wavePx = room;
      } else {
        // Very thick brushes: keep a minimal wave and zoom out instead.
        wavePx = minWavePx;
        pxPerLogical = base * Math.max(0.05, (maxRadiusPx - wavePx) / fullRadiusPx);
      }
    }
    const padLogical = 1.5;
    const x0 = radius + padLogical;
    const x1 = 256 - radius - padLogical;
    const waveLogical = wavePx / pxPerLogical;
    const points = [];
    for (let i = 0; i <= 72; i += 1) {
      const t = i / 72;
      points.push([
        x0 + t * (x1 - x0),
        128 + Math.sin(t * Math.PI * 1.55 - 0.45) * waveLogical,
        previewPressure(t),
      ]);
    }
    return {
      mode: "dab",
      a: pxPerLogical,
      d: pxPerLogical,
      tx: (width - 256 * pxPerLogical) / 2,
      ty: height / 2 - 128 * pxPerLogical,
      points,
    };
  }

  window.KaiBrush = {
    WRITE_ZOOMS,
    WRITE_FULLSCREEN_SIZES,
    BRUSH_STYLES,
    DEFAULT_BRUSH_STYLE,
    BRUSH_SIZE_MIN,
    BRUSH_SIZE_MAX,
    DEFAULT_BRUSH_SIZE,
    BRUSH_OPACITY_MIN,
    BRUSH_OPACITY_MAX,
    DEFAULT_BRUSH_OPACITY,
    BRUSH_COLORS,
    DEFAULT_BRUSH_COLOR,
    LEGACY_BRUSH_COLORS,
    normalizeBrushColor,
    normalizeBrushSize,
    normalizeBrushOpacity,
    effectiveBrushSize,
    brushStyleByKey,
    brushColorByKey,
    ready,
    isReady() {
      return assets.loaded;
    },
    seedForStroke,
    createStrokeRenderer: createRenderer,
    drawBrushStroke,
    previewStrokePoints,
    previewLayout,
  };
})();
