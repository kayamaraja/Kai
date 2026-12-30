/* Kai core: shared state, fonts, helpers, modal, toasts, routing. */
(function () {
  "use strict";

  const HD = (window.HD = window.HD || {});
  HD.pages = HD.pages || {};

  function detectClientPlatform() {
    const meta = document.querySelector('meta[name="kai-platform"]');
    const raw = (meta && meta.content) || document.documentElement.getAttribute("data-platform") || "";
    return String(raw).trim().toLowerCase() === "android" ? "android" : "windows";
  }

  HD.platform = detectClientPlatform();
  HD.isAndroid = HD.platform === "android";
  document.documentElement.dataset.platform = HD.platform;

  const VIEWS = ["home", "train", "cards", "settings", "decks", "stats"];

  const FONTS = [
    { key: "bahnschrift", label: "Bahnschrift", stack: '"Bahnschrift", "Segoe UI", sans-serif' },
    { key: "segoe", label: "Segoe UI", stack: '"Segoe UI", "Bahnschrift", sans-serif' },
    { key: "calibri", label: "Calibri", stack: '"Calibri", "Segoe UI", sans-serif' },
    { key: "candara", label: "Candara", stack: '"Candara", "Segoe UI", sans-serif' },
    { key: "corbel", label: "Corbel", stack: '"Corbel", "Segoe UI", sans-serif' },
    { key: "franklin", label: "Franklin Gothic Medium", stack: '"Franklin Gothic Medium", "Segoe UI", sans-serif' },
    { key: "trebuchet", label: "Trebuchet MS", stack: '"Trebuchet MS", "Segoe UI", sans-serif' },
    { key: "verdana", label: "Verdana", stack: '"Verdana", "Segoe UI", sans-serif' },
    { key: "tahoma", label: "Tahoma", stack: '"Tahoma", "Segoe UI", sans-serif' },
    { key: "arial", label: "Arial", stack: '"Arial", "Segoe UI", sans-serif' },
    { key: "georgia", label: "Georgia", stack: '"Georgia", "Segoe UI", serif' },
    { key: "palatino", label: "Palatino Linotype", stack: '"Palatino Linotype", "Georgia", serif' },
    { key: "consolas", label: "Consolas", stack: '"Consolas", "Cascadia Mono", monospace' },
    { key: "lucida", label: "Lucida Sans Unicode", stack: '"Lucida Sans Unicode", "Segoe UI", sans-serif' },
  ];

  const THEMES = [
    { key: "violet", label: "Фиолетовый", color: "#8b73f0" },
    { key: "blue", label: "Синий", color: "#5b8def" },
    { key: "teal", label: "Бирюзовый", color: "#2fafa4" },
    { key: "green", label: "Зелёный", color: "#4aad7a" },
    { key: "rose", label: "Розовый", color: "#d9649a" },
    { key: "amber", label: "Янтарный", color: "#cf8d3d" },
  ];

  const state = (HD.state = {
    view: null,
    settings: null,
    recognizerOk: false,
    session: null,
    cards: null,
    cardsQuery: "",
    cardsSort: "default",
    cardsDeckId: null,
    cardsAllDecks: false,
    cardsFilter: "all",
    decks: null,
  });

  const els = (HD.els = {
    view: document.getElementById("view"),
    modalRoot: document.getElementById("modal-root"),
    toastStack: document.getElementById("toast-stack"),
    topStatus: document.getElementById("top-status"),
  });

  HD.pendingTrain = null;
  HD.lastTrain = { type: "writing", mode: "srs", deckId: null };
  HD.lastMode = null;
  HD.routeSeq = 0;
  let modalReturnFocus = null;

  /* ------------------------------------------------------------- helpers */

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => {
      switch (ch) {
        case "&": return "&amp;";
        case "<": return "&lt;";
        case ">": return "&gt;";
        case '"': return "&quot;";
        default: return "&#39;";
      }
    });
  }

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function $$(selector, root) {
    return Array.from((root || document).querySelectorAll(selector));
  }

  function plural(n, forms) {
    const abs = Math.abs(Number(n)) % 100;
    const last = abs % 10;
    if (abs > 10 && abs < 20) return forms[2];
    if (last > 1 && last < 5) return forms[1];
    if (last === 1) return forms[0];
    return forms[2];
  }

  function pluralDays(n) {
    return plural(n, ["день", "дня", "дней"]);
  }

  function formatDateFull(ms) {
    return new Date(ms).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
  }

  function eventKeyChar(event) {
    const code = event.code || "";
    let m = /^Key([A-Z])$/.exec(code);
    if (m) return m[1].toLowerCase();
    m = /^Digit([0-9])$/.exec(code);
    if (m) return m[1];
    m = /^Numpad([0-9])$/.exec(code);
    if (m) return m[1];
    const key = (event.key || "").toLowerCase();
    if (key.length === 1) return key;
    return null;
  }

  /* ------------------------------------------------------------- hotkeys */

  // Every training action with its own button has a rebindable shortcut.
  // Settings store canonical values such as "q", "backspace" or "ctrl+z".
  const HOTKEY_FIELDS = [
    "hotkey_again",
    "hotkey_good",
    "hotkey_word",
    "hotkey_sentence",
    "hotkey_undo_rating",
    "hotkey_hint",
    "hotkey_undo_stroke",
    "hotkey_clear_strokes",
    "hotkey_replay_strokes",
  ];
  const HOTKEY_DEFAULTS = {
    hotkey_again: "q",
    hotkey_good: "e",
    hotkey_word: "r",
    hotkey_sentence: "t",
    hotkey_undo_rating: "ctrl+z",
    hotkey_hint: "h",
    hotkey_undo_stroke: "z",
    hotkey_clear_strokes: "delete",
    hotkey_replay_strokes: "p",
  };
  const HOTKEY_MODIFIERS = ["ctrl", "alt", "shift"];
  const HOTKEY_NAMED_KEYS = [
    "backspace", "delete", "insert", "home", "end", "pageup", "pagedown",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
  ];
  const HOTKEY_CODE_KEYS = {
    Backspace: "backspace",
    Delete: "delete",
    Insert: "insert",
    Home: "home",
    End: "end",
    PageUp: "pageup",
    PageDown: "pagedown",
    Minus: "-",
    Equal: "=",
    BracketLeft: "[",
    BracketRight: "]",
    Backslash: "\\",
    Semicolon: ";",
    Quote: "'",
    Comma: ",",
    Period: ".",
    Slash: "/",
    Backquote: "`",
    NumpadAdd: "+",
    NumpadSubtract: "-",
    NumpadMultiply: "*",
    NumpadDivide: "/",
    NumpadDecimal: ".",
  };

  function hotkeyKeyFromEvent(event) {
    const code = event.code || "";
    let m = /^Key([A-Z])$/.exec(code);
    if (m) return m[1].toLowerCase();
    m = /^Digit([0-9])$/.exec(code);
    if (m) return m[1];
    m = /^Numpad([0-9])$/.exec(code);
    if (m) return m[1];
    m = /^F([0-9]{1,2})$/.exec(code);
    if (m && Number(m[1]) >= 1 && Number(m[1]) <= 12) return "f" + Number(m[1]);
    if (HOTKEY_CODE_KEYS[code]) return HOTKEY_CODE_KEYS[code];
    const key = String(event.key || "").toLowerCase();
    if (key.length === 1) return key;
    return "";
  }

  function validHotkeyKey(key) {
    if (HOTKEY_NAMED_KEYS.indexOf(key) !== -1) return true;
    return key.length === 1 && key !== "+" && !/\s/.test(key);
  }

  function canonicalHotkey(value) {
    const raw = String(value == null ? "" : value).trim().toLowerCase();
    if (!raw) return "";
    if (validHotkeyKey(raw)) return raw;
    if (raw.indexOf("+") === -1) return "";
    const parts = raw.split("+").map((part) => part.trim());
    if (parts.length < 2 || parts.some((part) => !part)) return "";
    const mods = parts.slice(0, -1);
    const key = parts[parts.length - 1];
    if (new Set(mods).size !== mods.length) return "";
    if (mods.some((mod) => HOTKEY_MODIFIERS.indexOf(mod) === -1)) return "";
    if (!validHotkeyKey(key)) return "";
    return HOTKEY_MODIFIERS.filter((mod) => mods.indexOf(mod) !== -1).concat(key).join("+");
  }

  function eventHotkey(event) {
    const key = hotkeyKeyFromEvent(event);
    if (!key || !validHotkeyKey(key)) return "";
    const mods = [];
    if (event.ctrlKey || event.metaKey) mods.push("ctrl");
    if (event.altKey) mods.push("alt");
    if (event.shiftKey) mods.push("shift");
    return canonicalHotkey(mods.concat(key).join("+"));
  }

  function formatHotkey(value) {
    const combo = canonicalHotkey(value) || String(value == null ? "" : value).trim().toLowerCase();
    if (!combo) return "";
    const labels = {
      ctrl: "Ctrl",
      alt: "Alt",
      shift: "Shift",
      backspace: "Backspace",
      delete: "Delete",
      insert: "Insert",
      home: "Home",
      end: "End",
      pageup: "PageUp",
      pagedown: "PageDown",
    };
    return combo.split("+").map((part) => {
      if (labels[part]) return labels[part];
      if (/^f([1-9]|1[0-2])$/.test(part)) return part.toUpperCase();
      return part.length === 1 ? part.toUpperCase() : part;
    }).join("+");
  }

  function hotkeyFor(field, fallback) {
    const settings = state.settings || {};
    const fallbackValue = fallback || HOTKEY_DEFAULTS[field] || "";
    return canonicalHotkey(settings[field]) || canonicalHotkey(fallbackValue);
  }

  function isHotkeyModifierEvent(event) {
    return ["Control", "Alt", "Shift", "Meta", "AltGraph", "OS"].indexOf(String(event.key || "")) !== -1;
  }

  function loadingHtml(text) {
    return '<div class="loading"><span class="spinner"></span><span>' + esc(text) + "</span></div>";
  }

  /* --------------------------------------------------------------- fonts */

  function fontByKey(key) {
    const wanted = String(key || "").toLowerCase();
    return FONTS.find((font) => font.key === wanted) || FONTS[0];
  }

  function applyFont(key) {
    const font = fontByKey(key);
    document.documentElement.dataset.font = font.key;
    try {
      localStorage.setItem("kai-font", font.key);
    } catch (_err) {
      /* ignore */
    }
    return font;
  }

  /* -------------------------------------------------------------- themes */

  function themeByKey(key) {
    const wanted = String(key || "").toLowerCase();
    return THEMES.find((theme) => theme.key === wanted) || THEMES[0];
  }

  function applyTheme(key) {
    const theme = themeByKey(key);
    document.documentElement.dataset.theme = theme.key;
    try {
      localStorage.setItem("kai-theme", theme.key);
    } catch (_err) {
      /* ignore */
    }
    return theme;
  }

  function exampleRate() {
    const raw = state.settings && state.settings.example_rate;
    const value = Number(raw);
    return Number.isFinite(value) && value > 0 ? value : 0.75;
  }

  /* ---------------------------------------------------------------- brush */

  // The brush engines live in static/js/brush.js (the pressure-sensitive
  // perfect-freehand pen plus nine Krita dab brushes); core only re-exports
  // its helpers and constants to the pages.
  const brushLib = window.KaiBrush || {};
  const WRITE_ZOOMS = brushLib.WRITE_ZOOMS || [100, 125, 150, 175, 200, 225, 250, 275, 300];
  const WRITE_FULLSCREEN_SIZES = brushLib.WRITE_FULLSCREEN_SIZES || [0, 800, 1000, 1200, 1400, 1600];
  const BRUSH_STYLES = brushLib.BRUSH_STYLES || [{ key: "pen", label: "Перо" }];
  const DEFAULT_BRUSH_STYLE = brushLib.DEFAULT_BRUSH_STYLE || "pen";
  const BRUSH_SIZE_MIN = brushLib.BRUSH_SIZE_MIN || 20;
  const BRUSH_SIZE_MAX = brushLib.BRUSH_SIZE_MAX || 400;
  const DEFAULT_BRUSH_SIZE = brushLib.DEFAULT_BRUSH_SIZE || 100;
  const BRUSH_OPACITY_MIN = brushLib.BRUSH_OPACITY_MIN || 1;
  const BRUSH_OPACITY_MAX = brushLib.BRUSH_OPACITY_MAX || 100;
  const DEFAULT_BRUSH_OPACITY = brushLib.DEFAULT_BRUSH_OPACITY || 100;
  const brushReady = Promise.resolve(brushLib.ready).catch(() => null);
  const BRUSH_COLORS = brushLib.BRUSH_COLORS || [{ hex: "#ece9f4", label: "Светлый" }];
  const DEFAULT_BRUSH_COLOR = brushLib.DEFAULT_BRUSH_COLOR || "#ece9f4";

  function brushStyleByKey(key) {
    if (typeof brushLib.brushStyleByKey === "function") return brushLib.brushStyleByKey(key);
    return BRUSH_STYLES[0];
  }

  function isBrushReady() {
    return typeof brushLib.isReady === "function" ? !!brushLib.isReady() : true;
  }

  function brushColorByKey(key) {
    if (typeof brushLib.brushColorByKey === "function") return brushLib.brushColorByKey(key);
    const hex = normalizeBrushColor(key);
    return { key: hex, hex, label: "Светлый" };
  }

  function normalizeBrushColor(value) {
    if (typeof brushLib.normalizeBrushColor === "function") return brushLib.normalizeBrushColor(value);
    const raw = String(value === null || value === undefined ? "" : value).trim().toLowerCase();
    return /^#[0-9a-f]{6}$/.test(raw) ? raw : DEFAULT_BRUSH_COLOR;
  }

  function normalizeBrushSize(value) {
    if (typeof brushLib.normalizeBrushSize === "function") return brushLib.normalizeBrushSize(value);
    const num = Number(value);
    return Number.isInteger(num) && num >= BRUSH_SIZE_MIN && num <= BRUSH_SIZE_MAX ? num : DEFAULT_BRUSH_SIZE;
  }

  function effectiveBrushSize(styleKey, size) {
    if (typeof brushLib.effectiveBrushSize === "function") return brushLib.effectiveBrushSize(styleKey, size);
    return normalizeBrushSize(size);
  }

  function normalizeBrushOpacity(value) {
    if (typeof brushLib.normalizeBrushOpacity === "function") return brushLib.normalizeBrushOpacity(value);
    const num = Number(value);
    return Number.isInteger(num) && num >= BRUSH_OPACITY_MIN && num <= BRUSH_OPACITY_MAX ? num : DEFAULT_BRUSH_OPACITY;
  }

  /* ---------------------------------------------------------- draw sound */

  // Drawing clicks live in static/js/sound.js (bundled short clicks played
  // once on pointerdown); off by default, volume 0..100 %, two variants.
  const soundLib = window.KaiSound || {};
  const DEFAULT_DRAW_SOUND = typeof soundLib.DEFAULT_DRAW_SOUND === "boolean"
    ? soundLib.DEFAULT_DRAW_SOUND
    : false;
  const DRAW_SOUND_VOLUME_MIN = Number.isInteger(soundLib.DRAW_SOUND_VOLUME_MIN) ? soundLib.DRAW_SOUND_VOLUME_MIN : 0;
  const DRAW_SOUND_VOLUME_MAX = Number.isInteger(soundLib.DRAW_SOUND_VOLUME_MAX) ? soundLib.DRAW_SOUND_VOLUME_MAX : 100;
  const DEFAULT_DRAW_SOUND_VOLUME = Number.isInteger(soundLib.DEFAULT_DRAW_SOUND_VOLUME)
    ? soundLib.DEFAULT_DRAW_SOUND_VOLUME
    : 80;
  const DEFAULT_DRAW_SOUND_STYLE = typeof soundLib.DEFAULT_DRAW_SOUND_STYLE === "string"
    ? soundLib.DEFAULT_DRAW_SOUND_STYLE
    : "soft_wood";
  const DRAW_SOUND_STYLES = (Array.isArray(soundLib.DRAW_SOUND_STYLE_KEYS) && soundLib.DRAW_SOUND_STYLES
    ? soundLib.DRAW_SOUND_STYLE_KEYS.map((key) => Object.assign({ key: key }, soundLib.DRAW_SOUND_STYLES[key] || {}))
    : [
        { key: "soft_wood", label: "Мягкий деревянный клик", hint: "Мягкий деревянный щелчок от zenosounds (по умолчанию)" },
        { key: "menu_click", label: "Щелчок кнопки меню", hint: "Короткий щелчок кнопки меню от Christopherderp (CC0)" },
      ]
  ).map((item) => ({
    key: item.key,
    label: item.label || item.key,
    hint: item.hint || "",
  }));

  function normalizeDrawSound(value) {
    if (typeof soundLib.normalizeDrawSound === "function") return !!soundLib.normalizeDrawSound(value);
    if (typeof value === "boolean") return value;
    return DEFAULT_DRAW_SOUND;
  }

  function normalizeDrawSoundStyle(value) {
    if (typeof soundLib.normalizeDrawSoundStyle === "function") return soundLib.normalizeDrawSoundStyle(value);
    if (typeof value === "string") {
      const raw = value.trim().toLowerCase();
      if (DRAW_SOUND_STYLES.some((item) => item.key === raw)) return raw;
    }
    return DEFAULT_DRAW_SOUND_STYLE;
  }

  function drawSoundStyleByKey(value) {
    const key = normalizeDrawSoundStyle(value);
    return DRAW_SOUND_STYLES.find((item) => item.key === key) || DRAW_SOUND_STYLES[0];
  }

  function normalizeDrawSoundVolume(value) {
    if (typeof soundLib.normalizeDrawSoundVolume === "function") return soundLib.normalizeDrawSoundVolume(value);
    if (typeof value === "boolean" || value === null || value === undefined) return DEFAULT_DRAW_SOUND_VOLUME;
    const raw = typeof value === "string" ? value.trim() : value;
    if (raw === "") return DEFAULT_DRAW_SOUND_VOLUME;
    const num = typeof raw === "number" ? raw : Number(raw);
    return Number.isInteger(num) && num >= DRAW_SOUND_VOLUME_MIN && num <= DRAW_SOUND_VOLUME_MAX
      ? num
      : DEFAULT_DRAW_SOUND_VOLUME;
  }

  function drawSoundStart(value, volume, style) {
    if (!normalizeDrawSound(value) || typeof soundLib.start !== "function") return false;
    try {
      return !!soundLib.start(true, normalizeDrawSoundVolume(volume), normalizeDrawSoundStyle(style));
    } catch (_err) {
      return false;
    }
  }

  function drawSoundEnd(value) {
    if (typeof soundLib.end !== "function") return;
    try {
      soundLib.end(value === undefined ? undefined : normalizeDrawSound(value));
    } catch (_err) { /* ignore */ }
  }

  // Deterministic per-stroke seed: cell, stroke index and the first point
  // only, so the live stroke and its replay after pointerup, undo or resize
  // always produce the same random dabs.
  function seedForStroke(cellIndex, strokeIndex, points) {
    if (typeof brushLib.seedForStroke === "function") return brushLib.seedForStroke(cellIndex, strokeIndex, points);
    let h = 2166136261 >>> 0;
    const mix = (v) => {
      h ^= (v >>> 0);
      h = Math.imul(h, 16777619) >>> 0;
    };
    mix((Number(cellIndex) || 0) + 1);
    mix(((Number(strokeIndex) || 0) + 1) * 2654435761);
    const first = points && points.length ? points[0] : null;
    if (first) {
      mix(Math.round(Number(first[0]) * 16));
      mix(Math.round(Number(first[1]) * 16));
      mix(Math.round(Number(first[2] !== undefined ? first[2] : 0.5) * 1000));
    }
    return h >>> 0;
  }

  function createStrokeRenderer() {
    if (typeof brushLib.createStrokeRenderer === "function") return brushLib.createStrokeRenderer();
    return null;
  }

  function drawBrushStroke(ctx, pts, styleKey, colorValue, options) {
    if (typeof brushLib.drawBrushStroke === "function") {
      brushLib.drawBrushStroke(ctx, pts, styleKey, colorValue, options);
      return;
    }
    if (!pts || !pts.length) return;
    const opts = options || {};
    const size = normalizeBrushSize(opts.size);
    const opacity = normalizeBrushOpacity(opts.opacity);
    ctx.save();
    ctx.globalAlpha = opacity / 100;
    ctx.strokeStyle = normalizeBrushColor(colorValue);
    ctx.fillStyle = ctx.strokeStyle;
    ctx.lineWidth = 9 * (size / 100);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i += 1) ctx.lineTo(pts[i][0], pts[i][1]);
    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0][0], pts[0][1], 4.5 * (size / 100), 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.stroke();
    }
    ctx.restore();
  }

  function brushPreviewPoints() {
    if (typeof brushLib.previewStrokePoints === "function") return brushLib.previewStrokePoints();
    const pts = [];
    for (let i = 0; i <= 48; i += 1) {
      const t = i / 48;
      pts.push([14 + t * 212, 35 + Math.sin(t * Math.PI * 1.55 - 0.45) * 15 - t * 5]);
    }
    return pts;
  }

  function brushPreviewLayout(styleKey, size, canvasW, canvasH) {
    if (typeof brushLib.previewLayout === "function") {
      return brushLib.previewLayout(styleKey, size, canvasW, canvasH);
    }
    const width = Number(canvasW) || 480;
    const height = Number(canvasH) || 144;
    return {
      mode: "pen",
      a: width / 240,
      d: height / 72,
      tx: 0,
      ty: 0,
      points: brushPreviewPoints(),
    };
  }

  function writeZoomValue() {
    const raw = Number(state.settings && state.settings.write_zoom);
    return WRITE_ZOOMS.indexOf(raw) !== -1 ? raw : 100;
  }

  function fullscreenSizeOption(value) {
    const raw = Number(value);
    return WRITE_FULLSCREEN_SIZES.indexOf(raw) !== -1 ? raw : 0;
  }

  function writeFullscreenSizeValue() {
    return fullscreenSizeOption(state.settings && state.settings.write_fullscreen_size);
  }

  /* --------------------------------------------------------------- toasts */

  function showToast(message, type) {
    const stack = els.toastStack;
    if (!stack) return;
    const node = document.createElement("div");
    node.className = "toast" + (type === "ok" ? " is-ok" : type === "error" ? " is-error" : "");
    node.textContent = message;
    stack.appendChild(node);
    setTimeout(() => {
      node.classList.add("is-leaving");
      setTimeout(() => node.remove(), 220);
    }, 3200);
  }

  /* --------------------------------------------------------------- audio */

  const SAY_ICON =
    '<svg viewBox="0 0 24 24" aria-hidden="true">' +
      '<path d="M4 9.5v5h3.5L12 18V6L7.5 9.5H4z"/>' +
      '<path d="M15.5 8.8a4.6 4.6 0 0 1 0 6.4"/>' +
      '<path d="M18.4 6a8.6 8.6 0 0 1 0 12"/>' +
    "</svg>";

  let audioEntry = null;

  function audioFailed(entry) {
    if (audioEntry !== entry) return;
    audioEntry = null;
    if (entry.button) entry.button.classList.remove("is-playing");
    showToast("Не удалось воспроизвести аудио.", "error");
  }

  function stopAudio() {
    if (!audioEntry) return;
    const entry = audioEntry;
    audioEntry = null;
    if (entry.button) entry.button.classList.remove("is-playing");
    try { entry.el.pause(); } catch (_err) { /* ignore */ }
  }

  // Plays one recording at a time; clicking the same item again restarts it.
  // options.rate slows down or speeds up playback (used for sentence audio).
  function playAudio(url, button, key, options) {
    if (!url) return;
    const opts = options || {};
    const rawRate = Number(opts.rate);
    const rate = Number.isFinite(rawRate) && rawRate > 0 ? rawRate : 1;
    const applyRate = (el) => {
      try { el.playbackRate = rate; } catch (_err) { /* ignore */ }
    };
    const current = audioEntry;
    if (current && current.key === key && current.url === url) {
      try {
        current.el.currentTime = 0;
        applyRate(current.el);
        if (button && button !== current.button) {
          if (current.button) current.button.classList.remove("is-playing");
          current.button = button;
        }
        if (current.button) current.button.classList.add("is-playing");
        const replay = current.el.play();
        if (replay && typeof replay.catch === "function") replay.catch(() => audioFailed(current));
        return;
      } catch (_err) { /* recreate below */ }
    }
    stopAudio();
    const el = new Audio(url);
    el.preload = "auto";
    applyRate(el);
    const entry = { el, url, key, button: button || null };
    audioEntry = entry;
    el.addEventListener("ended", () => {
      if (audioEntry === entry) {
        audioEntry = null;
        if (entry.button) entry.button.classList.remove("is-playing");
      }
    });
    el.addEventListener("error", () => audioFailed(entry));
    if (entry.button) entry.button.classList.add("is-playing");
    try {
      const started = el.play();
      if (started && typeof started.catch === "function") started.catch(() => audioFailed(entry));
    } catch (_err) {
      audioFailed(entry);
    }
  }

  /* ---------------------------------------------------------------- modal */

  function closeModal(restoreFocus) {
    const root = els.modalRoot;
    if (!root) return;
    const had = !!root.firstElementChild;
    root.innerHTML = "";
    document.body.classList.remove("modal-open");
    const target = modalReturnFocus;
    modalReturnFocus = null;
    if (had && restoreFocus !== false && target && document.contains(target) && typeof target.focus === "function") {
      try { target.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
    }
  }

  function mountModal(html) {
    closeModal(false);
    const root = els.modalRoot;
    modalReturnFocus = document.activeElement;
    root.innerHTML = html;
    document.body.classList.add("modal-open");
    const backdrop = root.firstElementChild;
    if (!backdrop) return;
    backdrop.addEventListener("mousedown", (event) => {
      if (event.target === backdrop) closeModal();
    });
    $$("[data-close-modal]", backdrop).forEach((btn) => btn.addEventListener("click", () => closeModal()));
    const focusTarget =
      backdrop.querySelector("[data-autofocus]") ||
      backdrop.querySelector(".modal-body input, .modal-body textarea, .modal-body select") ||
      backdrop.querySelector("button");
    if (focusTarget) {
      setTimeout(() => {
        try { focusTarget.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
      }, 25);
    }
  }

  function openHelp() {
    const desktopSections = [
      [
        "Главная",
        "Сначала выберите вариант тренировки: <b>Anki/Quizlet</b> (флеш-карточки: иероглифы → перевод) или <b>Writing</b> (рисование иероглифов), затем колоду. В Anki/Quizlet на шаге колоды можно импортировать новую колоду из файла Anki <code>.apkg</code>. Кнопки на главной нажимаются клавишами <kbd>1</kbd>–<kbd>9</kbd> по их номерам; <kbd>Esc</kbd> возвращает на шаг назад. Переключение вкладок не сбрасывает текущую тренировку: при возврате на «Тренировку» открывается та же карточка, фаза и введённый ответ; на задание влияет только последний выбранный режим — Anki/Quizlet или Writing.",
      ],
      [
        "Anki/Quizlet",
        "Флеш-карточки: на лицевой стороне иероглифы, компактное поле «Пиньинь» и кнопка «Показать ответ» с подсказкой <kbd>Space/Enter</kbd> под надписью: <kbd>Enter</kbd> в поле отправляет форму, <kbd>Пробел</kbd> и <kbd>Enter</kbd> в поле или вне его открывают ответ. Пробел в поле пиньиня не вводится — пробелы не нужны, пиньинь можно писать слитно (<code>ni3hao3</code>). Иероглифы на лице кликабельны только после нажатия на замочек рядом с ними: по умолчанию состав закрыт, нажмите замочек — и клик по иероглифу откроет его состав. После показа правильного ответа замочек открывается автоматически; на следующей карточке иероглифы снова заблокированы. На обороте — перевод по-русски, наглядное сравнение «Ваш ответ» и «Правильный ответ» (введённый пиньинь не пропадает), вердикт по нему (для пустого ответа достаточно пометки «не введён» в сравнении), произношение, контекст и оценки. Кнопки с иконкой динамика (произношение слова и предложения) показывают только иконку и свою горячую клавишу (по умолчанию <kbd>R</kbd> и <kbd>T</kbd>), без текста; подсказка появляется при наведении, а клавиши можно переназначить в «Настройках». Затем оцените себя: «Снова» или «Хорошо». Прогресс Anki/Quizlet хранится отдельно от Writing.",
      ],
      [
        "Writing",
        "Прочитайте слово по-русски, нарисуйте иероглифы в клетках мышью, пальцем или стилусом и введите пиньинь. Пробел в поле не вводится; <kbd>Пробел</kbd> или <kbd>Enter</kbd> вне кнопок показывают ответ (в поле <kbd>Enter</kbd> проверяет ответ). Кнопка «Подсказка» показывает в клетках бледный образец нужных иероглифов по одной черте: каждое нажатие открывает ровно одну следующую черту (первое — первую, второе — вторую и т. д.), автопоказа по таймеру нет. Когда все черты открыты, кнопка становится неактивной; после проверки или показа ответа подсказка гаснет. Клавиша <kbd>H</kbd> (по умолчанию; когда фокус не в поле пиньиня) делает то же, что и «Подсказка», — открывает следующую черту. Кнопка с иконкой разворачивания открывает поле для письма на весь экран: клетки максимально увеличиваются под размер экрана (для длинных слов — сеткой), а повторное нажатие (или Esc) возвращает обычный вид. Масштаб клеток (от 100% до 300%) и размер клеток в полноэкранном режиме (по размеру экрана или 800–1600 px) выбираются в «Настройках» в разделе «Письмо» и сразу применяются к тренировке; там же выбирается кисть — «Перо» (прежняя тонкая линия с лёгким нажимом, повторяющая нажим стилуса и скорость движения) или одна из девяти кистей, перенесённых из Krita 4 (Wet Bristles Rough, Wet Bristles, Charcoal Pencil Thin, Chalk Soft, Chalk Grainy, Dry Textured Creases, Dry Brushing, Bristles-5 Flat, Bristles-4 Glaze), её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%), а также цвет кисти — один из четырёх базовых или любой свой через палитру. Здесь же переключателем включается «Звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено); для него выбирается один из двух звуков («Мягкий деревянный клик» или «Щелчок кнопки меню») и громкость (от 0% до 100%). Отменить последнюю нарисованную черту можно кнопкой «Отменить» или клавишей <kbd>Z</kbd> (по умолчанию; когда фокус не в поле пиньиня; пока поле пиньиня в фокусе, <kbd>Z</kbd> вводится как обычная буква, а <kbd>Backspace</kbd> удаляет символы). Кнопка «Очистить» (до проверки) и «Повторить» на показанном ответе тоже имеют настраиваемые горячие клавиши (по умолчанию <kbd>Delete</kbd> и <kbd>P</kbd>); все они меняются в «Настройках» и показаны прямо на кнопках. Нажмите «Проверить» или <kbd>Enter</kbd> — кнопка «Проверить» работает и с пустым полем пиньиня (тогда в вердикте будет «Пиньинь: не введён»). Затем оцените себя: «Снова» или «Хорошо». После проверки или показа ответа нажмите кнопку с иконкой динамика или её горячую клавишу (по умолчанию <kbd>R</kbd>, меняется в «Настройках»), чтобы услышать произношение слова (в стартовой колоде HSK 1 записи взяты из словаря zhonga.ru, в остальных встроенных колодах — из исходных колод HSKStory; озвучены все 10 898 слов). Если в «Настройках» включён переключатель «Автоматически озвучивать слово после показа ответа», слово проигрывается само сразу после проверки или показа ответа (по умолчанию выключено). Прогресс Writing хранится отдельно от Anki/Quizlet.",
      ],
      [
        "Контекст",
        "Рядом с правильным ответом показывается предложение из исходной колоды Anki, где встречается слово, его пиньинь, перевод и озвучка предложения. Кнопка с иконкой динамика проигрывает запись предложения, а её горячая клавиша (по умолчанию <kbd>T</kbd>, меняется в «Настройках») указана прямо на кнопке; текстовой подписи у кнопки нет. Маленькая кнопка с иконкой zhonga.ru открывает поиск этого предложения на zhonga.ru. В настройках можно включить «Скрывать перевод предложения под спойлером» — тогда перевод в блоке «Контекст» не виден, пока не нажать на спойлер (повторное нажатие снова прячет перевод). Отдельный переключатель «Скрывать пиньинь предложения под спойлером» так же прячет пиньинь контекста до нажатия на его спойлер; оба спойлера работают независимо. Изучаемое слово в предложении выделено одним общим кликабельным блоком: нажатие открывает состав сразу всех его иероглифов в одном окне; остальные иероглифы предложения открываются по одному. Во всех встроенных колодах контекст, перевод и записи примеров есть у каждого слова. Скорость озвучки предложений настраивается в разделе «Настройки» (0,5×, 0,75× или 1×).",
      ],
      [
        "Состав иероглифа",
        "Нажмите на любой иероглиф в ответе, в предложении-контексте или в списке карточек — откроется окно с его частями (графемами), их расположением, пиньинем и значением; повторяющиеся значения не дублируются. Нажатие на выделенное слово в контексте показывает состав всех его иероглифов сразу. Нажимайте на части, чтобы раскрыть их состав глубже; стрелка «Назад» возвращает на уровень выше. Данные о составе — из словаря Make Me a Hanzi (лицензия LGPLv3).",
      ],
      [
        "Пиньинь",
        "Тоны: <kbd>1</kbd>–<kbd>4</kbd>, нейтральный тон — <kbd>5</kbd> или <kbd>0</kbd>. Цифра после гласной сразу превращается в знак тона: <code>ni3</code> → <code>nǐ</code>. Вместо <code>ü</code> можно писать <code>u</code> (она приравнена к <code>ü</code>: <code>nu3</code> → <code>nǔ</code> подходит для <code>nǚ</code>), <code>v</code> или <code>u:</code>. Писать можно слитно, без пробелов: <code>yi1xia4</code> или <code>yīxià</code> засчитывается так же, как <code>yī xià</code>. Проверка строгая, тоны обязательны; регистр букв, пробелы и апострофы не важны.",
      ],
      [
        "Оценки",
        "Планировщик повторяет дефолтную настройку Анки для двух кнопок (Again/Good, SM-2) без случайного разброса интервалов. Новая карточка и карточка в обучении проходят шаги 1 минута → 10 минут: «Снова» возвращает на первый шаг (1 минута) и в конец текущей сессии, «Хорошо» переводит на следующий шаг, а с последнего шага выпускает в повторение с интервалом 1 день. В повторении «Хорошо» увеличивает интервал по формуле Анки с учётом лёгкости (старт 2.5), половины просроченных дней, минимального роста и максимума 36 500 дней. «Снова» в повторении снижает лёгкость на 0.2 (не ниже 1.3), засчитывает срыв и переводит карточку в повторное изучение на 10 минут с запасным интервалом 1 день; «Хорошо» на этом шаге возвращает её в повторение с этим интервалом. Карточки обучения и повторного изучения в списке показываются как «Изучается». Просроченные изучаемые, повторно изучаемые и повторяемые карточки идут первыми, затем все новые; их порядок задаётся настройкой «Порядок карточек». Расписание и статусы Anki/Quizlet и Writing независимы: одна и та же карточка может быть новой в одном режиме и изучаемой или повторяемой в другом. Последнюю оценку можно отменить: <kbd>Ctrl+Z</kbd> (пока отмена оценки не переназначена, также работает <kbd>Z</kbd>, если клавиша Z не назначена другому действию — по умолчанию она занята отменой последнего штриха Writing) или видимая кнопка «Отменить оценку» в верхней панели тренировки возвращает оценённую карточку с показанным ответом и её прежний прогресс (кнопка «Отменить последнюю оценку» с той же клавишей есть и на экране «Готово»); каждое следующее нажатие отменяет предыдущую оценку, а запись об отменённой оценке удаляется из истории. Пока в поле ввода пиньиня есть текст, горячие клавиши тренировки не срабатывают: <kbd>Ctrl+Z</kbd>, <kbd>Z</kbd> и <kbd>Backspace</kbd> работают как обычные отмена и редактирование текста. В пустом поле пиньиня <kbd>Ctrl+Z</kbd> (или другая назначенная клавиша или сочетание отмены оценки, кроме обычной буквы) срабатывает как в тренировке; обычные буквы в поле просто вводятся — поэтому <kbd>Z</kbd> отменяет последний штрих Writing вне поля, но в поле пиньиня (пустом или с текстом) вводит букву. На показанном ответе настраиваемые клавиши прослушивания (по умолчанию <kbd>R</kbd> — слово, <kbd>T</kbd> — предложение) проигрывают озвучку; их можно переназначить в «Настройках». Дневные лимиты задаются в «Настройках»: «Новых карточек в день» и «Повторений в день» (0 — без ограничения, по умолчанию 0). Лимиты общие для всех колод внутри режима (Writing и Anki/Quizlet считаются отдельно) и действуют на локальный календарный день; изучаемые и повторно изучаемые карточки всегда доступны сверх лимита. Когда лимит исчерпан, вместо очереди показывается экран «На сегодня всё» с кнопкой «Продолжить сверх лимита» — она открывает тренировку без ограничений до конца сессии. Карточка, у которой срывов не меньше порога трудных карточек (по умолчанию 8), получает бейдж «Трудная»; если такая карточка снова получает «Снова» в состоянии повторения, она автоматически откладывается в этом режиме и возвращается в очередь только после возврата в разделе «Карточки».",
      ],
      [
        "Статистика",
        "Вкладка «Статистика» в боковом меню собирает историю оценок: всего повторений и за сегодня, серию дней подряд, точность по пиньиню и иероглифам, отдельные сводки Writing и Anki/Quizlet, график активности за 7, 30 или 90 дней, разбивку по колодам (новые, изучается, повторение, отложенные и число оценок) и список последних оценок. Отменённая оценка исчезает из истории и статистики.",
      ],
      [
        "Колоды и импорт",
        "В разделе «Колоды» хранятся все колоды: встроенные HSKStory (HSK 1, HSK 2, HSK 3, HSK 4, HSK 5, HSK 6, HSK 7–9 — всего 10 898 слов с русскими переводами, примерами и озвучкой; работают офлайн) и импортированные. Импортировать колоду из файла Anki <code>.apkg</code> можно на странице «Колоды» или на главной в режиме Anki/Quizlet (кнопка «Импортировать колоду»). Поля «иероглифы», «пиньинь», «перевод», «пример» и аудио определяются автоматически; записи сохраняются на диск. Файл до 150 МБ: перед импортом проверяются число записей архива, распакованный объём, размер базы, число заметок и медиафайлов — повреждённые и аномальные архивы отклоняются с понятной ошибкой. Неподходящие карточки (без пиньиня, длиннее 6 иероглифов, с иероглифами вне базы распознавания) пропускаются — их список показывается после импорта. Новый формат Anki <code>collection.anki21b</code> (zstd) пока не поддерживается: переэкспортируйте колоду с совместимостью со старыми версиями Anki. Для Writing импорт пока недоступен — только выбор колоды. Импортированную колоду можно удалить вместе с её карточками, прогрессом, историей и аудиофайлами — кнопкой «Удалить» на странице «Колоды», кнопкой «Удалить колоду» в окне «Подробнее» или прямо на шаге выбора колоды на главной; встроенную удалить нельзя.",
      ],
      [
        "Карточки",
        "Список слов выбранной колоды с поиском и сортировкой по статусу: по порядку (№), по статусу Writing или Anki/Quizlet (новые → повторение и наоборот). Клик по заголовку Writing или Anki/Quizlet в таблице переключает сортировку по этому статусу (новые → повторение → обратно). В селекторе колод есть «Все колоды» — сквозной список и поиск по всем колодам сразу с колонкой «Колода»; кнопки сброса и добавления доступны только для выбранной колоды. Поиск ищет по слову, иероглифам, пиньиню (с тонами, цифрами или без тонов) и номеру; несколько слов через пробел должны совпасть все (фраза в кавычках ищется целиком), буквы ё и е не различаются, совпадения подсвечиваются. Фильтр оставляет карточки с выбранным статусом Writing или Anki/Quizlet: новые, изучается, повторение, отложенные или трудные. Клавиша / или Ctrl+F переводит фокус в поиск, Esc очищает поиск и фильтр, крестик в поле очищает поиск. У каждого слова показаны два независимых статуса: для Writing и для Anki/Quizlet; подсказка при наведении на бейдж статуса показывает срок, интервал, число оценок, срывов и лёгкость. Нажмите значок динамика рядом с иероглифами, чтобы прослушать слово, или на иероглиф — чтобы увидеть его состав. Можно добавлять, изменять и удалять карточки. Изменение иероглифов или пиньиня сбрасывает прогресс карточки в обоих режимах и очищает контекст. Кнопки «Сбросить Writing» и «Сбросить Anki» возвращают в состояние «Новая» карточки выбранной колоды только для своего режима и очищают только его расписание; статусы второго режима, карточки, контекст и аудио сохраняются. Кнопка «Отложить» под статусом режима исключает карточку из тренировок этого режима (бейдж «Отложена»), не меняя её расписание и второй режим; кнопка «Вернуть» возвращает карточку в очередь. Бейдж «Трудная» показывает, что число срывов достигло порога из настроек. Сброс статусов режима и изменение иероглифов или пиньиня возвращают отложенные карточки.",
      ],
      [
        "Распознавание",
        "Иероглифы распознаются офлайн в браузере по нарисованным штрихам (HanziLookup, 9507 упрощённых иероглифов). Если нужный иероглиф первый среди кандидатов — «Распознано», если в топ-5 — «Похоже на», иначе — «Не распознано». Итоговую оценку всегда ставите вы.",
      ],
      [
        "Настройки",
        "Все изменения сохраняются автоматически сразу после изменения настройки — кнопка «Сохранить» не нужна. Кнопка «По умолчанию» сбрасывает все настройки к исходным значениям и сразу сохраняет их. Шрифт применяется ко всему интерфейсу. «Цвет темы» меняет акцент оформления (фиолетовый, синий, бирюзовый, зелёный, розовый или янтарный). «Порядок карточек» задаёт порядок карточек в тренировке: в случайном порядке (по умолчанию), с начала или с конца списка. «Скорость озвучки предложений» регулирует темп записей контекста: 0,5×, 0,75× (по умолчанию) или 1×. Переключатель «Скрывать перевод предложения под спойлером» прячет перевод в блоке «Контекст» до нажатия на спойлер (по умолчанию выключен). Переключатель «Скрывать пиньинь предложения под спойлером» отдельно прячет пиньинь контекста до нажатия на спойлер (по умолчанию выключен). Переключатель «Автоматически озвучивать слово после показа ответа» проигрывает произношение слова сразу после нажатия «Показать ответ» или проверки/показа ответа в Writing (по умолчанию выключен). В разделе «Письмо» выбираются «Масштаб поля для письма» (от 100% до 300%), «Размер поля на весь экран» (по размеру экрана или 800, 1000, 1200, 1400, 1600 px), кисть — «Перо» или одна из девяти кистей, перенесённых из Krita 4 (Wet Bristles Rough, Wet Bristles, Charcoal Pencil Thin, Chalk Soft, Chalk Grainy, Dry Textured Creases, Dry Brushing, Bristles-5 Flat, Bristles-4 Glaze), её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%), а также «Цвет кисти» — четыре базовых цвета или любой свой через палитру, и «Звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено), выбор звука («Мягкий деревянный клик» или «Щелчок кнопки меню») и громкость (от 0% до 100%). Под настройками показан «Предпросмотр кисти». «Новых карточек в день» и «Повторений в день» ограничивают число новых и повторяемых карточек за локальный день (0 — без ограничения); «Порог трудных карточек» задаёт число срывов, после которого карточка помечается «Трудная» и автоматически откладывается при очередном «Снова» в повторении (по умолчанию 8). В разделе «Горячие клавиши» переназначаются все действия тренировки: «Снова», «Хорошо», «Прослушать слово», «Прослушать предложение», «Отменить оценку» (по умолчанию <kbd>Ctrl+Z</kbd>), «Подсказка Writing» (<kbd>H</kbd>), «Отменить последний штрих Writing» (<kbd>Z</kbd>), «Очистить все клетки Writing» (<kbd>Delete</kbd>) и «Повторить порядок черт Writing» (<kbd>P</kbd>). Нажмите на клавишу и введите новую или сочетание с <kbd>Ctrl</kbd>, <kbd>Alt</kbd>, <kbd>Shift</kbd>: учитывается физическая клавиша, поэтому русская раскладка не мешает, <kbd>Esc</kbd> — отмена. Две настройки не могут совпадать; стандартные <kbd>Enter</kbd>, <kbd>Пробел</kbd>, <kbd>Esc</kbd> и цифры выбора на главной остаются прежними. Назначенные клавиши показываются прямо на кнопках тренировки.",
      ],
      [
        "Обновления",
        "В разделе «Настройки» на панели «Обновление приложения» показана текущая версия Kai и кнопка «Проверить обновления»: приложение обращается к последнему релизу на GitHub и сравнивает версии. Если вышла новая версия, её можно скачать прямо из приложения (с проверкой контрольной суммы SHA-256) и установить: в установленной версии для Windows Kai закроется, сохранит резервную копию заменяемых файлов, обновит файлы программы (папка <code>data</code> с базой, прогрессом и настройками не трогается) и запустится заново; если заменить файлы не удалось, прежние файлы автоматически восстанавливаются из резервной копии, а в версии для Android откроется системный установщик APK. Переключатель «Автообновление» включает автоматическую проверку, загрузку и установку новой версии при запуске приложения; если предыдущая попытка установки не завершилась, автообновление на время приостанавливается, чтобы не зацикливаться, и обновление можно установить вручную. В приложении для Android обновление может скачиваться по частям (дельтой): загружаются только изменения между установленной и новой версией APK, после чего APK восстанавливается из установленной копии и проверяется по SHA-256; если патч недоступен или не подошёл, скачивается полный APK. После установки новой версии старые загруженные обновления и устаревшие файлы веб-интерфейса удаляются, чтобы приложение не разрасталось. В версии для Windows при запуске и после обновления также удаляются временные копии и недокачанные архивы, а файлы прошлых версий, которых больше нет в новом релизе, вычищаются по списку файлов релиза; импортированное аудио колод, загруженные данные иероглифов и папка <code>data</code> сохраняются. В браузерной или исходной версии автоматическая установка недоступна — панель предложит открыть страницу релиза на GitHub.",
      ],
      [
        "Данные",
        "В разделе «Настройки» ниже формы собраны резервные копии и экспорт карточек. Кнопка «Создать резервную копию» сохраняет в папку <code>backups</code> рядом с базой архив <code>kai-backup-….zip</code>: согласованную базу данных (все карточки, прогресс, история и настройки), аудио импортированных колод и <code>manifest.json</code> с размерами и контрольными суммами SHA-256. Копию можно скачать, удалить или восстановить. Перед восстановлением Kai проверяет архив (пути, манифест, контрольные суммы, целостность SQLite), автоматически сохраняет текущие базу и медиа отдельной копией, заменяет базу и аудио импортированных колод и перезагружает интерфейс; старые копии <code>.db</code> (только база) тоже доступны для восстановления — их аудио не затрагивается. Для экспорта выберите колоду или «Все колоды» и нажмите «Экспортировать в CSV»: файл в UTF-8 с разделителем «;» (открывается в Excel) сохраняется в папку <code>exports</code> рядом с базой. В таблице 24 колонки: колода, номер, слово, иероглифы, пиньинь, пример, его пиньинь и перевод, а также для Writing и Anki/Quizlet — статус, срок, интервал, лёгкость, число повторов, срывов, признак «отложена» и признак «трудная». Файлы экспорта можно скачать или удалить.",
      ],
    ];
    const androidOverrides = HD.isAndroid
      ? {
          "Главная":
            "Сначала выберите вариант тренировки: <b>Anki/Quizlet</b> (флеш-карточки: иероглифы → перевод) или <b>Writing</b> (рисование иероглифов), затем колоду. В Anki/Quizlet на шаге колоды можно импортировать новую колоду из файла Anki <code>.apkg</code>. Кнопка «Назад» возвращает на предыдущий шаг. Переключение вкладок не сбрасывает текущую тренировку: при возврате на «Тренировку» открывается та же карточка, фаза и введённый ответ; на задание влияет только последний выбранный режим — Anki/Quizlet или Writing.",
          "Anki/Quizlet":
            "Флеш-карточки: на лицевой стороне иероглифы, компактное поле «Пиньинь» и кнопка «Показать ответ». Пробелы в пиньине не нужны — пиньинь можно писать слитно (<code>ni3hao3</code>). Иероглифы на лице кликабельны только после нажатия на замочек рядом с ними: по умолчанию состав закрыт, нажмите замочек — и нажатие на иероглиф откроет его состав. После показа правильного ответа замочек открывается автоматически; на следующей карточке иероглифы снова заблокированы. На обороте — перевод по-русски, наглядное сравнение «Ваш ответ» и «Правильный ответ» (введённый пиньинь не пропадает), вердикт по нему (для пустого ответа достаточно пометки «не введён» в сравнении), произношение, контекст и оценки. Кнопки с иконкой динамика (произношение слова и предложения) показывают только иконку, без текста. Если в настройках включена автоозвучка, слово проигрывается само сразу после нажатия «Показать ответ». Затем оцените себя: «Снова» или «Хорошо». Прогресс Anki/Quizlet хранится отдельно от Writing.",
          "Writing":
            "Прочитайте слово по-русски, нарисуйте иероглифы пальцем или стилусом в клетках и введите пиньинь. Пробелы в поле не нужны. Кнопка «Проверить» проверяет ответ (она работает и с пустым полем пиньиня — тогда в вердикте будет «Пиньинь: не введён») и показывает правильный ответ. Кнопка «Подсказка» показывает в клетках бледный образец нужных иероглифов по одной черте: каждое нажатие открывает ровно одну следующую черту (первое — первую, второе — вторую и т. д.), автопоказа по таймеру нет. Когда все черты открыты, кнопка становится неактивной; после проверки или показа ответа подсказка гаснет. Кнопка с иконкой разворачивания открывает поле для письма на весь экран: клетки максимально увеличиваются под экран, а повторное нажатие возвращает обычный вид. Масштаб клеток (от 100% до 300%) и размер клеток в полноэкранном режиме (по размеру экрана или 800–1600 px) выбираются в «Настройках» в разделе «Письмо»; там же выбираются кисть — «Перо» или одна из девяти кистей из Krita 4, её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%), а также цвет кисти — один из четырёх базовых или любой свой через палитру. Здесь же переключателем включается «Звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено); для него выбирается один из двух звуков («Мягкий деревянный клик» или «Щелчок кнопки меню») и громкость (от 0% до 100%). Отменить последнюю нарисованную черту можно кнопкой «Отменить», очистить все клетки — кнопкой «Очистить» (или крестиком в отдельной клетке). После проверки или показа ответа нажмите кнопку с иконкой динамика, чтобы услышать произношение слова (в стартовой колоде HSK 1 записи взяты из словаря zhonga.ru, в остальных встроенных колодах — из исходных колод HSKStory; озвучены все 10 898 слов). Если в «Настройках» включён переключатель «Автоматически озвучивать слово после показа ответа», слово проигрывается само сразу после проверки или показа ответа (по умолчанию выключено). Затем оцените себя: «Снова» или «Хорошо». Прогресс Writing хранится отдельно от Anki/Quizlet.",
          "Контекст":
            "Рядом с правильным ответом показывается предложение из исходной колоды Anki, где встречается слово, его пиньинь, перевод и озвучка предложения. Кнопка с иконкой динамика проигрывает запись предложения; текстовой подписи у кнопки нет. Маленькая кнопка с иконкой zhonga.ru открывает поиск этого предложения на zhonga.ru. В настройках можно включить «Скрывать перевод предложения под спойлером» — тогда перевод в блоке «Контекст» не виден, пока не нажать на спойлер (повторное нажатие снова прячет перевод). Отдельный переключатель «Скрывать пиньинь предложения под спойлером» так же прячет пиньинь контекста до нажатия на его спойлер; оба спойлера работают независимо. Изучаемое слово в предложении выделено одним общим кликабельным блоком: нажатие открывает состав сразу всех его иероглифов в одном окне; остальные иероглифы предложения открываются по одному. Во всех встроенных колодах контекст, перевод и записи примеров есть у каждого слова. Скорость озвучки предложений настраивается в разделе «Настройки» (0,5×, 0,75× или 1×).",
          "Пиньинь":
            "Тоны можно вводить цифрами 1–4 после гласной (нейтральный тон — 5 или 0): цифра сразу превращается в знак тона, <code>ni3</code> → <code>nǐ</code>. Вместо <code>ü</code> можно писать <code>u</code> (она приравнена к <code>ü</code>: <code>nu3</code> → <code>nǔ</code> подходит для <code>nǚ</code>), <code>v</code> или <code>u:</code>. Писать можно слитно, без пробелов: <code>yi1xia4</code> или <code>yīxià</code> засчитывается так же, как <code>yī xià</code>. Проверка строгая, тоны обязательны; регистр букв, пробелы и апострофы не важны.",
          "Оценки":
            "Планировщик повторяет дефолтную настройку Анки для двух кнопок (Again/Good, SM-2) без случайного разброса интервалов. Новая карточка и карточка в обучении проходят шаги 1 минута → 10 минут: «Снова» возвращает на первый шаг (1 минута) и в конец текущей сессии, «Хорошо» переводит на следующий шаг, а с последнего шага выпускает в повторение с интервалом 1 день. В повторении «Хорошо» увеличивает интервал по формуле Анки с учётом лёгкости (старт 2.5), половины просроченных дней, минимального роста и максимума 36 500 дней. «Снова» в повторении снижает лёгкость на 0.2 (не ниже 1.3), засчитывает срыв и переводит карточку в повторное изучение на 10 минут с запасным интервалом 1 день; «Хорошо» на этом шаге возвращает её в повторение с этим интервалом. Карточки обучения и повторного изучения в списке показываются как «Изучается». Просроченные изучаемые, повторно изучаемые и повторяемые карточки идут первыми, затем все новые; их порядок задаётся настройкой «Порядок карточек». Расписание и статусы Anki/Quizlet и Writing независимы: одна и та же карточка может быть новой в одном режиме и изучаемой или повторяемой в другом. Последнюю оценку можно отменить видимой кнопкой «Отменить оценку» в верхней панели тренировки: она возвращает оценённую карточку с показанным ответом и её прежний прогресс (кнопка «Отменить последнюю оценку» есть и на экране «Готово»); каждое следующее нажатие отменяет предыдущую оценку, а запись об отменённой оценке удаляется из истории. Дневные лимиты задаются в «Настройках»: «Новых карточек в день» и «Повторений в день» (0 — без ограничения, по умолчанию 0). Лимиты общие для всех колод внутри режима (Writing и Anki/Quizlet считаются отдельно) и действуют на локальный календарный день; изучаемые и повторно изучаемые карточки всегда доступны сверх лимита. Когда лимит исчерпан, вместо очереди показывается экран «На сегодня всё» с кнопкой «Продолжить сверх лимита» — она открывает тренировку без ограничений до конца сессии. Карточка, у которой срывов не меньше порога трудных карточек (по умолчанию 8), получает бейдж «Трудная»; если такая карточка снова получает «Снова» в состоянии повторения, она автоматически откладывается в этом режиме и возвращается в очередь только после возврата в разделе «Карточки».",
          "Карточки": desktopSections
            .find(([title]) => title === "Карточки")[1]
            .replace(
              "Клавиша / или Ctrl+F переводит фокус в поиск, Esc очищает поиск и фильтр, крестик в поле очищает поиск.",
              "Крестик в поле очищает поиск и фильтр."
            ),
          "Настройки":
            "Все изменения сохраняются автоматически сразу после изменения настройки — кнопка «Сохранить» не нужна. Кнопка «По умолчанию» сбрасывает все настройки к исходным значениям и сразу сохраняет их. Шрифт применяется ко всему интерфейсу. «Цвет темы» меняет акцент оформления (фиолетовый, синий, бирюзовый, зелёный, розовый или янтарный). «Порядок карточек» задаёт порядок карточек в тренировке: в случайном порядке (по умолчанию), с начала или с конца списка. «Скорость озвучки предложений» регулирует темп записей контекста: 0,5×, 0,75× (по умолчанию) или 1×. Переключатель «Скрывать перевод предложения под спойлером» прячет перевод в блоке «Контекст» до нажатия на спойлер (по умолчанию выключен). Переключатель «Скрывать пиньинь предложения под спойлером» отдельно прячет пиньинь контекста до нажатия на спойлер (по умолчанию выключен). Переключатель «Автоматически озвучивать слово после показа ответа» проигрывает произношение слова сразу после нажатия «Показать ответ» или проверки/показа ответа в Writing (по умолчанию выключен). В разделе «Письмо» выбираются «Масштаб поля для письма» (от 100% до 300%), «Размер поля на весь экран» (по размеру экрана или 800, 1000, 1200, 1400, 1600 px), кисть — «Перо» или одна из девяти кистей, перенесённых из Krita 4 (Wet Bristles Rough, Wet Bristles, Charcoal Pencil Thin, Chalk Soft, Chalk Grainy, Dry Textured Creases, Dry Brushing, Bristles-5 Flat, Bristles-4 Glaze), её толщина (от 20% до 400%; 100% — стандартный размер выбранной кисти, у каждой кисти своя шкала) и непрозрачность (от 1% до 100%), а также «Цвет кисти» — четыре базовых цвета или любой свой через палитру, и «Звук рисования» — короткий щелчок при нажатии на клетку (по умолчанию выключено), выбор звука («Мягкий деревянный клик» или «Щелчок кнопки меню») и громкость (от 0% до 100%). Под настройками показан «Предпросмотр кисти». «Новых карточек в день» и «Повторений в день» ограничивают число новых и повторяемых карточек за локальный день (0 — без ограничения); «Порог трудных карточек» задаёт число срывов, после которого карточка помечается «Трудная» и автоматически откладывается при очередном «Снова» в повторении (по умолчанию 8).",
          "Обновления":
            "В разделе «Настройки» на панели «Обновление приложения» показана текущая версия Kai и кнопка «Проверить обновления»: приложение обращается к последнему релизу на GitHub и сравнивает версии. Если вышла новая версия, её можно скачать прямо из приложения (с проверкой контрольной суммы SHA-256) и установить: в версии для Android откроется системный установщик APK. Обновление может скачиваться по частям (дельтой): загружаются только изменения между установленной и новой версией APK, после чего APK восстанавливается из установленной копии и проверяется по SHA-256; если патч недоступен или не подошёл, скачивается полный APK. После установки новой версии старые загруженные обновления и устаревшие файлы веб-интерфейса удаляются, чтобы приложение не разрасталось. В версии для Windows при запуске и после обновления также удаляются временные копии и недокачанные архивы, а файлы прошлых версий, которых больше нет в новом релизе, вычищаются по списку файлов релиза; импортированное аудио колод, загруженные данные иероглифов и папка <code>data</code> сохраняются. Переключатель «Автообновление» включает автоматическую проверку, загрузку и установку новой версии при запуске приложения; если предыдущая попытка установки не завершилась, автообновление на время приостанавливается, чтобы не зацикливаться, и обновление можно установить вручную.",
        }
      : null;
    const sections = desktopSections.map(([title, text]) => [
      title,
      androidOverrides && androidOverrides[title] ? androidOverrides[title] : text,
    ]);
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal help-modal" role="dialog" aria-modal="true" aria-labelledby="help-title">' +
          '<div class="modal-head"><h2 id="help-title">Справка</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            sections.map(([title, text]) =>
              '<section class="help-section"><h3>' + esc(title) + "</h3><p>" + text + "</p></section>"
            ).join("") +
          "</div>" +
        "</div>" +
      "</div>";
    mountModal(html);
  }

  /* ------------------------------------------------------------------ api */

  async function api(path, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    const isForm = typeof FormData !== "undefined" && opts.body instanceof FormData;
    if (opts.body !== undefined && typeof opts.body !== "string" && !isForm) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    opts.headers = headers;
    const response = await fetch(path, opts);
    let data = null;
    try { data = await response.json(); } catch (_err) { /* ignore */ }
    if (!response.ok) {
      const error = new Error((data && data.error) || "Ошибка сервера (" + response.status + ")");
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  /* ---------------------------------------------------------- recognizer */

  function setRecognizerStatus(stateName) {
    const el = els.topStatus;
    if (!el) return;
    el.dataset.state = stateName;
    const text = document.getElementById("status-text");
    const labels = {
      loading: "Распознавание…",
      ready: "Распознавание готово",
      error: "Распознавание недоступно",
    };
    if (text) text.textContent = labels[stateName] || "";
    el.title =
      stateName === "ready"
        ? "Распознавание иероглифов готово (офлайн)"
        : stateName === "error"
          ? "Не удалось загрузить базу распознавания mmah.json"
          : "Загружаем базу распознавания…";
  }

  /* -------------------------------------------------------------- routing */

  function parseHash() {
    const match = /^#\/([a-z]+)/.exec(location.hash || "");
    return match && VIEWS.includes(match[1]) ? match[1] : "home";
  }

  function updateNav(view) {
    $$(".nav-item").forEach((tab) => {
      const active = tab.dataset.view === view;
      tab.classList.toggle("is-active", active);
      if (active) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    });
  }

  function renderError(error) {
    els.view.classList.remove("is-home");
    els.view.innerHTML =
      '<section class="error-state">' +
        '<div class="error-mark" aria-hidden="true">!</div>' +
        "<h1>Не удалось загрузить раздел</h1>" +
        "<p>" + esc(error && error.message ? error.message : "Неизвестная ошибка") + "</p>" +
        '<button type="button" class="btn btn-primary" id="retry-view">Повторить</button>' +
      "</section>";
    const btn = document.getElementById("retry-view");
    if (btn) btn.addEventListener("click", () => enterView(state.view || "home"));
  }

  async function enterView(view) {
    if (!VIEWS.includes(view)) view = "home";
    const seq = ++HD.routeSeq;
    stopAudio();
    if (state.view === "train" && view !== "train") {
      // The running session survives tab switches: returning to «Тренировка»
      // restores the same card, phase, typed pinyin and strokes.
      if (HD.pages.train && typeof HD.pages.train.leave === "function") HD.pages.train.leave();
    }
    state.view = view;
    updateNav(view);
    closeModal(false);
    els.view.classList.toggle("is-home", view === "home");
    els.view.scrollTop = 0;
    const page = HD.pages[view];
    if (!page || typeof page.enter !== "function") {
      renderError(new Error("Раздел не зарегистрирован: " + view));
      return;
    }
    try {
      await page.enter(seq);
    } catch (err) {
      if (seq === HD.routeSeq) renderError(err);
    }
  }

  function navigate(view) {
    if (!VIEWS.includes(view)) view = "home";
    const target = "#/" + view;
    if (view === state.view && view === "train" && state.session && state.session.current) return;
    if (location.hash === target) {
      enterView(view);
      return;
    }
    location.hash = target;
  }

  function normalizeTrainParams(params) {
    const p = params || {};
    const deckNumber = p.deckId === null || p.deckId === undefined || p.deckId === "" ? null : Number(p.deckId);
    return {
      type: p.type === "anki" ? "anki" : "writing",
      mode: p.mode === "free" ? "free" : "srs",
      deckId: Number.isFinite(deckNumber) && deckNumber > 0 ? deckNumber : null,
      ignoreLimits: p.ignoreLimits === true || p.ignoreLimits === 1 || p.ignoreLimits === "1",
    };
  }

  function openTraining(params) {
    const normalized = normalizeTrainParams(params);
    HD.pendingTrain = normalized;
    HD.lastTrain = normalized;
    HD.lastMode = normalized.type;
    state.session = null;
    navigate("train");
  }

  function boot() {
    $$(".nav-item").forEach((tab) => {
      tab.addEventListener("click", () => navigate(tab.dataset.view));
    });
    const brand = document.querySelector(".brand");
    if (brand) brand.addEventListener("click", () => navigate("home"));
    const help = document.getElementById("help-btn");
    if (help) help.addEventListener("click", openHelp);

    window.addEventListener("hashchange", () => {
      enterView(parseHash());
    });

    document.addEventListener("keydown", (event) => {
      if (els.modalRoot && els.modalRoot.firstElementChild) {
        if (event.key === "Escape") {
          event.preventDefault();
          closeModal();
        }
        return;
      }
      if (HD.isAndroid) return;
      if (state.view === "train" && HD.pages.train && HD.pages.train.handleKeydown) {
        HD.pages.train.handleKeydown(event);
      } else if (state.view === "home" && HD.pages.home && HD.pages.home.handleKeydown) {
        HD.pages.home.handleKeydown(event);
      } else if (state.view === "cards" && HD.pages.cards && HD.pages.cards.handleKeydown) {
        HD.pages.cards.handleKeydown(event);
      }
    });

    applyFont(document.documentElement.dataset.font || "bahnschrift");
    applyTheme(document.documentElement.dataset.theme || "violet");
    api("/api/settings")
      .then((settings) => {
        state.settings = settings;
        applyFont(settings.font);
        applyTheme(settings.theme);
      })
      .catch(() => { /* defaults stay in place */ });

    setRecognizerStatus("loading");
    window.Recognizer.init().then((ok) => {
      state.recognizerOk = ok;
      setRecognizerStatus(ok ? "ready" : "error");
      if (!ok) showToast("Не удалось загрузить базу распознавания иероглифов.", "error");
    });

    if (HD.update && typeof HD.update.boot === "function") HD.update.boot();

    const initial = parseHash();
    if (location.hash !== "#/" + initial) {
      try {
        history.replaceState(null, "", "#/" + initial);
      } catch (_err) {
        location.hash = "#/" + initial;
      }
    }
    enterView(initial);
  }

  Object.assign(HD, {
    FONTS, THEMES, SAY_ICON, WRITE_ZOOMS, WRITE_FULLSCREEN_SIZES, BRUSH_STYLES, BRUSH_COLORS,
    DEFAULT_BRUSH_STYLE, DEFAULT_BRUSH_COLOR, DEFAULT_DRAW_SOUND,
    DRAW_SOUND_VOLUME_MIN, DRAW_SOUND_VOLUME_MAX, DEFAULT_DRAW_SOUND_VOLUME,
    DRAW_SOUND_STYLES, DEFAULT_DRAW_SOUND_STYLE,
    BRUSH_SIZE_MIN, BRUSH_SIZE_MAX, DEFAULT_BRUSH_SIZE,
    BRUSH_OPACITY_MIN, BRUSH_OPACITY_MAX, DEFAULT_BRUSH_OPACITY,
    brushReady, isBrushReady,
    normalizeDrawSound, normalizeDrawSoundStyle, drawSoundStyleByKey,
    normalizeDrawSoundVolume, drawSoundStart, drawSoundEnd,
    esc, $, $$, plural, pluralDays, formatDateFull, eventKeyChar, loadingHtml,
    HOTKEY_FIELDS, HOTKEY_DEFAULTS, canonicalHotkey, eventHotkey, formatHotkey, hotkeyFor,
    isHotkeyModifierEvent,
    fontByKey, applyFont, themeByKey, applyTheme, exampleRate,
    brushStyleByKey, brushColorByKey, normalizeBrushColor, brushPreviewPoints, drawBrushStroke,
    brushPreviewLayout, normalizeBrushSize, normalizeBrushOpacity, effectiveBrushSize, seedForStroke, createStrokeRenderer,
    writeZoomValue, fullscreenSizeOption, writeFullscreenSizeValue,
    showToast, playAudio, stopAudio, closeModal,
    mountModal, openHelp, api, setRecognizerStatus, renderError, enterView, navigate, normalizeTrainParams,
    openTraining, boot,
  });
})();
