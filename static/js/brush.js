/* Kai pen engine.
 *
 * The only brush is a pressure-sensitive ink pen drawn with perfect-freehand
 * v1.2.3 (MIT, tldraw/Excalidraw):
 * https://github.com/steveruizok/perfect-freehand
 *
 * All coordinates are in the 256 x 256 logical cell space.  The optional third
 * point coordinate is pressure (0..1) captured from pointer speed or a stylus,
 * so simulatePressure is off and a mouse stroke still gets a natural taper.
 */
(function () {
  "use strict";

  const PF = window.PerfectFreehand;

  const WRITE_ZOOMS = [100, 125, 150, 175, 200, 225, 250, 275, 300];
  const WRITE_FULLSCREEN_SIZES = [0, 800, 1000, 1200, 1400, 1600];

  // "pen" is the only brush.  The list and the saved brush_style setting stay
  // for API compatibility; every retired or unknown key resolves to the pen.
  const BRUSH_STYLES = [
    { key: "pen", label: "Перо", hint: "Тонкая линия с лёгким нажимом" },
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

  function drawPenStroke(ctx, pts, color) {
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    if (PF && typeof PF.getStroke === "function") {
      fillPolygon(ctx, PF.getStroke(withPressure(pts), PEN_SPEC));
      return;
    }
    // Ultra-defensive fallback (the vendor script is always bundled).
    ctx.lineWidth = PEN_SPEC.size;
    traceSmooth(ctx, pts);
    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0][0], pts[0][1], PEN_SPEC.size / 2, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.stroke();
    }
  }

  /**
   * Draw one stroke with the pen.
   *
   * `styleKey` is kept in the signature for compatibility: every value,
   * including retired style names, resolves to the pen.
   *
   * @param {CanvasRenderingContext2D} ctx
   * @param {Array<[number, number, number?]>} rawPts points in 256x256 logical space
   * @param {string} styleKey retained for compatibility; always draws the pen
   * @param {string} colorValue #rrggbb (legacy palette keys are migrated too)
   */
  function drawBrushStroke(ctx, rawPts, styleKey, colorValue) {
    const pts = cleanPoints(rawPts);
    if (!pts.length) return;
    const color = brushColorByKey(colorValue).hex;
    ctx.save();
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    drawPenStroke(ctx, pts, color);
    ctx.restore();
  }

  // A smooth wave used by the Settings pen preview (240 x 72 logical space),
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
