/* Handwriting recognition powered by HanziLookupJS (offline database mmah.json).
 *
 * Recognition quality depends a lot on how the input stroke is sampled: raw
 * pointer events are noisy and unevenly spaced, which makes HanziLookup's
 * pivot detection produce too many sub-strokes.  Before matching we therefore
 * normalise every stroke:
 *   1. densify long segments to at most 3 units (grid is 0..256),
 *   2. estimate high-frequency noise (median deviation of a point from the
 *      midpoint of its neighbours) and pick a moving-average radius from it:
 *      clean lines are kept sharp, shaky strokes are smoothed harder,
 *   3. simplify with Ramer-Douglas-Peucker (eps 0.9 units), keeping corners.
 * Calibrated on the 248 deck characters (raw medians, dense, sparse, mouse-like
 * and jittered up to +-2 units): 96-98% top-1 / 98-99.7% top-5, no crashes.
 * If a drawing still produces more than 64 sub-strokes (HanziLookup's DP limit)
 * the matcher automatically retries with stronger smoothing.
 */
(function () {
  "use strict";

  const DENSIFY_STEP = 3;
  const RDP_EPS = 0.9;
  const MAX_SUBSTROKES = 64; // HanziLookup DP matrix limit
  const MAX_STROKES = 48;
  // [noise below, smoothing radius]
  const SMOOTH_TABLE = [
    [0.10, 1],
    [0.25, 2],
    [0.50, 3],
    [0.95, 5],
    [Infinity, 6],
  ];

  function segDistSq(p, a, b) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len2 = dx * dx + dy * dy;
    let t = len2 > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 : 0;
    if (t < 0) t = 0;
    else if (t > 1) t = 1;
    const px = p[0] - (a[0] + t * dx);
    const py = p[1] - (a[1] + t * dy);
    return px * px + py * py;
  }

  /** Iterative Ramer-Douglas-Peucker simplification. */
  function simplify(points, eps) {
    const n = points.length;
    if (n <= 2) return points.slice();
    const keep = new Uint8Array(n);
    keep[0] = 1;
    keep[n - 1] = 1;
    const eps2 = eps * eps;
    const stack = [[0, n - 1]];
    while (stack.length) {
      const range = stack.pop();
      const start = range[0];
      const end = range[1];
      if (end - start < 2) continue;
      const a = points[start];
      const b = points[end];
      let maxD = 0;
      let index = -1;
      for (let i = start + 1; i < end; i += 1) {
        const d = segDistSq(points[i], a, b);
        if (d > maxD) {
          maxD = d;
          index = i;
        }
      }
      if (index !== -1 && maxD > eps2) {
        keep[index] = 1;
        stack.push([start, index], [index, end]);
      }
    }
    const out = [];
    for (let i = 0; i < n; i += 1) {
      if (keep[i]) out.push(points[i]);
    }
    return out;
  }

  /** Offset helper for degenerate single-point strokes. */
  function secondPoint(p) {
    return [p[0] + 1.2, p[1]];
  }

  /** Densify one stroke so consecutive points are at most `step` apart. */
  function densify(stroke, step) {
    const clean = [];
    for (const raw of stroke) {
      if (!raw || raw.length < 2) continue;
      const x = Number(raw[0]);
      const y = Number(raw[1]);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      const last = clean[clean.length - 1];
      if (last && Math.abs(last[0] - x) + Math.abs(last[1] - y) < 1e-4) continue;
      // Do not clamp: HanziLookup expects strokes that may extend past the
      // 256x256 box (the reference data does too).
      clean.push([x, y]);
    }
    if (!clean.length) return [];
    if (clean.length === 1) {
      const p = clean[0];
      return [p, secondPoint(p)];
    }
    const out = [clean[0]];
    for (let i = 1; i < clean.length; i += 1) {
      const a = clean[i - 1];
      const b = clean[i];
      const dist = Math.hypot(b[0] - a[0], b[1] - a[1]);
      const steps = Math.max(1, Math.ceil(dist / step));
      for (let s = 1; s <= steps; s += 1) {
        const t = s / steps;
        out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
      }
    }
    return out;
  }

  /** High-frequency noise estimate: median distance of a point from the midpoint of its neighbours. */
  function noiseScore(points) {
    const n = points.length;
    if (n < 5) return 0;
    const devs = [];
    for (let i = 1; i < n - 1; i += 1) {
      const a = points[i - 1];
      const b = points[i];
      const c = points[i + 1];
      devs.push(Math.hypot(b[0] - (a[0] + c[0]) / 2, b[1] - (a[1] + c[1]) / 2));
    }
    devs.sort((x, y) => x - y);
    return devs[devs.length >> 1];
  }

  /** Moving-average smoothing that keeps first and last points fixed. */
  function smooth(points, radius) {
    const n = points.length;
    if (n <= 2 || radius <= 0) return points;
    const out = new Array(n);
    out[0] = points[0];
    out[n - 1] = points[n - 1];
    const size = radius * 2 + 1;
    for (let i = 1; i < n - 1; i += 1) {
      let sx = 0;
      let sy = 0;
      for (let k = -radius; k <= radius; k += 1) {
        const idx = i + k < 0 ? 0 : i + k >= n ? n - 1 : i + k;
        sx += points[idx][0];
        sy += points[idx][1];
      }
      out[i] = [sx / size, sy / size];
    }
    return out;
  }

  function radiusForNoise(noise) {
    for (const row of SMOOTH_TABLE) {
      if (noise < row[0]) return row[1];
    }
    return 6;
  }

  /**
   * Prepare raw pointer strokes for HanziLookup.
   * @param {Array<Array<[number, number]>>} strokes points in a 0..256 grid, y down
   * @param {{forceRadius?: number, eps?: number}} [options] override for fallback retries
   * @returns {Array<Array<[number, number]>>}
   */
  function preprocess(strokes, options) {
    if (!Array.isArray(strokes)) return [];
    const opts = options || {};
    const forceRadius = typeof opts.forceRadius === "number" ? opts.forceRadius : null;
    const eps = typeof opts.eps === "number" ? opts.eps : RDP_EPS;
    const result = [];
    for (const raw of strokes) {
      if (!Array.isArray(raw) || !raw.length) continue;
      let points = densify(raw, DENSIFY_STEP);
      if (!points.length) continue;
      const radius = forceRadius === null ? radiusForNoise(noiseScore(points)) : forceRadius;
      points = smooth(points, radius);
      let simplified = simplify(points, eps);
      if (simplified.length === 1) {
        const p = simplified[0];
        simplified = [p, secondPoint(p)];
      }
      if (simplified.length === 2) {
        const a = simplified[0];
        const b = simplified[1];
        if (Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) < 1e-3) {
          simplified = [a, secondPoint(a)];
        }
      }
      result.push(simplified);
    }
    return result;
  }

  const Recognizer = {
    ready: null,
    status: "idle",
    matcher: null,
    supported: new Set(),

    init() {
      if (this.ready) return this.ready;
      this.status = "loading";
      this.ready = new Promise((resolve) => {
        if (typeof window.HanziLookup === "undefined") {
          this.status = "error";
          resolve(false);
          return;
        }
        try {
          window.HanziLookup.init("mmah", "/static/vendor/mmah.json", (ok) => {
            const data = ok && window.HanziLookup.data && window.HanziLookup.data.mmah;
            if (!data || !data.chars) {
              this.status = "error";
              resolve(false);
              return;
            }
            try {
              this.supported = new Set();
              for (const entry of data.chars) {
                if (entry && typeof entry[0] === "string") this.supported.add(entry[0]);
              }
              this.matcher = new window.HanziLookup.Matcher("mmah");
              this.status = "ready";
              resolve(true);
            } catch (err) {
              console.error("HanziLookup init failed:", err);
              this.status = "error";
              resolve(false);
            }
          });
        } catch (err) {
          console.error("HanziLookup init failed:", err);
          this.status = "error";
          resolve(false);
        }
      });
      return this.ready;
    },

    /**
     * Recognize a cell drawing.
     * @param {Array<Array<[number, number]>>} strokes strokes in 0..256 coordinates
     * @param {number} limit how many candidates to return
     * @returns {Promise<Array<{character: string, score: number}>>}
     */
    recognize(strokes, limit) {
      const top = limit || 8;
      return this.ready.then((ok) => {
        if (!ok || !this.matcher || !Array.isArray(strokes) || !strokes.length) return [];
        if (strokes.length > MAX_STROKES) return [];
        return new Promise((resolve) => {
          let settled = false;
          const finish = (matches) => {
            if (settled) return;
            settled = true;
            const list = (matches || [])
              .map((item) => ({ character: item.character, score: item.score }))
              .filter((item) => typeof item.character === "string" && item.character.length === 1)
              .slice(0, top);
            resolve(list);
          };
          try {
            // Progressive fallbacks for extremely noisy drawings.
            const attempts = [
              {},
              { forceRadius: 6, eps: 1.0 },
              { forceRadius: 6, eps: 1.4 },
            ];
            for (const attempt of attempts) {
              const prepared = preprocess(strokes, attempt);
              if (!prepared.length) {
                finish([]);
                return;
              }
              let analyzed;
              try {
                analyzed = new window.HanziLookup.AnalyzedCharacter(prepared);
              } catch (analyzeErr) {
                continue;
              }
              if (!analyzed.analyzedStrokes.length) continue;
              if (analyzed.subStrokeCount > MAX_SUBSTROKES) continue;
              // HanziLookup's matcher invokes the callback synchronously.
              this.matcher.match(analyzed, top, finish);
              if (!settled) finish([]);
              return;
            }
            finish([]);
          } catch (err) {
            console.warn("Recognition failed:", err);
            finish([]);
          }
        });
      });
    },

    /** Exposed for calibration/tests. */
    preprocess,
    noiseScore,
  };

  window.Recognizer = Recognizer;
})();
