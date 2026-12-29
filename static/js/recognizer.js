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
 * HanziLookup compares sub-stroke sequences and at its default looseness
 * (0.15) rejects valid drawings whose reference entry contains tiny hook
 * sub-strokes (for example a clean four-stroke 午 against the six sub-strokes
 * stored for 午).  We therefore match with looseness 0.25 and rerank the
 * shortlist by normalised chamfer distance to the Hanzi Writer median strokes
 * (static/vendor/hanzi-writer-medians.json, one bundled file for all mmah
 * characters so the check works offline).
 * That shape check separates look-alikes such as 午 / 手 / 牛 which HanziLookup
 * scores almost equally, while the HanziLookup score still provides the
 * candidate order and tolerates missing or extra strokes.
 * Calibrated on the 248 deck characters: 100% top-1 on clean medians, 95-98%
 * with jitter or skew/shear, and about the same as HanziLookup when a stroke
 * is missing or extra; no crashes.
 * If a drawing still produces more than 64 sub-strokes (HanziLookup's DP limit)
 * the matcher automatically retries with stronger smoothing.
 */
(function () {
  "use strict";

  const DENSIFY_STEP = 3;
  const RDP_EPS = 0.9;
  const MAX_SUBSTROKES = 64; // HanziLookup DP matrix limit
  const MAX_STROKES = 48;
  const MATCH_LOOSENESS = 0.25;
  const RERANK_POOL = 32;
  const SHAPE_WEIGHT = 12;
  const SHAPE_SAMPLES = 24;
  // Soft distances for candidates we cannot measure directly: a different
  // stroke count, or no bundled Hanzi Writer median template.  Calibrated with
  // dropped/extra strokes so HanziLookup's tolerance keeps working.
  const SHAPE_MISMATCH_DISTANCE = 0.075;
  const SHAPE_MISSING_DISTANCE = 0.2;
  const SHAPE_RANK_STEP = 0.02;
  // Median strokes for every character in mmah.json, built by
  // tools/build_hanzi_medians.py from hanzi-writer-data 2.0.
  const MEDIANS_URL = "/static/vendor/hanzi-writer-medians.json";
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

  function shapeBox(strokes) {
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const stroke of strokes) {
      for (const point of stroke) {
        if (point[0] < minX) minX = point[0];
        if (point[0] > maxX) maxX = point[0];
        if (point[1] < minY) minY = point[1];
        if (point[1] > maxY) maxY = point[1];
      }
    }
    return {
      minX,
      minY,
      width: maxX - minX || 1,
      height: maxY - minY || 1,
    };
  }

  /** Stretch one stroke into the unit box and resample it evenly by arc length. */
  function resampleShape(stroke, box, count) {
    const points = [];
    for (const point of stroke) {
      points.push([
        (point[0] - box.minX) / box.width,
        (point[1] - box.minY) / box.height,
      ]);
    }
    if (!points.length) return [];
    if (points.length === 1) {
      const out = [];
      for (let i = 0; i < count; i += 1) out.push([points[0][0], points[0][1]]);
      return out;
    }
    const cumulative = [0];
    for (let i = 1; i < points.length; i += 1) {
      cumulative.push(
        cumulative[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1])
      );
    }
    const total = cumulative[cumulative.length - 1];
    if (!(total > 0)) {
      const out = [];
      for (let i = 0; i < count; i += 1) out.push([points[0][0], points[0][1]]);
      return out;
    }
    const out = [];
    let segment = 0;
    for (let i = 0; i < count; i += 1) {
      const target = (total * i) / (count - 1);
      while (segment < points.length - 2 && cumulative[segment + 1] < target) segment += 1;
      const a = points[segment];
      const b = points[segment + 1];
      const span = cumulative[segment + 1] - cumulative[segment] || 1e-9;
      const t = Math.max(0, Math.min(1, (target - cumulative[segment]) / span));
      out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
    }
    return out;
  }

  /** Bounding-box-normalised, evenly resampled shape of all strokes. */
  function shapeDescriptor(strokes) {
    const box = shapeBox(strokes);
    return strokes.map((stroke) => resampleShape(stroke, box, SHAPE_SAMPLES));
  }

  /** Symmetric average nearest-point distance between two resampled strokes. */
  function strokeDistance(a, b) {
    if (!a.length || !b.length) return null;
    let total = 0;
    for (const p of a) {
      let best = Infinity;
      for (const q of b) {
        const dx = p[0] - q[0];
        const dy = p[1] - q[1];
        const d = dx * dx + dy * dy;
        if (d < best) best = d;
      }
      total += Math.sqrt(best);
    }
    for (const q of b) {
      let best = Infinity;
      for (const p of a) {
        const dx = q[0] - p[0];
        const dy = q[1] - p[1];
        const d = dx * dx + dy * dy;
        if (d < best) best = d;
      }
      total += Math.sqrt(best);
    }
    return total / (a.length + b.length);
  }

  function shapeDistance(inputShape, templateStrokes) {
    if (!templateStrokes || templateStrokes.length !== inputShape.length) return null;
    const box = shapeBox(templateStrokes);
    let total = 0;
    for (let i = 0; i < inputShape.length; i += 1) {
      const sample = resampleShape(templateStrokes[i], box, SHAPE_SAMPLES);
      const distance = strokeDistance(inputShape[i], sample);
      if (distance === null) return null;
      total += distance;
    }
    return total / inputShape.length;
  }

  /** Convert Hanzi Writer median strokes (1024 grid, y up) into Kai strokes. */
  function parseMedians(medians) {
    if (!Array.isArray(medians) || !medians.length) return null;
    const strokes = [];
    for (const median of medians) {
      if (!Array.isArray(median) || !median.length) continue;
      const stroke = [];
      for (const point of median) {
        if (!Array.isArray(point) || point.length < 2) continue;
        const x = Number(point[0]);
        const y = Number(point[1]);
        if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
        stroke.push([x * 0.25, 256 - y * 0.25]);
      }
      strokes.push(stroke);
    }
    return strokes.length && strokes.every((stroke) => stroke.length) ? strokes : null;
  }

  function fetchJson(url) {
    return new Promise((resolve) => {
      if (typeof window.fetch !== "function") {
        resolve(null);
        return;
      }
      window
        .fetch(url)
        .then((response) => (response.ok ? response.json() : null))
        .then((data) => resolve(data && typeof data === "object" ? data : null))
        .catch(() => resolve(null));
    });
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
    strokeCounts: new Map(),
    templates: new Map(),
    medianIndex: null,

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
              this.strokeCounts = new Map();
              this.templates = new Map();
              this.medianIndex = null;
              for (const entry of data.chars) {
                if (entry && typeof entry[0] === "string") {
                  this.supported.add(entry[0]);
                  if (typeof entry[1] === "number") this.strokeCounts.set(entry[0], entry[1]);
                }
              }
              this.matcher = new window.HanziLookup.Matcher("mmah", MATCH_LOOSENESS);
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

    /** Fetch the bundled Hanzi Writer medians once; resolves to null on failure. */
    loadMedianIndex() {
      if (!this.medianIndex) {
        this.medianIndex = fetchJson(MEDIANS_URL);
      }
      return this.medianIndex;
    },

    /** Resolve (and cache) Hanzi Writer median strokes for a character. */
    loadTemplate(character) {
      let promise = this.templates.get(character);
      if (!promise) {
        promise = this.loadMedianIndex().then((index) =>
          index ? parseMedians(index[character]) : null
        );
        this.templates.set(character, promise);
      }
      return promise;
    },

    /**
     * Reorder HanziLookup's shortlist by combining its score with a geometric
     * distance to Hanzi Writer median strokes.  Falls back to HanziLookup
     * order when the bundled median index is unavailable.
     */
    async rerank(prepared, analyzed, matches, top) {
      const pool = (matches || [])
        .map((item) => ({ character: item.character, score: item.score }))
        .filter((item) => typeof item.character === "string" && item.character.length === 1);
      if (pool.length <= 1) return pool.slice(0, top);
      const index = await this.loadMedianIndex();
      if (!index) return pool.slice(0, top);
      const limited = pool.slice(0, Math.max(top, RERANK_POOL));
      const inputCount = analyzed.analyzedStrokes.length;
      const inputShape = shapeDescriptor(prepared);
      await Promise.all(
        limited.map(async (item) => {
          if (!Number.isFinite(item.score) || item.score <= 0) return;
          if (this.strokeCounts.get(item.character) !== inputCount) return;
          item.template = await this.loadTemplate(item.character);
        })
      );
      const ranked = limited.map((item, rank) => {
        let distance = null;
        if (item.template && item.template.length === inputCount) {
          distance = shapeDistance(inputShape, item.template);
        }
        if (distance === null) {
          distance =
            this.strokeCounts.get(item.character) === inputCount
              ? SHAPE_MISSING_DISTANCE
              : SHAPE_MISMATCH_DISTANCE;
          distance += SHAPE_RANK_STEP * rank;
        }
        return { character: item.character, score: item.score - SHAPE_WEIGHT * distance, rank };
      });
      ranked.sort((a, b) => (b.score - a.score) || (a.rank - b.rank));
      return ranked.slice(0, top).map((item) => ({ character: item.character, score: item.score }));
    },

    /**
     * Recognize a cell drawing.
     * @param {Array<Array<[number, number]>>} strokes strokes in 0..256 coordinates
     * @param {number} limit how many candidates to return
     * @returns {Promise<Array<{character: string, score: number}>>}
     */
    recognize(strokes, limit) {
      const top = limit || 8;
      const format = (matches) =>
        (matches || [])
          .map((item) => ({ character: item.character, score: item.score }))
          .filter((item) => typeof item.character === "string" && item.character.length === 1)
          .slice(0, top);
      return this.ready.then((ok) => {
        if (!ok || !this.matcher || !Array.isArray(strokes) || !strokes.length) return [];
        if (strokes.length > MAX_STROKES) return [];
        // Progressive fallbacks for extremely noisy drawings.
        const attempts = [
          {},
          { forceRadius: 6, eps: 1.0 },
          { forceRadius: 6, eps: 1.4 },
        ];
        for (const attempt of attempts) {
          const prepared = preprocess(strokes, attempt);
          if (!prepared.length) return [];
          let analyzed;
          try {
            analyzed = new window.HanziLookup.AnalyzedCharacter(prepared);
          } catch (analyzeErr) {
            continue;
          }
          if (!analyzed.analyzedStrokes.length) continue;
          if (analyzed.subStrokeCount > MAX_SUBSTROKES) continue;
          let matches = null;
          try {
            // HanziLookup's matcher invokes the callback synchronously.
            this.matcher.match(analyzed, Math.max(top, RERANK_POOL), (list) => {
              matches = list;
            });
          } catch (err) {
            console.warn("Recognition failed:", err);
            return [];
          }
          return this.rerank(prepared, analyzed, matches || [], top).catch((err) => {
            console.warn("Recognition rerank failed:", err);
            return format(matches || []);
          });
        }
        return [];
      });
    },

    /** Exposed for calibration/tests. */
    preprocess,
    noiseScore,
    shapeDescriptor,
    shapeDistance,
  };

  window.Recognizer = Recognizer;
})();
