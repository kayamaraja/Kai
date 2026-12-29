/* Kai brush engine.
 *
 * Freehand styles (standard, pen, marker, ink brush) are rendered with
 * perfect-freehand v1.2.3 (MIT, tldraw/Excalidraw) — a pressure-simulating
 * stroke outline library: https://github.com/steveruizok/perfect-freehand
 * Calligraphy uses a swept broad-nib model (a flat chisel nib held at a fixed
 * angle), which gives real thick/thin variation depending on stroke direction.
 * All coordinates are in the 256 x 256 logical cell space.
 */
(function () {
  "use strict";

  const PF = window.PerfectFreehand;

  const WRITE_ZOOMS = [100, 125, 150, 175, 200, 225, 250, 275, 300];
  const WRITE_FULLSCREEN_SIZES = [0, 800, 1000, 1200, 1400, 1600];

  const BRUSH_STYLES = [
    { key: "standard", label: "Обычная", hint: "Ровная гладкая линия" },
    { key: "calligraphy", label: "Каллиграфия", hint: "Широкое перо: тонкие и толстые штрихи" },
    { key: "brush", label: "Кисть", hint: "Китайская кисть: нажим, округлое начало и острый кончик" },
    { key: "pen", label: "Перо", hint: "Тонкая линия с лёгким нажимом" },
    { key: "marker", label: "Маркер", hint: "Широкая полупрозрачная линия" },
  ];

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
  // Give them a natural loaded start that eases into the body pressure; the
  // lift-off taper is handled by perfect-freehand's end taper.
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

  // perfect-freehand options. "size" is the full stroke width in cell units;
  // the optional third point coordinate is pressure (0..1) captured from the
  // pointer speed/stylus, so simulatePressure is off. The ink brush gets a
  // round, loaded start (no start taper) and a long tapered lift-off (end
  // taper), similar to a Chinese brush stroke.
  const PF_STYLES = {
    standard: {
      size: 9.5,
      thinning: 0,
      smoothing: 0.62,
      streamline: 0.5,
      simulatePressure: false,
      last: true,
      start: { taper: 0, cap: true },
      end: { taper: 0, cap: true },
    },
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
    marker: {
      size: 15.5,
      thinning: 0,
      smoothing: 0.56,
      streamline: 0.5,
      simulatePressure: false,
      last: true,
      start: { taper: 0, cap: true },
      end: { taper: 0, cap: true },
    },
    brush: {
      size: 10.8,
      thinning: 0.7,
      smoothing: 0.72,
      streamline: 0.58,
      simulatePressure: false,
      last: true,
      start: { taper: 0, cap: true },
      end: { taper: 42, cap: true },
    },
  };

  /* --------------------------------------------------- calligraphy nib */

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

  function traceSmooth(ctx, pts) {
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

  /**
   * Draw one stroke in the given brush style and colour.
   * @param {CanvasRenderingContext2D} ctx
   * @param {Array<[number, number]>} rawPts  points in 256x256 logical space
   * @param {string} styleKey  standard | calligraphy | brush | pen | marker
   * @param {string} colorValue  #rrggbb (legacy palette keys are migrated too)
   */
  function drawBrushStroke(ctx, rawPts, styleKey, colorValue) {
    const pts = cleanPoints(rawPts);
    if (!pts.length) return;
    const style = brushStyleByKey(styleKey);
    const color = brushColorByKey(colorValue).hex;
    ctx.save();
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (style.key === "calligraphy") {
      drawCalligraphyStroke(ctx, pts);
    } else {
      const spec = PF_STYLES[style.key] || PF_STYLES.standard;
      if (style.key === "marker") ctx.globalAlpha = 0.78;
      if (PF && typeof PF.getStroke === "function") {
        const input = spec.thinning > 0 ? withPressure(pts) : pts;
        fillPolygon(ctx, PF.getStroke(input, spec));
      } else {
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
