/* Kai brush engine.
 *
 * Seven brush styles, each with its own rendering mechanism.  All coordinates
 * are in the 256 x 256 logical cell space:
 *   pen         — pressure-sensitive ink pen drawn with perfect-freehand v1.2.3
 *                 (MIT, tldraw/Excalidraw): https://github.com/steveruizok/perfect-freehand
 *   pencil      — grainy graphite: a soft smudge core plus scattered
 *                 semi-transparent grains whose density follows a paper tooth
 *   marker      — flat felt-tip marker: one constant-width translucent band
 *                 with square caps and a slightly denser core (no pressure)
 *   brush       — Chinese ink brush: pressure-driven solid body that runs dry
 *                 towards the tail and breaks into separate bristle streaks
 *                 («flying white»), plus a few stray hairs
 *   calligraphy — broad-edge nib: the swept flat nib is the Minkowski sum of
 *                 the centerline and a fixed-angle nib vector, so stroke
 *                 direction alone decides thick and thin
 *   airbrush    — soft radial mist stamps with flow variation and spatter
 *                 droplets, no hard outline at all
 *   watercolor  — overlapping translucent wash lobes with irregular outlines,
 *                 pooled pigment rims and settled granulation specks
 * Randomness is stateless and seeded from the stroke start, so repainting a
 * live stroke never makes the texture flicker.
 */
(function () {
  "use strict";

  const PF = window.PerfectFreehand;

  const WRITE_ZOOMS = [100, 125, 150, 175, 200, 225, 250, 275, 300];
  const WRITE_FULLSCREEN_SIZES = [0, 800, 1000, 1200, 1400, 1600];

  const BRUSH_STYLES = [
    { key: "pen", label: "Перо", hint: "Тонкая линия с лёгким нажимом — стиль по умолчанию" },
    { key: "pencil", label: "Карандаш", hint: "Зернистый графит: шероховатый след с крупинками" },
    { key: "marker", label: "Маркер", hint: "Фломастер: широкая полупрозрачная линия с плоским кончиком" },
    { key: "brush", label: "Кисть", hint: "Тушевая кисть: нажим, насыщенное начало и сухие штрихи на хвосте" },
    { key: "calligraphy", label: "Каллиграфия", hint: "Ширококонечное перо: тонкие и толстые штрихи в зависимости от направления" },
    { key: "airbrush", label: "Аэрограф", hint: "Мягкое распыление краски с пушистыми краями" },
    { key: "watercolor", label: "Акварель", hint: "Прозрачная заливка с неровным краем и сгущением пигмента" },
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

  function brushStyleByKey(key) {
    const wanted = String(key || "").toLowerCase();
    return BRUSH_STYLES.find((item) => item.key === wanted) || BRUSH_STYLES[0];
  }

  function brushColorByKey(key) {
    const hex = normalizeBrushColor(key);
    const preset = BRUSH_COLORS.find((item) => item.hex === hex);
    return { key: hex, hex, label: preset ? preset.label : "Свой цвет" };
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

  /* ------------------------------------------------------------ utilities */

  function clamp(value, lo, hi) {
    return value < lo ? lo : value > hi ? hi : value;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function smoothstep(edge0, edge1, x) {
    const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
    return t * t * (3 - 2 * t);
  }

  function hexToRgb(hex) {
    const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
    return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)].join(",") : "236,233,244";
  }

  // Stateless hash random: the value for (seed, a, b) never changes while the
  // same stroke is repainted, so grains and bristles stay in place.
  function mix32(value) {
    let h = value >>> 0;
    h = Math.imul(h ^ (h >>> 16), 0x7feb352d);
    h = Math.imul(h ^ (h >>> 15), 0x846ca68b);
    return (h ^ (h >>> 16)) >>> 0;
  }

  function hashInts(seed, a, b) {
    return mix32((seed ^ Math.imul(a | 0, 0x9e3779b1) ^ Math.imul(b | 0, 0x85ebca6b)) >>> 0);
  }

  function rnd(seed, a, b) {
    return hashInts(seed, a, b) / 4294967296;
  }

  function vnoise(seed, x, channel) {
    const i = Math.floor(x);
    const f = x - i;
    const u = f * f * (3 - 2 * f);
    return lerp(rnd(seed, i, channel), rnd(seed, i + 1, channel), u);
  }

  // Seeded from the first two points only: the seed is fixed as soon as the
  // stroke starts and does not change while more pointer samples arrive.
  function strokeSeed(pts, salt) {
    const a = pts[0] || [0, 0];
    const b = pts.length > 1 ? pts[1] : [0, 0];
    const h1 = hashInts(salt | 0, Math.round(a[0] * 4), Math.round(a[1] * 4));
    return hashInts(h1, Math.round(b[0] * 4), Math.round(b[1] * 4));
  }

  // Catmull-Rom resampling with step-based spacing.  Returns samples as
  // [x, y, pressure, distanceFromStart] and the total length.
  const MAX_SAMPLES = 1400;
  function resampleStroke(rawPts, step) {
    const pts = withPressure(cleanPoints(rawPts));
    const n = pts.length;
    if (n === 0) return { samples: [], length: 0 };
    if (n === 1) return { samples: [[pts[0][0], pts[0][1], pts[0][2], 0]], length: 0 };
    const out = [];
    let dist = 0;
    let px = pts[0][0];
    let py = pts[0][1];
    function push(x, y, p) {
      dist += Math.hypot(x - px, y - py);
      px = x;
      py = y;
      out.push([x, y, clamp(p, 0.05, 1), dist]);
    }
    push(pts[0][0], pts[0][1], pts[0][2]);
    for (let i = 0; i < n - 1; i += 1) {
      const p0 = pts[Math.max(0, i - 1)];
      const p1 = pts[i];
      const p2 = pts[i + 1];
      const p3 = pts[Math.min(n - 1, i + 2)];
      const segLen = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
      const steps = Math.max(1, Math.min(180, Math.ceil(segLen / step)));
      for (let j = 1; j <= steps; j += 1) {
        if (out.length >= MAX_SAMPLES) break;
        const t = j / steps;
        const t2 = t * t;
        const t3 = t2 * t;
        const x =
          0.5 *
          (2 * p1[0] +
            (-p0[0] + p2[0]) * t +
            (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
            (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3);
        const y =
          0.5 *
          (2 * p1[1] +
            (-p0[1] + p2[1]) * t +
            (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
            (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3);
        push(x, y, lerp(p1[2], p2[2], t));
      }
    }
    return { samples: out, length: dist };
  }

  function sampleFrame(samples, i) {
    const n = samples.length;
    const a = samples[Math.max(0, i - 1)];
    const b = samples[Math.min(n - 1, i + 1)];
    let dx = b[0] - a[0];
    let dy = b[1] - a[1];
    const len = Math.hypot(dx, dy);
    if (len < 1e-6) {
      dx = 1;
      dy = 0;
    } else {
      dx /= len;
      dy /= len;
    }
    return { tx: dx, ty: dy, nx: -dy, ny: dx };
  }

  // Round cap envelope for a ribbon cap of radius r at both ends of a stroke
  // of length L: 1 inside, a circular arc towards 0 at the very ends.
  function capEnvelope(s, L, r) {
    if (!(r > 0.01)) return 1;
    const d = Math.max(0, Math.min(s, L - s));
    if (d >= r) return 1;
    return Math.sqrt(Math.max(0, 2 * r * d - d * d)) / r;
  }

  function fillPolygon(ctx, outline) {
    if (!outline || outline.length < 2) return;
    ctx.beginPath();
    ctx.moveTo(outline[0][0], outline[0][1]);
    for (let i = 1; i < outline.length; i += 1) {
      ctx.lineTo(outline[i][0], outline[i][1]);
    }
    ctx.closePath();
    ctx.fill();
  }

  function fillClosed(ctx, poly) {
    fillPolygon(ctx, poly);
  }

  function traceClosed(ctx, poly) {
    ctx.beginPath();
    ctx.moveTo(poly[0][0], poly[0][1]);
    for (let i = 1; i < poly.length; i += 1) {
      ctx.lineTo(poly[i][0], poly[i][1]);
    }
    ctx.closePath();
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

  /* ------------------------------------------------------------------ pen */

  // perfect-freehand options. "size" is the full stroke width in cell units;
  // the optional third point coordinate is pressure (0..1) captured from the
  // pointer speed/stylus, so simulatePressure is off.
  const PF_STYLES = {
    pen: {
      size: 5.2,
      thinning: 0.34,
      smoothing: 0.66,
      streamline: 0.56,
      simulatePressure: false,
      last: true,
      start: { taper: 2.5, cap: true },
      end: { taper: 10, cap: true },
    },
  };

  // Shared low-alpha core for the pencil: gives the stroke a continuous body
  // under the loose graphite grains.
  const PENCIL_CORE = {
    size: 5.6,
    thinning: 0.26,
    smoothing: 0.62,
    streamline: 0.52,
    simulatePressure: false,
    last: true,
    start: { taper: 3, cap: true },
    end: { taper: 9, cap: true },
  };

  function drawPenStroke(ctx, pts, color) {
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    const spec = PF_STYLES.pen;
    if (PF && typeof PF.getStroke === "function") {
      fillPolygon(ctx, PF.getStroke(withPressure(pts), spec));
      return;
    }
    // Ultra-defensive fallback (the vendor script is always bundled).
    ctx.lineWidth = spec.size;
    traceSmooth(ctx, pts);
    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0][0], pts[0][1], spec.size / 2, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.stroke();
    }
  }

  /* --------------------------------------------------------------- pencil */

  function drawPencilStroke(ctx, attrs, color) {
    const pts = cleanPoints(attrs);
    const seed = strokeSeed(pts, 11);
    const { samples, length: L } = resampleStroke(pts, 1.15);
    if (!samples.length) return;
    const rgb = hexToRgb(color);
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineCap = "round";
    if (L < 1.2) {
      // A graphite dab: a soft smudge plus a tight cluster of grains.
      const x = samples[0][0];
      const y = samples[0][1];
      const p = samples[0][2];
      const radius = 1.5 + 2.5 * p;
      ctx.fillStyle = "rgba(" + rgb + ",0.16)";
      ctx.beginPath();
      ctx.arc(x, y, radius * 0.9, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = color;
      ctx.strokeStyle = color;
      for (let k = 0; k < 28; k += 1) {
        const ang = rnd(seed, k, 1) * Math.PI * 2;
        const d = Math.sqrt(rnd(seed, k, 2)) * radius;
        const gx = x + Math.cos(ang) * d;
        const gy = y + Math.sin(ang) * d;
        const dir = ang + (rnd(seed, k, 3) - 0.5) * 1.8;
        const gl = 0.5 + rnd(seed, k, 4) * 1.1;
        ctx.globalAlpha = 0.10 + rnd(seed, k, 5) * 0.32;
        ctx.lineWidth = 0.45 + rnd(seed, k, 6) * 0.5;
        ctx.beginPath();
        ctx.moveTo(gx - Math.cos(dir) * gl * 0.5, gy - Math.sin(dir) * gl * 0.5);
        ctx.lineTo(gx + Math.cos(dir) * gl * 0.5, gy + Math.sin(dir) * gl * 0.5);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      return;
    }

    // 1) Soft smudge core (kept translucent: the grain must stay visible).
    if (PF && typeof PF.getStroke === "function") {
      ctx.globalAlpha = 0.14;
      ctx.fillStyle = color;
      fillPolygon(ctx, PF.getStroke(withPressure(pts), PENCIL_CORE));
    }

    // 2) Graphite grains along the stroke: three jittered tracks across the
    //    width; the number of surviving grains follows the pressure and a
    //    low-frequency "paper tooth" noise so the line looks rough, not solid.
    const N = samples.length;
    ctx.fillStyle = color;
    for (let i = 0; i < N; i += 1) {
      const s = samples[i][3];
      const p = samples[i][2];
      const w = 2.7 + 3.8 * p;
      const f = sampleFrame(samples, i);
      const tooth = 0.48 + 0.52 * vnoise(seed, s * 0.17, 90);
      const endEnv = smoothstep(0, 3.4, s) * smoothstep(0, 2.6, L - s);
      const density = (0.66 + 0.5 * p) * tooth * (0.28 + 0.72 * endEnv);
      for (let k = 0; k < 3; k += 1) {
        if (rnd(seed, i, 10 + k) > density) continue;
        const r2 = rnd(seed, i, 20 + k);
        const r3 = rnd(seed, i, 30 + k);
        const r4 = rnd(seed, i, 40 + k);
        const r5 = rnd(seed, i, 50 + k);
        const off = (r2 * 2 - 1) * w * 0.58;
        const along = (r3 - 0.5) * 1.7;
        const gx = samples[i][0] + f.tx * along + f.nx * off;
        const gy = samples[i][1] + f.ty * along + f.ny * off;
        const ang = Math.atan2(f.ty, f.tx) + (r4 - 0.5) * 0.85;
        const gl = 0.5 + r5 * 1.05;
        ctx.globalAlpha = (0.10 + rnd(seed, i, 60 + k) * 0.36) * (0.62 + 0.38 * endEnv);
        ctx.lineWidth = 0.44 + rnd(seed, i, 70 + k) * 0.5;
        ctx.beginPath();
        ctx.moveTo(gx - Math.cos(ang) * gl * 0.5, gy - Math.sin(ang) * gl * 0.5);
        ctx.lineTo(gx + Math.cos(ang) * gl * 0.5, gy + Math.sin(ang) * gl * 0.5);
        ctx.stroke();
      }
    }

    // 3) Stray graphite dust just outside the stroke edge.
    ctx.fillStyle = color;
    const dust = Math.min(84, Math.round(L * 0.24));
    for (let k = 0; k < dust; k += 1) {
      const idx = Math.min(N - 1, Math.floor(rnd(seed, k, 201) * N));
      const smp = samples[idx];
      const f = sampleFrame(samples, idx);
      const w = 2.7 + 3.8 * smp[2];
      const side = rnd(seed, k, 202) < 0.5 ? -1 : 1;
      const off = side * (w * 0.4 + rnd(seed, k, 203) * w * 0.42);
      ctx.globalAlpha = 0.07 + rnd(seed, k, 204) * 0.16;
      ctx.beginPath();
      ctx.arc(
        smp[0] + f.nx * off + (rnd(seed, k, 205) - 0.5) * 1.6,
        smp[1] + f.ny * off + (rnd(seed, k, 206) - 0.5) * 1.6,
        0.28 + rnd(seed, k, 207) * 0.55,
        0,
        Math.PI * 2
      );
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  /* --------------------------------------------------------------- marker */

  function drawMarkerStroke(ctx, attrs, color) {
    const pts = cleanPoints(attrs);
    const { samples, length: L } = resampleStroke(pts, 2.0);
    if (!samples.length) return;
    const width = 14.5; // flat felt tip: constant width, no pressure response
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineCap = "square";
    ctx.lineJoin = "round";
    if (L < 0.9) {
      // A single tap: a square dab tilted along the (missing) direction.
      const x = samples[0][0];
      const y = samples[0][1];
      ctx.globalAlpha = 0.74;
      ctx.fillRect(x - width / 2, y - width / 2, width, width);
      ctx.globalAlpha = 0.22;
      ctx.fillRect(x - width * 0.28, y - width * 0.28, width * 0.56, width * 0.56);
      ctx.globalAlpha = 1;
      return;
    }
    // One continuous path at constant width: a translucent felt-marker band
    // without overlapping segment beads.
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(samples[0][0], samples[0][1]);
    if (samples.length === 2) {
      ctx.lineTo(samples[1][0], samples[1][1]);
    } else {
      for (let i = 1; i < samples.length - 1; i += 1) {
        const mx = (samples[i][0] + samples[i + 1][0]) / 2;
        const my = (samples[i][1] + samples[i + 1][1]) / 2;
        ctx.quadraticCurveTo(samples[i][0], samples[i][1], mx, my);
      }
      const last = samples[samples.length - 1];
      ctx.lineTo(last[0], last[1]);
    }
    ctx.globalAlpha = 0.7;
    ctx.stroke();
    // A denser inner pass: ink saturates towards the middle of a felt nib.
    ctx.globalAlpha = 0.2;
    ctx.lineWidth = width * 0.56;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  /* ---------------------------------------------------------------- brush */

  // Chinese ink brush: a solid pressure-driven body (rounded loaded start,
  // lifted tail) that runs dry and splits into individual bristle streaks.
  function drawInkBrushStroke(ctx, attrs, color) {
    const pts = cleanPoints(attrs);
    const seed = strokeSeed(pts, 73);
    const { samples, length: L } = resampleStroke(pts, 1.55);
    if (!samples.length) return;
    const SIZE = 11.8;
    const widthAt = (p) => SIZE * (0.16 + 0.84 * Math.pow(p, 1.15));
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (L < 2.2) {
      // Loaded dab: solid ink blob plus a few dry bristle hairs.
      const x = samples[0][0];
      const y = samples[0][1];
      const p = samples[0][2];
      const w = widthAt(p) * 0.6;
      ctx.beginPath();
      ctx.ellipse(x, y, w * 1.05, w * 0.84, -0.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.lineWidth = 0.85;
      for (let k = 0; k < 4; k += 1) {
        const ang = -0.5 + (rnd(seed, k, 1) - 0.5) * 1.6;
        const len = w * (0.7 + rnd(seed, k, 2) * 0.95);
        ctx.globalAlpha = 0.32 + rnd(seed, k, 3) * 0.34;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      return;
    }
    const N = samples.length;
    const tailLen = Math.min(L * 0.72, 58);
    const tailEnv = (s) => (s <= L - tailLen ? 1 : Math.pow(Math.max(0, (L - s) / tailLen), 0.85));
    const startRadius = widthAt(samples[0][2]) * 0.5;

    // 1) Solid ink body: full width up to the middle of the stroke, then it
    //    fades out while the bristle streaks take over.
    const left = [];
    const right = [];
    for (let i = 0; i < N; i += 1) {
      const x = samples[i][0];
      const y = samples[i][1];
      const p = samples[i][2];
      const s = samples[i][3];
      const bodyFade = 1 - smoothstep(L * 0.46, L * 0.64, s);
      const half = Math.max(0.04, widthAt(p) * 0.5 * tailEnv(s) * capEnvelope(s, L, startRadius) * bodyFade);
      const f = sampleFrame(samples, i);
      left.push([x + f.nx * half, y + f.ny * half]);
      right.push([x - f.nx * half, y - f.ny * half]);
    }
    fillClosed(ctx, left.concat(right.reverse()));

    // 2) Bristle streaks: nine parallel tracks with their own dryness phase.
    //    In the dry zone streaks drop out one by one, leaving paper-coloured
    //    gaps («flying white») between the remaining hairs.
    function paintTrack(u, bandScale, wetLimit, alpha, minT) {
      let run = null;
      function flush() {
        if (!run) return;
        ctx.globalAlpha = alpha;
        if (run.left.length === 1) {
          const p0 = run.left[0];
          const hw = run.half[0];
          ctx.beginPath();
          ctx.arc(p0[0], p0[1], Math.max(0.25, hw), 0, Math.PI * 2);
          ctx.fill();
        } else {
          fillClosed(ctx, run.left.concat(run.right.slice().reverse()));
        }
        run = null;
      }
      for (let i = 0; i < N; i += 1) {
        const x = samples[i][0];
        const y = samples[i][1];
        const p = samples[i][2];
        const s = samples[i][3];
        const t = s / Math.max(1e-6, L);
        let visible = false;
        if (t >= minT) {
          const w = widthAt(p) * tailEnv(s);
          const phase = vnoise(seed, s * 0.05 + u * 37.1, 160 + Math.round(u * 100));
          const edgeDry = 0.26 * Math.abs(u) * smoothstep(0.4, 0.78, t);
          const dryness =
            smoothstep(0.4, 0.98, t) * (0.52 + 0.48 * phase) +
            edgeDry +
            0.3 * (1 - tailEnv(s)) * smoothstep(0.4, 0.72, t);
          visible = dryness < wetLimit && w > 0.3;
          if (visible) {
            const f = sampleFrame(samples, i);
            const wob = (vnoise(seed, s * 0.085 + u * 23.7, 170) - 0.5) * 2;
            const lateral = (u + wob * 0.1) * w * 0.48;
            const cx = x + f.nx * lateral;
            const cy = y + f.ny * lateral;
            const grain = 0.74 + 0.52 * vnoise(seed, s * 0.06 + u * 19.3, 180);
            const hw = Math.max(0.16, (w * 0.5 / 9) * 1.42 * bandScale * grain);
            if (!run) run = { left: [], right: [], half: [] };
            run.left.push([cx + f.nx * hw, cy + f.ny * hw]);
            run.right.push([cx - f.nx * hw, cy - f.ny * hw]);
            run.half.push(hw);
          }
        }
        if (!visible) flush();
      }
      flush();
    }
    const K = 9;
    for (let k = 0; k < K; k += 1) {
      const u = (k / (K - 1)) * 2 - 1;
      const wetLimit = 0.66 + 0.3 * rnd(seed, k, 3) - 0.16 * Math.abs(u);
      paintTrack(u, 1, wetLimit, 1, 0.4);
    }
    // 3) A few short stray hairs just outside the main body in the dry tail.
    for (let h = 0; h < 4; h += 1) {
      const side = h % 2 === 0 ? -1 : 1;
      const u = side * (0.54 + 0.1 * rnd(seed, h, 401));
      paintTrack(u, 0.5, 0.44 + 0.12 * rnd(seed, h, 402), 0.8, 0.64);
    }
    ctx.globalAlpha = 1;
  }

  /* ----------------------------------------------------------- calligraphy */

  // Broad-edge nib held at -33 degrees: down-right and vertical strokes are
  // thick, up-right and falling-left strokes are thin — the classic Chinese
  // calligraphy thick/thin rhythm (横/竖 thick, 撇 thin, 捺 thick).
  const NIB_ANGLE = -0.58;
  const NIB_HALF = 6.6;
  const NIB_CORE = 1.75;
  const NIB_VECTOR = [Math.cos(NIB_ANGLE) * NIB_HALF, Math.sin(NIB_ANGLE) * NIB_HALF];

  function catmullRomSamples(points, step) {
    if (points.length < 2) return points.slice();
    const out = [points[0]];
    for (let i = 0; i < points.length - 1; i += 1) {
      const p0 = points[Math.max(0, i - 1)];
      const p1 = points[i];
      const p2 = points[i + 1];
      const p3 = points[Math.min(points.length - 1, i + 2)];
      const segLen = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
      const steps = Math.max(1, Math.ceil(segLen / Math.max(0.5, step)));
      for (let j = 1; j <= steps; j += 1) {
        const t = j / steps;
        if (j === steps) {
          out.push([p2[0], p2[1]]);
          break;
        }
        const t2 = t * t;
        const t3 = t2 * t;
        const x =
          0.5 *
          (2 * p1[0] +
            (-p0[0] + p2[0]) * t +
            (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
            (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3);
        const y =
          0.5 *
          (2 * p1[1] +
            (-p0[1] + p2[1]) * t +
            (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
            (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3);
        out.push([x, y]);
      }
    }
    return out;
  }

  function smoothNibCenterline(pts) {
    if (pts.length < 3) return pts.slice();
    // Let perfect-freehand simplify and streamline the pointer cloud first.
    let streamed = pts;
    if (PF && typeof PF.getStrokePoints === "function") {
      try {
        const raw = PF.getStrokePoints(pts, { streamline: 0.56, size: 0.8, last: true });
        const mapped = raw
          .map((item) => (item && item.point ? [item.point[0], item.point[1]] : null))
          .filter(Boolean);
        if (mapped.length >= 2) streamed = mapped;
      } catch (_err) {
        streamed = pts;
      }
    }
    return catmullRomSamples(streamed, 1.4);
  }

  function drawCalligraphyStroke(ctx, pts) {
    if (!pts.length) return;
    let total = 0;
    for (let i = 1; i < pts.length; i += 1) {
      total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    }
    if (pts.length === 1 || total < 1.4) {
      // A short dab: a chisel-nib ellipse plus a tiny round tip.
      ctx.beginPath();
      ctx.ellipse(pts[0][0], pts[0][1], NIB_HALF * 1.05, NIB_CORE * 1.45, NIB_ANGLE, 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    const center = smoothNibCenterline(pts);
    const [ux, uy] = NIB_VECTOR;
    // The swept nib is the union of parallelograms between consecutive nib
    // positions (exact Minkowski sum of the centerline and the flat nib).
    ctx.beginPath();
    for (let i = 0; i < center.length - 1; i += 1) {
      const a = center[i];
      const b = center[i + 1];
      ctx.moveTo(a[0] + ux, a[1] + uy);
      ctx.lineTo(a[0] - ux, a[1] - uy);
      ctx.lineTo(b[0] - ux, b[1] - uy);
      ctx.lineTo(b[0] + ux, b[1] + uy);
      ctx.closePath();
    }
    ctx.fill();
    // A narrow round core softens joins and gives the nib tip a finite radius.
    ctx.lineWidth = NIB_CORE * 2;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    traceSmooth(ctx, center);
    ctx.stroke();
  }

  /* ------------------------------------------------------------- airbrush */

  function drawAirbrushStroke(ctx, attrs, color) {
    const pts = cleanPoints(attrs);
    const seed = strokeSeed(pts, 37);
    const { samples, length: L } = resampleStroke(pts, 1.35);
    if (!samples.length) return;
    const rgb = hexToRgb(color);
    function mist(x, y, radius, alpha) {
      if (!(radius > 0.2) || !(alpha > 0.001)) return;
      const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
      g.addColorStop(0, "rgba(" + rgb + "," + alpha.toFixed(4) + ")");
      g.addColorStop(0.45, "rgba(" + rgb + "," + (alpha * 0.5).toFixed(4) + ")");
      g.addColorStop(1, "rgba(" + rgb + ",0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    function spatter(idx, x, y, radius, count) {
      const f = sampleFrame(samples, idx);
      for (let k = 0; k < count; k += 1) {
        const off = (rnd(seed, idx, 2 + k * 7) - 0.5) * 2 * radius * 0.95;
        const along = (rnd(seed, idx, 3 + k * 7) - 0.5) * 2.6;
        const dx = x + f.nx * off + f.tx * along;
        const dy = y + f.ny * off + f.ty * along;
        ctx.fillStyle = "rgba(" + rgb + "," + (0.09 + rnd(seed, idx, 4 + k * 7) * 0.24).toFixed(4) + ")";
        ctx.beginPath();
        ctx.arc(dx, dy, 0.32 + rnd(seed, idx, 5 + k * 7) * 0.85, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    if (L < 1.2) {
      const x = samples[0][0];
      const y = samples[0][1];
      const p = samples[0][2];
      const radius = 8 + 6 * p;
      mist(x, y, radius, 0.46);
      mist(x, y, radius * 0.52, 0.34);
      spatter(0, x, y, radius * 0.9, 6);
      return;
    }
    const N = samples.length;
    // Dense soft stamps along the path; the flow and radius wobble slowly so
    // the mist looks sprayed rather than extruded.  Ends fade out softly.
    for (let i = 0; i < N; i += 1) {
      const x = samples[i][0];
      const y = samples[i][1];
      const p = samples[i][2];
      const s = samples[i][3];
      const edge = smoothstep(0, 3.5, s) * smoothstep(0, 5.5, L - s);
      const radius = (6.2 + 6.6 * p) * (0.84 + 0.32 * vnoise(seed, s * 0.09, 7));
      const flow = 0.46 + 0.54 * vnoise(seed, s * 0.13, 8);
      mist(x, y, radius, 0.08 * (0.4 + 0.8 * p) * flow * edge);
      if (rnd(seed, i, 1) < 0.5 * edge) spatter(i, x, y, radius, 1 + (rnd(seed, i, 6) < 0.35 ? 1 : 0));
    }
    // A handful of wider, very faint puffs add volume around the core.
    const puffs = Math.min(18, Math.max(3, Math.round(L / 22)));
    for (let k = 0; k < puffs; k += 1) {
      const idx = Math.min(N - 1, Math.round(((k + 0.5) / puffs) * (N - 1)));
      const smp = samples[idx];
      const f = sampleFrame(samples, idx);
      const radius = 7.5 + 7 * smp[2];
      const off = (rnd(seed, k, 31) - 0.5) * 4;
      mist(smp[0] + f.nx * off, smp[1] + f.ny * off, radius, 0.05 * (0.5 + 0.8 * smp[2]));
    }
  }

  /* ----------------------------------------------------------- watercolor */

  function drawWatercolorStroke(ctx, attrs, color) {
    const pts = cleanPoints(attrs);
    const seed = strokeSeed(pts, 53);
    const { samples, length: L } = resampleStroke(pts, 2.2);
    if (!samples.length) return;
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    if (L < 2.0) {
      // A wet bloom: several translucent blobs and one pooled rim.
      const x = samples[0][0];
      const y = samples[0][1];
      const p = samples[0][2];
      const radius = 7 + 6 * p;
      for (let k = 0; k < 5; k += 1) {
        const ang = rnd(seed, k, 1) * Math.PI * 2;
        const d = rnd(seed, k, 2) * radius * 0.34;
        const rr = radius * (0.48 + rnd(seed, k, 3) * 0.46);
        ctx.globalAlpha = 0.13;
        ctx.beginPath();
        ctx.ellipse(
          x + Math.cos(ang) * d,
          y + Math.sin(ang) * d,
          rr * (0.85 + rnd(seed, k, 4) * 0.4),
          rr * (0.8 + rnd(seed, k, 5) * 0.4),
          ang,
          0,
          Math.PI * 2
        );
        ctx.fill();
      }
      ctx.globalAlpha = 0.18;
      ctx.lineWidth = 1.15;
      ctx.beginPath();
      ctx.arc(x, y, radius * 0.8, 0, Math.PI * 2);
      ctx.stroke();
      ctx.globalAlpha = 1;
      return;
    }
    const N = samples.length;

    // 1) Three overlapping wash lobes with their own slow width wobble and
    //    lateral drift.  Overlaps build pigment density; each lobe also leaves
    //    a darker pooled rim where the water dries last.
    for (let lobe = 0; lobe < 3; lobe += 1) {
      const baseW = 8.4 + 3.4 * lobe + (lobe === 0 ? 2.4 : 0);
      const left = [];
      const right = [];
      for (let i = 0; i < N; i += 1) {
        const x = samples[i][0];
        const y = samples[i][1];
        const p = samples[i][2];
        const s = samples[i][3];
        const wob = 0.6 + 0.52 * vnoise(seed, s * 0.055 + lobe * 17.3, 100 + lobe * 7);
        const ripple = 0.1 * Math.sin(s * 0.19 + lobe * 2.1 + vnoise(seed, s * 0.04, 110 + lobe) * 2.2);
        const env = capEnvelope(s, L, 9);
        const drift = (vnoise(seed, s * 0.045 + lobe * 31.7, 120 + lobe) - 0.5) * 3.4;
        const half = Math.max(0.08, baseW * (0.78 + 0.3 * p) * (wob + ripple) * 0.5 * env);
        const f = sampleFrame(samples, i);
        const cx = x + f.nx * drift;
        const cy = y + f.ny * drift;
        left.push([cx + f.nx * half, cy + f.ny * half]);
        right.push([cx - f.nx * half, cy - f.ny * half]);
      }
      const poly = left.concat(right.reverse());
      ctx.globalAlpha = 0.1;
      fillClosed(ctx, poly);
      ctx.globalAlpha = 0.15;
      ctx.lineWidth = 1.25;
      traceClosed(ctx, poly);
      ctx.stroke();
    }

    // 2) Granulation: pigment specks settled inside the wash.
    const specks = Math.min(90, Math.round(L * 0.3));
    for (let k = 0; k < specks; k += 1) {
      const idx = Math.min(N - 1, Math.floor(rnd(seed, k, 301) * N));
      const smp = samples[idx];
      const f = sampleFrame(samples, idx);
      const off = (rnd(seed, k, 302) - 0.5) * (8.5 + 5 * smp[2]);
      ctx.globalAlpha = 0.05 + rnd(seed, k, 303) * 0.13;
      ctx.beginPath();
      ctx.arc(
        smp[0] + f.nx * off + (rnd(seed, k, 304) - 0.5) * 2.6,
        smp[1] + f.ny * off + (rnd(seed, k, 305) - 0.5) * 2.6,
        0.34 + rnd(seed, k, 306) * 0.8,
        0,
        Math.PI * 2
      );
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  /**
   * Draw one stroke in the given brush style and colour.
   * @param {CanvasRenderingContext2D} ctx
   * @param {Array<[number, number, number?]>} rawPts points in 256x256 logical space
   * @param {string} styleKey pen | pencil | marker | brush | calligraphy | airbrush | watercolor
   * @param {string} colorValue #rrggbb (legacy palette keys are migrated too)
   */
  function drawBrushStroke(ctx, rawPts, styleKey, colorValue) {
    const pts = cleanPoints(rawPts);
    if (!pts.length) return;
    const style = brushStyleByKey(styleKey);
    const color = brushColorByKey(colorValue).hex;
    ctx.save();
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    switch (style.key) {
      case "calligraphy":
        drawCalligraphyStroke(ctx, pts);
        break;
      case "pencil":
        drawPencilStroke(ctx, pts, color);
        break;
      case "marker":
        drawMarkerStroke(ctx, pts, color);
        break;
      case "brush":
        drawInkBrushStroke(ctx, pts, color);
        break;
      case "airbrush":
        drawAirbrushStroke(ctx, pts, color);
        break;
      case "watercolor":
        drawWatercolorStroke(ctx, pts, color);
        break;
      default:
        drawPenStroke(ctx, pts, color);
    }
    ctx.restore();
  }

  // A smooth wave used by the Settings brush preview (240 x 72 logical space),
  // with a loaded start and gentle pressure variation along the stroke.
  function previewStrokePoints() {
    const pts = [];
    for (let i = 0; i <= 72; i += 1) {
      const t = i / 72;
      const x = 14 + t * 212;
      const y = 35 + Math.sin(t * Math.PI * 1.55 - 0.45) * 15 - t * 5;
      const load = 0.58 + 0.26 * Math.exp(-t * 12);
      const drift = 0.045 * Math.sin(t * Math.PI * 3.2 - 0.4);
      pts.push([x, y, Math.max(0.25, Math.min(0.95, load + drift))]);
    }
    return pts;
  }

  window.KaiBrush = {
    WRITE_ZOOMS,
    WRITE_FULLSCREEN_SIZES,
    BRUSH_STYLES,
    DEFAULT_BRUSH_STYLE,
    BRUSH_COLORS,
    DEFAULT_BRUSH_COLOR,
    LEGACY_BRUSH_COLORS,
    normalizeBrushColor,
    brushStyleByKey,
    brushColorByKey,
    drawBrushStroke,
    previewStrokePoints,
  };
})();
