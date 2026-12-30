/* Settings: interface font and rating hotkeys. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, $$, loadingHtml } = HD;
  const DEFAULTS = {
    theme: "violet",
    font: "bahnschrift",
    hotkey_again: "q",
    hotkey_good: "e",
    hotkey_word: "r",
    hotkey_sentence: "t",
    hotkey_undo_rating: "ctrl+z",
    hotkey_hint: "h",
    hotkey_undo_stroke: "z",
    hotkey_clear_strokes: "delete",
    hotkey_replay_strokes: "p",
    card_order: "random",
    example_rate: 0.75,
    context_spoiler: false,
    context_spoiler_pinyin: false,
    auto_pronounce: false,
    write_zoom: 100,
    write_fullscreen_size: 0,
    brush_style: HD.DEFAULT_BRUSH_STYLE,
    brush_size: HD.DEFAULT_BRUSH_SIZE,
    brush_opacity: HD.DEFAULT_BRUSH_OPACITY,
    brush_color: "#ece9f4",
    draw_sound: HD.DEFAULT_DRAW_SOUND,
    draw_sound_style: HD.DEFAULT_DRAW_SOUND_STYLE,
    draw_sound_volume: HD.DEFAULT_DRAW_SOUND_VOLUME,
    auto_update: false,
    new_limit: 0,
    review_limit: 0,
    leech_threshold: 8,
  };
  const LIMIT_MAX = 9999;
  const LEECH_MIN = 1;
  const LEECH_MAX = 99;
  const WRITE_ZOOM_LABELS = {
    100: "100% — обычный",
    125: "125%",
    150: "150% — крупнее",
    175: "175%",
    200: "200% — крупный",
    225: "225%",
    250: "250% — очень крупный",
    275: "275%",
    300: "300% — максимальный",
  };
  const FULLSCREEN_SIZE_LABELS = {
    0: "По размеру экрана",
    800: "800 × 800 px",
    1000: "1000 × 1000 px",
    1200: "1200 × 1200 px",
    1400: "1400 × 1400 px",
    1600: "1600 × 1600 px",
  };
  const CARD_ORDERS = [
    { key: "random", label: "В случайном порядке" },
    { key: "forward", label: "С начала" },
    { key: "reverse", label: "С конца" },
  ];
  const EXAMPLE_RATES = [
    { value: 0.5, label: "0,5× — медленно" },
    { value: 0.75, label: "0,75× — спокойно" },
    { value: 1, label: "1× — обычная" },
  ];
  // Order matches the server: duplicate-key errors name the first colliding
  // pair in this order.
  const HOTKEYS = [
    { key: "hotkey_again", label: "Снова", aria: "Клавиша оценки «Снова»" },
    { key: "hotkey_good", label: "Хорошо", aria: "Клавиша оценки «Хорошо»" },
    { key: "hotkey_word", label: "Прослушать слово", aria: "Клавиша «Прослушать слово»" },
    { key: "hotkey_sentence", label: "Прослушать предложение", aria: "Клавиша «Прослушать предложение»" },
    { key: "hotkey_undo_rating", label: "Отменить оценку", aria: "Клавиша «Отменить оценку»" },
    { key: "hotkey_hint", label: "Подсказка Writing", aria: "Клавиша «Подсказка Writing»" },
    { key: "hotkey_undo_stroke", label: "Отменить последний штрих Writing", aria: "Клавиша «Отменить последний штрих Writing»" },
    { key: "hotkey_clear_strokes", label: "Очистить все клетки Writing", aria: "Клавиша «Очистить все клетки Writing»" },
    { key: "hotkey_replay_strokes", label: "Повторить порядок черт Writing", aria: "Клавиша «Повторить порядок черт Writing»" },
  ];

  function rateOption(value) {
    const num = Number(value);
    return EXAMPLE_RATES.find((item) => Math.abs(item.value - num) < 1e-6) || EXAMPLE_RATES.find((item) => item.value === DEFAULTS.example_rate);
  }

  function intOption(value, fallback, min, max) {
    const num = Number(value);
    if (!Number.isInteger(num) || num < min || num > max) return fallback;
    return num;
  }

  function zoomOption(value) {
    const num = Number(value);
    return HD.WRITE_ZOOMS.indexOf(num) !== -1 ? num : DEFAULTS.write_zoom;
  }

  function fullscreenSizeOption(value) {
    const num = Number(value);
    return HD.WRITE_FULLSCREEN_SIZES.indexOf(num) !== -1 ? num : DEFAULTS.write_fullscreen_size;
  }

  function parseCountInput(input) {
    const raw = String(input && input.value !== undefined ? input.value : "").trim();
    if (!/^\d+$/.test(raw)) return null;
    const num = Number(raw);
    return Number.isSafeInteger(num) ? num : null;
  }

  function formatInt(value) {
    return String(Number(value) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  }

  function versionLine() {
    const meta = document.querySelector('meta[name="kai-version"]');
    const version = meta && meta.content ? String(meta.content).trim() : "";
    return version ? "Kai · версия " + version : "Kai";
  }

  function formatBytes(value) {
    const num = Number(value) || 0;
    if (num < 1024) return num + " Б";
    const kb = num / 1024;
    if (kb < 1024) return (kb < 10 ? kb.toFixed(1).replace(".", ",") : String(Math.round(kb))) + " КБ";
    return (kb / 1024).toFixed(1).replace(".", ",") + " МБ";
  }

  function formatStamp(ms) {
    const d = new Date(Number(ms) || 0);
    const pad = (v) => String(v).padStart(2, "0");
    return (
      pad(d.getDate()) + "." + pad(d.getMonth() + 1) + "." + d.getFullYear() +
      " " + pad(d.getHours()) + ":" + pad(d.getMinutes())
    );
  }

  function setDataMessage(el, message, kind) {
    if (!el) return;
    if (!message) {
      el.hidden = true;
      el.textContent = "";
      el.className = "data-message";
      return;
    }
    el.textContent = message;
    el.className = "data-message" + (kind ? " is-" + kind : "");
    el.hidden = false;
  }

  function renderSettings(resources, initialNotice) {
    const view = HD.els.view;
    const data = resources || {};
    let backupState = { backups: data.backups && data.backups.backups ? data.backups.backups : [], dir: (data.backups && data.backups.dir) || "" };
    let exportState = { exports: data.exports && data.exports.exports ? data.exports.exports : [], dir: (data.exports && data.exports.dir) || "" };
    const decks = Array.isArray(data.decks) ? data.decks : [];
    const settings = Object.assign({}, DEFAULTS, HD.state.settings || {});
    const savedRate = rateOption(settings.example_rate);
    const hotkeys = {};
    HOTKEYS.forEach((item) => {
      hotkeys[item.key] = HD.canonicalHotkey(settings[item.key]) || DEFAULTS[item.key];
    });
    const pending = {
      theme: HD.themeByKey(settings.theme).key,
      font: HD.fontByKey(settings.font).key,
      hotkey_again: hotkeys.hotkey_again,
      hotkey_good: hotkeys.hotkey_good,
      hotkey_word: hotkeys.hotkey_word,
      hotkey_sentence: hotkeys.hotkey_sentence,
      hotkey_undo_rating: hotkeys.hotkey_undo_rating,
      hotkey_hint: hotkeys.hotkey_hint,
      hotkey_undo_stroke: hotkeys.hotkey_undo_stroke,
      hotkey_clear_strokes: hotkeys.hotkey_clear_strokes,
      hotkey_replay_strokes: hotkeys.hotkey_replay_strokes,
      card_order: CARD_ORDERS.some((item) => item.key === settings.card_order)
        ? settings.card_order
        : DEFAULTS.card_order,
      example_rate: savedRate.value,
      context_spoiler: settings.context_spoiler === true,
      context_spoiler_pinyin: settings.context_spoiler_pinyin === true,
      auto_pronounce: settings.auto_pronounce === true,
      write_zoom: zoomOption(settings.write_zoom),
      write_fullscreen_size: fullscreenSizeOption(settings.write_fullscreen_size),
      brush_style: HD.brushStyleByKey(settings.brush_style).key,
      brush_size: HD.normalizeBrushSize(settings.brush_size),
      brush_opacity: HD.normalizeBrushOpacity(settings.brush_opacity),
      brush_color: HD.brushColorByKey(settings.brush_color).hex,
      draw_sound: HD.normalizeDrawSound(settings.draw_sound),
      draw_sound_style: HD.normalizeDrawSoundStyle(settings.draw_sound_style),
      draw_sound_volume: HD.normalizeDrawSoundVolume(settings.draw_sound_volume),
      auto_update: settings.auto_update === true,
      new_limit: intOption(settings.new_limit, DEFAULTS.new_limit, 0, LIMIT_MAX),
      review_limit: intOption(settings.review_limit, DEFAULTS.review_limit, 0, LIMIT_MAX),
      leech_threshold: intOption(settings.leech_threshold, DEFAULTS.leech_threshold, LEECH_MIN, LEECH_MAX),
    };
    let capturing = null;
    let saving = false;
    let queuedSave = false;
    let editRev = 0;
    let saveTimer = null;
    let pendingToast = "";

    const fontOptions = HD.FONTS.map((font) =>
      '<option value="' + esc(font.key) + '"' + (font.key === pending.font ? " selected" : "") + ">" + esc(font.label) + "</option>"
    ).join("");
    const themeOptions = HD.THEMES.map((theme) =>
      '<option value="' + esc(theme.key) + '"' + (theme.key === pending.theme ? " selected" : "") + ">" + esc(theme.label) + "</option>"
    ).join("");
    const orderOptions = CARD_ORDERS.map((item) =>
      '<option value="' + esc(item.key) + '"' + (item.key === pending.card_order ? " selected" : "") + ">" + esc(item.label) + "</option>"
    ).join("");
    const rateOptions = EXAMPLE_RATES.map((item) =>
      '<option value="' + esc(String(item.value)) + '"' + (item.value === pending.example_rate ? " selected" : "") + ">" + esc(item.label) + "</option>"
    ).join("");
    const zoomOptions = HD.WRITE_ZOOMS.map((value) =>
      '<option value="' + value + '"' + (value === pending.write_zoom ? " selected" : "") + ">" + esc(WRITE_ZOOM_LABELS[value] || value + "%") + "</option>"
    ).join("");
    const fullscreenSizeOptions = HD.WRITE_FULLSCREEN_SIZES.map((value) =>
      '<option value="' + value + '"' + (value === pending.write_fullscreen_size ? " selected" : "") + ">" + esc(FULLSCREEN_SIZE_LABELS[value] || value + " px") + "</option>"
    ).join("");
    const customBrush = HD.BRUSH_COLORS.every((item) => item.hex !== pending.brush_color);
    const brushSwatches = HD.BRUSH_COLORS.map((item) =>
      '<button type="button" class="brush-swatch' + (item.hex === pending.brush_color ? " is-active" : "") + '" data-brush-color="' + esc(item.hex) + '"' +
        ' role="radio" aria-checked="' + (item.hex === pending.brush_color ? "true" : "false") + '"' +
        ' aria-label="Цвет кисти: ' + esc(item.label) + '" title="' + esc(item.label) + ' · ' + esc(item.hex) + '" style="--swatch:' + esc(item.hex) + '">' +
        '<span class="brush-swatch-dot" aria-hidden="true"></span>' +
      "</button>"
    ).join("");
    const brushStyleOptions = HD.BRUSH_STYLES.map((item) =>
      '<option value="' + esc(item.key) + '"' + (item.key === pending.brush_style ? " selected" : "") + ">" + esc(item.label) + "</option>"
    ).join("");
    const drawSoundOptions = HD.DRAW_SOUND_STYLES.map((item) =>
      '<option value="' + esc(item.key) + '"' + (item.key === pending.draw_sound_style ? " selected" : "") + ">" + esc(item.label) + "</option>"
    ).join("");
    const hotkeysHtml = HD.isAndroid
      ? ""
      : '<div class="settings-heading">Горячие клавиши</div>' +
        HOTKEYS.map((item) =>
          '<div class="setting-row hotkey-field" data-key="' + esc(item.key) + '">' +
            '<div class="setting-label">' + esc(item.label) + ' <span class="conflict-note">— клавиши совпадают</span></div>' +
            '<button type="button" class="hotkey-btn" data-capture="' + esc(item.key) + '" aria-label="' + esc(item.aria) + '">' + esc(HD.formatHotkey(pending[item.key])) + "</button>" +
          "</div>"
        ).join("");

    view.innerHTML =
      '<div class="page settings-page">' +
        '<div class="page-head"><h1>Настройки</h1></div>' +
        '<form id="settings-form" novalidate>' +
          '<div class="settings-heading">Интерфейс</div>' +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-font">Шрифт</label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-font" class="select-input" aria-label="Шрифт интерфейса">' + fontOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="font-preview" id="font-preview" aria-hidden="true">' +
            '<span class="fp-name">Kai</span>' +
            '<span class="fp-hanzi" lang="zh">开</span>' +
            '<span class="fp-sample">Слово · nǐ hǎo</span>' +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label theme-label" for="set-theme"><span class="theme-dot" id="theme-dot" aria-hidden="true"></span>Цвет темы</label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-theme" class="select-input" aria-label="Цвет темы интерфейса">' + themeOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="settings-heading">Письмо</div>' +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-write-zoom">Масштаб поля для письма<span class="setting-hint">Размер клеток в тренировке Writing: от 100% до 300%</span></label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-write-zoom" class="select-input" aria-label="Масштаб поля для письма">' + zoomOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-write-fullscreen-size">Размер поля на весь экран<span class="setting-hint">Клетки в полноэкранном режиме: по размеру экрана (максимально) или точный размер в пикселях</span></label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-write-fullscreen-size" class="select-input" aria-label="Размер поля для письма на весь экран">' + fullscreenSizeOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-brush-style">Кисть<span class="setting-hint" id="brush-style-hint">' + esc(HD.brushStyleByKey(pending.brush_style).hint || "") + "</span></label>" +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-brush-style" class="select-input" aria-label="Кисть">' + brushStyleOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-brush-size">Толщина кисти<span class="setting-hint">От 20% до 400%; 100% — стандартный размер выбранной кисти</span></label>' +
            '<div class="setting-control brush-range-control">' +
              '<input id="set-brush-size" class="brush-range" type="range" min="' + HD.BRUSH_SIZE_MIN + '" max="' + HD.BRUSH_SIZE_MAX + '" step="1" value="' + pending.brush_size + '" aria-label="Толщина кисти, проценты">' +
              '<input id="set-brush-size-num" class="num-input brush-num-input" type="number" inputmode="numeric" min="' + HD.BRUSH_SIZE_MIN + '" max="' + HD.BRUSH_SIZE_MAX + '" step="1" autocomplete="off" aria-label="Толщина кисти, проценты" value="' + pending.brush_size + '">' +
              '<span class="brush-range-unit">%</span>' +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-brush-opacity">Непрозрачность кисти<span class="setting-hint">От 1% до 100%</span></label>' +
            '<div class="setting-control brush-range-control">' +
              '<input id="set-brush-opacity" class="brush-range" type="range" min="' + HD.BRUSH_OPACITY_MIN + '" max="' + HD.BRUSH_OPACITY_MAX + '" step="1" value="' + pending.brush_opacity + '" aria-label="Непрозрачность кисти, проценты">' +
              '<input id="set-brush-opacity-num" class="num-input brush-num-input" type="number" inputmode="numeric" min="' + HD.BRUSH_OPACITY_MIN + '" max="' + HD.BRUSH_OPACITY_MAX + '" step="1" autocomplete="off" aria-label="Непрозрачность кисти, проценты" value="' + pending.brush_opacity + '">' +
              '<span class="brush-range-unit">%</span>' +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<div class="setting-label" id="brush-color-label">Цвет кисти<span class="setting-hint">Базовые цвета или любой свой через палитру</span></div>' +
            '<div class="setting-control">' +
              '<div class="brush-color-picker">' +
                '<div class="brush-swatches" id="brush-swatches" role="radiogroup" aria-labelledby="brush-color-label">' + brushSwatches + "</div>" +
                '<label class="brush-custom' + (customBrush ? " is-active" : "") + '" id="brush-custom" title="Выбрать свой цвет">' +
                  '<input type="color" id="set-brush-color-custom" class="brush-color-input" value="' + esc(pending.brush_color) + '" aria-label="Свой цвет кисти">' +
                  '<span class="brush-custom-text">Свой цвет</span>' +
                "</label>" +
                '<span class="brush-color-value" id="brush-color-value">' + esc(pending.brush_color.toUpperCase()) + "</span>" +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="brush-preview-row">' +
            '<span class="setting-label">Предпросмотр кисти</span>' +
            '<div class="brush-preview-box" aria-hidden="true"><canvas id="brush-preview" width="480" height="144"></canvas></div>' +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-draw-sound">Звук рисования<span class="setting-hint" id="draw-sound-hint">Короткий щелчок при нажатии на клетку (по умолчанию выключен)</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-draw-sound" class="switch-input" type="checkbox" role="switch" aria-label="Звук рисования"' + (pending.draw_sound ? " checked" : "") + ">" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-draw-sound-style">Звук нажатия<span class="setting-hint" id="draw-sound-style-hint">' + esc(HD.drawSoundStyleByKey(pending.draw_sound_style).hint || "") + "</span></label>" +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-draw-sound-style" class="select-input" aria-label="Звук нажатия при рисовании">' + drawSoundOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-draw-sound-volume">Громкость звука рисования<span class="setting-hint">От 0% до 100%</span></label>' +
            '<div class="setting-control brush-range-control">' +
              '<input id="set-draw-sound-volume" class="brush-range" type="range" min="' + HD.DRAW_SOUND_VOLUME_MIN + '" max="' + HD.DRAW_SOUND_VOLUME_MAX + '" step="1" value="' + pending.draw_sound_volume + '" aria-label="Громкость звука рисования, проценты">' +
              '<input id="set-draw-sound-volume-num" class="num-input brush-num-input" type="number" inputmode="numeric" min="' + HD.DRAW_SOUND_VOLUME_MIN + '" max="' + HD.DRAW_SOUND_VOLUME_MAX + '" step="1" autocomplete="off" aria-label="Громкость звука рисования, проценты" value="' + pending.draw_sound_volume + '">' +
              '<span class="brush-range-unit">%</span>' +
            "</div>" +
          "</div>" +
          '<div class="settings-heading">Тренировка</div>' +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-order">Порядок карточек</label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-order" class="select-input" aria-label="Порядок карточек в тренировке">' + orderOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-example-rate">Скорость озвучки предложений</label>' +
            '<div class="setting-control">' +
              '<div class="select-wrap">' +
                '<select id="set-example-rate" class="select-input" aria-label="Скорость озвучки предложений">' + rateOptions + "</select>" +
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
              "</div>" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-context-spoiler">Скрывать перевод предложения под спойлером<span class="setting-hint">Перевод в блоке «Контекст» откроется только после нажатия на спойлер</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-context-spoiler" class="switch-input" type="checkbox" role="switch" aria-label="Скрывать перевод предложения под спойлером"' + (pending.context_spoiler ? " checked" : "") + ">" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-context-spoiler-pinyin">Скрывать пиньинь предложения под спойлером<span class="setting-hint">Пиньинь в блоке «Контекст» откроется только после нажатия на спойлер</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-context-spoiler-pinyin" class="switch-input" type="checkbox" role="switch" aria-label="Скрывать пиньинь предложения под спойлером"' + (pending.context_spoiler_pinyin ? " checked" : "") + ">" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-auto-pronounce">Автоматически озвучивать слово после показа ответа<span class="setting-hint">Слово проигрывается сразу после нажатия «Показать ответ» или проверки/показа ответа в Writing (по умолчанию выключено)</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-auto-pronounce" class="switch-input" type="checkbox" role="switch" aria-label="Автоматически озвучивать слово после показа ответа"' + (pending.auto_pronounce ? " checked" : "") + ">" +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-new-limit">Новых карточек в день<span class="setting-hint">0 — без ограничения; лимит общий для всех колод режима</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-new-limit" class="num-input" type="number" inputmode="numeric" min="0" max="9999" step="1" autocomplete="off" aria-label="Лимит новых карточек в день" value="' + pending.new_limit + '">' +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-review-limit">Повторений в день<span class="setting-hint">0 — без ограничения; лимит общий для всех колод режима</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-review-limit" class="num-input" type="number" inputmode="numeric" min="0" max="9999" step="1" autocomplete="off" aria-label="Лимит повторений в день" value="' + pending.review_limit + '">' +
            "</div>" +
          "</div>" +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-leech-threshold">Порог трудных карточек<span class="setting-hint">После стольких срывов карточка помечается «Трудная» и откладывается</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-leech-threshold" class="num-input" type="number" inputmode="numeric" min="1" max="99" step="1" autocomplete="off" aria-label="Порог трудных карточек" value="' + pending.leech_threshold + '">' +
            "</div>" +
          "</div>" +
          '<div class="settings-heading">Обновления</div>' +
          '<div class="setting-row">' +
            '<label class="setting-label" for="set-auto-update">Автообновление<span class="setting-hint">При запуске проверять, скачивать и устанавливать новую версию Kai (в приложении для Windows и Android)</span></label>' +
            '<div class="setting-control">' +
              '<input id="set-auto-update" class="switch-input" type="checkbox" role="switch" aria-label="Автоматически устанавливать обновления"' + (pending.auto_update ? " checked" : "") + ">" +
            "</div>" +
          "</div>" +
          hotkeysHtml +
          '<div class="form-error" id="settings-error" role="alert" hidden></div>' +
          '<div class="form-success" id="settings-success" role="status" hidden></div>' +
          '<div class="settings-actions">' +
            '<button type="button" class="btn btn-ghost" id="settings-defaults">По умолчанию</button>' +
            '<span class="settings-auto-note" id="settings-auto-note">Изменения сохраняются автоматически</span>' +
          "</div>" +
        "</form>" +
        '<section class="data-panel panel update-panel" id="update-panel" aria-labelledby="update-title">' +
          '<div class="data-panel-head">' +
            "<div>" +
              '<h2 id="update-title">Обновление приложения</h2>' +
              '<p class="data-panel-note">Текущая версия: <b id="update-current"></b> · <span id="update-platform"></span>. Обновление скачивается с GitHub и проверяется по контрольной сумме SHA-256; база, прогресс и настройки сохраняются. В Android обновление может загружаться по частям — только изменения, а старые загруженные файлы удаляются.</p>' +
            "</div>" +
            '<button type="button" class="btn btn-secondary btn-sm" id="update-check-btn">Проверить обновления</button>' +
          "</div>" +
          '<div class="update-status" id="update-status" role="status" aria-live="polite"></div>' +
          '<div class="update-progress" id="update-progress" hidden><div class="update-progress-bar" id="update-progress-bar"></div></div>' +
          '<div class="update-progress-meta" id="update-progress-text" hidden></div>' +
          '<div class="data-message" id="update-message" role="alert" hidden></div>' +
          '<div class="update-actions" id="update-actions"></div>' +
        "</section>" +
        '<div class="settings-heading">Данные</div>' +
        '<section class="data-panel panel" id="backup-panel" aria-labelledby="backup-title">' +
          '<div class="data-panel-head">' +
            "<div>" +
              '<h2 id="backup-title">Резервные копии базы и медиа</h2>' +
              '<p class="data-panel-note">Архив <code>kai-backup-….zip</code> содержит базу данных (карточки, прогресс, история и настройки), аудио импортированных колод и <code>manifest.json</code> с контрольными суммами SHA-256. Копии сохраняются в папку <code>backups</code> рядом с базой; перед восстановлением текущие база и медиа автоматически сохраняются в новую копию.</p>' +
            "</div>" +
            '<button type="button" class="btn btn-secondary btn-sm" id="backup-create">Создать резервную копию</button>' +
          "</div>" +
          '<div class="data-message" id="backup-message" role="status" hidden></div>' +
          '<div class="data-list" id="backup-list"></div>' +
          '<div class="data-empty" id="backup-empty" hidden>Резервных копий пока нет.</div>' +
          '<div class="data-dir" id="backup-dir"></div>' +
        "</section>" +
        '<section class="data-panel panel" id="export-panel" aria-labelledby="export-title">' +
          '<div class="data-panel-head">' +
            "<div>" +
              '<h2 id="export-title">Экспорт карточек в CSV</h2>' +
              '<p class="data-panel-note">Слова, иероглифы, пиньинь, примеры и прогресс Writing и Anki/Quizlet. Файл в UTF-8 с разделителем «;» открывается в Excel и сохраняется в папку <code>exports</code> рядом с базой.</p>' +
            "</div>" +
          "</div>" +
          '<div class="export-controls">' +
            '<div class="select-wrap">' +
              '<select id="export-deck" class="select-input" aria-label="Колода для экспорта"></select>' +
              '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
            "</div>" +
            '<button type="button" class="btn btn-primary btn-sm" id="export-csv">Экспортировать в CSV</button>' +
          "</div>" +
          '<div class="data-message" id="export-message" role="status" hidden></div>' +
          '<div class="data-list" id="export-list"></div>' +
          '<div class="data-empty" id="export-empty" hidden>Файлов экспорта пока нет.</div>' +
          '<div class="data-dir" id="export-dir"></div>' +
        "</section>" +
        '<div class="settings-version" id="settings-version">' + esc(versionLine()) + "</div>" +
      "</div>";

    const form = $("#settings-form", view);
    const errorBox = $("#settings-error", view);
    const successBox = $("#settings-success", view);
    const fontSelect = $("#set-font", view);
    const themeSelect = $("#set-theme", view);
    const orderSelect = $("#set-order", view);
    const rateSelect = $("#set-example-rate", view);
    const spoilerToggle = $("#set-context-spoiler", view);
    const pinyinSpoilerToggle = $("#set-context-spoiler-pinyin", view);
    const autoPronounceToggle = $("#set-auto-pronounce", view);
    const writeZoomSelect = $("#set-write-zoom", view);
    const writeFullscreenSizeSelect = $("#set-write-fullscreen-size", view);
    const brushStyleSelect = $("#set-brush-style", view);
    const brushStyleHint = $("#brush-style-hint", view);
    const brushSizeRange = $("#set-brush-size", view);
    const brushSizeNum = $("#set-brush-size-num", view);
    const brushOpacityRange = $("#set-brush-opacity", view);
    const brushOpacityNum = $("#set-brush-opacity-num", view);
    const brushSwatchesEl = $("#brush-swatches", view);
    const brushCustomInput = $("#set-brush-color-custom", view);
    const brushCustomLabel = $("#brush-custom", view);
    const brushColorValue = $("#brush-color-value", view);
    const brushPreviewCanvas = $("#brush-preview", view);
    const drawSoundToggle = $("#set-draw-sound", view);
    const drawSoundStyleSelect = $("#set-draw-sound-style", view);
    const drawSoundStyleHint = $("#draw-sound-style-hint", view);
    const drawSoundVolumeRange = $("#set-draw-sound-volume", view);
    const drawSoundVolumeNum = $("#set-draw-sound-volume-num", view);
    const autoUpdateToggle = $("#set-auto-update", view);
    const newLimitInput = $("#set-new-limit", view);
    const reviewLimitInput = $("#set-review-limit", view);
    const leechInput = $("#set-leech-threshold", view);
    const themeDot = $("#theme-dot", view);
    const preview = $("#font-preview", view);
    const backupCreateBtn = $("#backup-create", view);
    const backupList = $("#backup-list", view);
    const backupEmpty = $("#backup-empty", view);
    const backupMessage = $("#backup-message", view);
    const backupDir = $("#backup-dir", view);
    const exportDeck = $("#export-deck", view);
    const exportBtn = $("#export-csv", view);
    const exportList = $("#export-list", view);
    const exportEmpty = $("#export-empty", view);
    const exportMessage = $("#export-message", view);
    const exportDir = $("#export-dir", view);

    function backupUrl(name, suffix) {
      return "/api/backups/" + encodeURIComponent(name) + (suffix || "");
    }

    function exportUrl(name, suffix) {
      return "/api/exports/" + encodeURIComponent(name) + (suffix || "");
    }

    function renderBackups() {
      if (!backupList || !backupEmpty) return;
      backupList.innerHTML = backupState.backups.map((item) => {
        const name = String(item.name || "");
        const kindLabel = item.kind === "legacy" ? "только база (.db)" : "база и медиа (.zip)";
        return (
          '<div class="data-row" data-backup="' + esc(name) + '" data-kind="' + esc(item.kind || "archive") + '">' +
            '<div class="data-row-main">' +
              '<div class="data-row-name">' + esc(name) + "</div>" +
              '<div class="data-row-meta">' + esc(kindLabel) + " · " + esc(formatBytes(item.size)) + " · " + esc(formatStamp(item.created_at)) + "</div>" +
            "</div>" +
            '<div class="data-row-actions">' +
              '<a class="btn btn-secondary btn-sm data-download" href="' + esc(backupUrl(name, "/download")) + '" download="' + esc(name) + '">Скачать</a>' +
              '<button type="button" class="btn btn-secondary btn-sm" data-backup-restore="' + esc(name) + '">Восстановить</button>' +
              '<button type="button" class="btn btn-ghost btn-sm data-danger" data-backup-delete="' + esc(name) + '">Удалить</button>' +
            "</div>" +
          "</div>"
        );
      }).join("");
      backupEmpty.hidden = backupState.backups.length > 0;
      if (backupDir) backupDir.innerHTML = backupState.dir ? "Папка: <code>" + esc(backupState.dir) + "</code>" : "";
    }

    function renderExports() {
      if (!exportList || !exportEmpty) return;
      exportList.innerHTML = exportState.exports.map((item) => {
        const name = String(item.name || "");
        return (
          '<div class="data-row" data-export="' + esc(name) + '">' +
            '<div class="data-row-main">' +
              '<div class="data-row-name">' + esc(name) + "</div>" +
              '<div class="data-row-meta">' + esc(formatBytes(item.size)) + " · " + esc(formatStamp(item.created_at)) + "</div>" +
            "</div>" +
            '<div class="data-row-actions">' +
              '<a class="btn btn-secondary btn-sm data-download" href="' + esc(exportUrl(name, "/download")) + '" download="' + esc(name) + '">Скачать</a>' +
              '<button type="button" class="btn btn-ghost btn-sm data-danger" data-export-delete="' + esc(name) + '">Удалить</button>' +
            "</div>" +
          "</div>"
        );
      }).join("");
      exportEmpty.hidden = exportState.exports.length > 0;
      if (exportDir) exportDir.innerHTML = exportState.dir ? "Папка: <code>" + esc(exportState.dir) + "</code>" : "";
    }

    function renderExportDecks() {
      if (!exportDeck) return;
      const total = decks.reduce((sum, deck) => sum + (Number(deck.cards_count) || 0), 0);
      exportDeck.innerHTML =
        '<option value="all">Все колоды · ' + esc(formatInt(total)) + "</option>" +
        decks.map((deck) =>
          '<option value="' + esc(String(deck.id)) + '">' +
            esc(deck.title) + " · " + esc(formatInt(deck.cards_count)) +
          "</option>"
        ).join("");
    }

    function askDeleteBackup(name) {
      HD.stopAudio();
      const html =
        '<div class="modal-backdrop">' +
          '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
            '<div class="modal-head"><h2 id="modal-title">Удалить резервную копию?</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
            '<div class="modal-body">' +
              '<p class="modal-text">Файл <b>' + esc(name) + '</b> будет удалён с диска. Это действие нельзя отменить.</p>' +
              '<div class="modal-actions">' +
                '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
                '<button type="button" class="btn btn-danger" id="confirm-backup-delete">Удалить</button>' +
              "</div>" +
            "</div>" +
          "</div>" +
        "</div>";
      HD.mountModal(html);
      const btn = $("#confirm-backup-delete");
      if (!btn) return;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = "Удаляем…";
        try {
          const res = await HD.api(backupUrl(name), { method: "DELETE" });
          backupState.backups = Array.isArray(res.backups) ? res.backups : [];
          backupState.dir = res.dir || backupState.dir;
          HD.closeModal(false);
          renderBackups();
          setDataMessage(backupMessage, "Резервная копия удалена: " + name + ".", "ok");
          HD.showToast("Резервная копия удалена.", "ok");
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "Удалить";
          const message = (err && err.message) || "Не удалось удалить резервную копию.";
          setDataMessage(backupMessage, message, "error");
          HD.showToast(message, "error");
        }
      });
    }

    function askRestoreBackup(name) {
      HD.stopAudio();
      const legacy = /\.db$/i.test(name);
      const mediaText = legacy
        ? "Это старая копия только с базой данных: аудио импортированных колод останется без изменений."
        : "Вместе с базой из архива восстановится аудио импортированных колод.";
      const html =
        '<div class="modal-backdrop">' +
          '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
            '<div class="modal-head"><h2 id="modal-title">' + (legacy ? "Восстановить базу из копии?" : "Восстановить базу и медиа из копии?") + '</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
            '<div class="modal-body">' +
              '<p class="modal-text">Данные из копии <b>' + esc(name) + '</b> заменят текущие карточки, прогресс, историю и настройки.</p>' +
              '<p class="modal-note">' + esc(mediaText) + '</p>' +
              '<p class="modal-note">Перед восстановлением текущие база и медиа автоматически сохранятся в новую резервную копию.</p>' +
              '<div class="modal-actions">' +
                '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
                '<button type="button" class="btn btn-primary" id="confirm-backup-restore">Восстановить</button>' +
              "</div>" +
            "</div>" +
          "</div>" +
        "</div>";
      HD.mountModal(html);
      const btn = $("#confirm-backup-restore");
      if (!btn) return;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = "Восстанавливаем…";
        try {
          const res = await HD.api(backupUrl(name, "/restore"), { method: "POST" });
          const autoName = res && res.auto_backup && res.auto_backup.name ? res.auto_backup.name : "";
          const restoredLabel = res && res.media_restored ? "База и медиа восстановлены из копии " : "База восстановлена из копии ";
          const notice =
            restoredLabel + name + "." +
            (autoName ? " Перед восстановлением сохранена копия " + autoName + "." : "");
          try { sessionStorage.setItem("kai.data.notice", notice); } catch (_err) { /* ignore */ }
          location.reload();
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "Восстановить";
          const message = (err && err.message) || "Не удалось восстановить базу и медиа из копии.";
          setDataMessage(backupMessage, message, "error");
          HD.showToast(message, "error");
        }
      });
    }

    function askDeleteExport(name) {
      HD.stopAudio();
      const html =
        '<div class="modal-backdrop">' +
          '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
            '<div class="modal-head"><h2 id="modal-title">Удалить файл экспорта?</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
            '<div class="modal-body">' +
              '<p class="modal-text">Файл <b>' + esc(name) + '</b> будет удалён с диска. Это действие нельзя отменить.</p>' +
              '<div class="modal-actions">' +
                '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
                '<button type="button" class="btn btn-danger" id="confirm-export-delete">Удалить</button>' +
              "</div>" +
            "</div>" +
          "</div>" +
        "</div>";
      HD.mountModal(html);
      const btn = $("#confirm-export-delete");
      if (!btn) return;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = "Удаляем…";
        try {
          const res = await HD.api(exportUrl(name), { method: "DELETE" });
          exportState.exports = Array.isArray(res.exports) ? res.exports : [];
          exportState.dir = res.dir || exportState.dir;
          HD.closeModal(false);
          renderExports();
          setDataMessage(exportMessage, "Файл экспорта удалён: " + name + ".", "ok");
          HD.showToast("Файл экспорта удалён.", "ok");
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "Удалить";
          const message = (err && err.message) || "Не удалось удалить файл экспорта.";
          setDataMessage(exportMessage, message, "error");
          HD.showToast(message, "error");
        }
      });
    }

    function refreshPreview() {
      const font = HD.fontByKey(pending.font);
      preview.style.fontFamily = font.stack;
    }

    function refreshThemeDot() {
      if (themeDot) themeDot.style.background = HD.themeByKey(pending.theme).color;
    }

    function refreshBrushStyleControl() {
      if (brushStyleSelect) brushStyleSelect.value = pending.brush_style;
      if (brushStyleHint) {
        const style = HD.brushStyleByKey(pending.brush_style);
        brushStyleHint.textContent = style.hint || "";
      }
    }

    function refreshDrawSoundControl() {
      if (drawSoundToggle) drawSoundToggle.checked = pending.draw_sound === true;
      if (drawSoundStyleSelect) drawSoundStyleSelect.value = pending.draw_sound_style;
      if (drawSoundStyleHint) drawSoundStyleHint.textContent = HD.drawSoundStyleByKey(pending.draw_sound_style).hint || "";
      if (drawSoundVolumeRange) drawSoundVolumeRange.value = String(pending.draw_sound_volume);
      if (drawSoundVolumeNum) drawSoundVolumeNum.value = String(pending.draw_sound_volume);
    }

    function refreshBrushRanges() {
      if (brushSizeRange) brushSizeRange.value = String(pending.brush_size);
      if (brushSizeNum) brushSizeNum.value = String(pending.brush_size);
      if (brushOpacityRange) brushOpacityRange.value = String(pending.brush_opacity);
      if (brushOpacityNum) brushOpacityNum.value = String(pending.brush_opacity);
    }

    function refreshBrushControls(keepColorInput) {
      const isPreset = HD.BRUSH_COLORS.some((item) => item.hex === pending.brush_color);
      if (brushSwatchesEl) {
        $$(".brush-swatch", brushSwatchesEl).forEach((btn) => {
          const active = String(btn.dataset.brushColor || "").toLowerCase() === pending.brush_color;
          btn.classList.toggle("is-active", active);
          btn.setAttribute("aria-checked", active ? "true" : "false");
        });
      }
      if (brushCustomLabel) brushCustomLabel.classList.toggle("is-active", !isPreset);
      if (brushCustomInput && !keepColorInput) brushCustomInput.value = pending.brush_color;
      if (brushColorValue) brushColorValue.textContent = pending.brush_color.toUpperCase();
      refreshBrushStyleControl();
      refreshDrawSoundControl();
      refreshBrushRanges();
      drawBrushPreview();
    }

    function drawBrushPreview() {
      const canvas = brushPreviewCanvas;
      if (!canvas || !canvas.getContext) return;
      const ctx = canvas.getContext("2d");
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const style = pending.brush_style;
      const layout = HD.brushPreviewLayout(style, pending.brush_size, canvas.width, canvas.height);
      const opts = { size: pending.brush_size, opacity: pending.brush_opacity };
      ctx.setTransform(layout.a, 0, 0, layout.d, layout.tx, layout.ty);
      if (layout.mode === "pen") {
        HD.drawBrushStroke(ctx, layout.points, style, pending.brush_color, opts);
      } else {
        HD.drawBrushStroke(
          ctx,
          layout.points,
          style,
          pending.brush_color,
          Object.assign({ seed: 20260401, cellIndex: 0, strokeIndex: 0 }, opts)
        );
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    }

    // Redraw the preview once the real Krita tip/texture PNGs have loaded.
    if (HD.brushReady && typeof HD.brushReady.then === "function") {
      HD.brushReady.then(() => {
        if (brushPreviewCanvas && brushPreviewCanvas.isConnected) drawBrushPreview();
      });
    }

    function refreshHotkeys() {
      const counts = {};
      HOTKEYS.forEach((item) => {
        const key = pending[item.key];
        counts[key] = (counts[key] || 0) + 1;
      });
      $$(".hotkey-field", view).forEach((field) => {
        const key = field.dataset.key;
        const btn = field.querySelector(".hotkey-btn");
        const meta = HOTKEYS.find((item) => item.key === key) || { label: key, aria: "Клавиша" };
        const listening = capturing === key;
        const shown = HD.formatHotkey(pending[key]);
        btn.textContent = listening ? "Нажмите клавишу…" : shown;
        btn.classList.toggle("is-listening", listening);
        btn.setAttribute("aria-label", meta.aria + ": " + shown + ". Нажмите, чтобы изменить");
        const duplicate = (counts[pending[key]] || 0) > 1;
        field.classList.toggle("is-conflict", duplicate);
      });
    }

    function duplicateHotkeysMessage() {
      for (let i = 0; i < HOTKEYS.length; i += 1) {
        for (let j = i + 1; j < HOTKEYS.length; j += 1) {
          if (pending[HOTKEYS[i].key] === pending[HOTKEYS[j].key]) {
            return "Клавиши «" + HOTKEYS[i].label + "» и «" + HOTKEYS[j].label + "» не должны совпадать.";
          }
        }
      }
      return "";
    }

    function hideMessages() {
      errorBox.hidden = true;
      successBox.hidden = true;
    }

    function validatePending() {
      const duplicateMessage = duplicateHotkeysMessage();
      if (duplicateMessage) return { message: duplicateMessage, field: null };
      const newLimit = parseCountInput(newLimitInput);
      if (newLimit === null || newLimit > LIMIT_MAX) {
        return { message: "Лимит новых карточек: целое число от 0 до 9999 (0 — без ограничения).", field: newLimitInput };
      }
      const reviewLimit = parseCountInput(reviewLimitInput);
      if (reviewLimit === null || reviewLimit > LIMIT_MAX) {
        return { message: "Лимит повторений: целое число от 0 до 9999 (0 — без ограничения).", field: reviewLimitInput };
      }
      const leechThreshold = parseCountInput(leechInput);
      if (leechThreshold === null || leechThreshold < LEECH_MIN || leechThreshold > LEECH_MAX) {
        return { message: "Порог трудных карточек: целое число от 1 до 99.", field: leechInput };
      }
      const brushSize = parseCountInput(brushSizeNum);
      if (brushSize === null || brushSize < HD.BRUSH_SIZE_MIN || brushSize > HD.BRUSH_SIZE_MAX) {
        return { message: "Толщина кисти: целое число от 20 до 400%.", field: brushSizeNum };
      }
      const brushOpacity = parseCountInput(brushOpacityNum);
      if (brushOpacity === null || brushOpacity < HD.BRUSH_OPACITY_MIN || brushOpacity > HD.BRUSH_OPACITY_MAX) {
        return { message: "Непрозрачность кисти: целое число от 1 до 100%.", field: brushOpacityNum };
      }
      const drawSoundVolume = parseCountInput(drawSoundVolumeNum);
      if (drawSoundVolume === null || drawSoundVolume < HD.DRAW_SOUND_VOLUME_MIN || drawSoundVolume > HD.DRAW_SOUND_VOLUME_MAX) {
        return { message: "Громкость звука рисования: целое число от 0 до 100%.", field: drawSoundVolumeNum };
      }
      pending.new_limit = newLimit;
      pending.review_limit = reviewLimit;
      pending.leech_threshold = leechThreshold;
      pending.brush_size = brushSize;
      pending.brush_opacity = brushOpacity;
      pending.draw_sound_volume = drawSoundVolume;
      return null;
    }

    function syncControlsFromPending() {
      fontSelect.value = pending.font;
      themeSelect.value = pending.theme;
      orderSelect.value = pending.card_order;
      rateSelect.value = String(pending.example_rate);
      spoilerToggle.checked = pending.context_spoiler === true;
      pinyinSpoilerToggle.checked = pending.context_spoiler_pinyin === true;
      if (autoPronounceToggle) autoPronounceToggle.checked = pending.auto_pronounce === true;
      if (writeZoomSelect) writeZoomSelect.value = String(pending.write_zoom);
      if (writeFullscreenSizeSelect) writeFullscreenSizeSelect.value = String(pending.write_fullscreen_size);
      if (autoUpdateToggle) autoUpdateToggle.checked = pending.auto_update === true;
      newLimitInput.value = String(pending.new_limit);
      reviewLimitInput.value = String(pending.review_limit);
      leechInput.value = String(pending.leech_threshold);
      refreshPreview();
      refreshThemeDot();
      refreshBrushControls();
      refreshHotkeys();
    }

    function applyServerSettings(res) {
      pending.theme = HD.themeByKey(res.theme).key;
      pending.font = HD.fontByKey(res.font).key;
      HOTKEYS.forEach((item) => {
        pending[item.key] = HD.canonicalHotkey(res[item.key]) || DEFAULTS[item.key];
      });
      pending.card_order = CARD_ORDERS.some((item) => item.key === res.card_order) ? res.card_order : DEFAULTS.card_order;
      pending.example_rate = rateOption(res.example_rate).value;
      pending.context_spoiler = res.context_spoiler === true;
      pending.context_spoiler_pinyin = res.context_spoiler_pinyin === true;
      pending.auto_pronounce = res.auto_pronounce === true;
      pending.write_zoom = zoomOption(res.write_zoom);
      pending.write_fullscreen_size = fullscreenSizeOption(res.write_fullscreen_size);
      pending.brush_style = HD.brushStyleByKey(res.brush_style).key;
      pending.brush_size = HD.normalizeBrushSize(res.brush_size);
      pending.brush_opacity = HD.normalizeBrushOpacity(res.brush_opacity);
      pending.brush_color = HD.brushColorByKey(res.brush_color).hex;
      pending.draw_sound = HD.normalizeDrawSound(res.draw_sound);
      pending.draw_sound_style = HD.normalizeDrawSoundStyle(res.draw_sound_style);
      pending.draw_sound_volume = HD.normalizeDrawSoundVolume(res.draw_sound_volume);
      pending.auto_update = res.auto_update === true;
      pending.new_limit = intOption(res.new_limit, DEFAULTS.new_limit, 0, LIMIT_MAX);
      pending.review_limit = intOption(res.review_limit, DEFAULTS.review_limit, 0, LIMIT_MAX);
      pending.leech_threshold = intOption(res.leech_threshold, DEFAULTS.leech_threshold, LEECH_MIN, LEECH_MAX);
      syncControlsFromPending();
      HD.applyFont(pending.font);
      HD.applyTheme(pending.theme);
    }

    function payloadFromPending() {
      const payload = {
        theme: pending.theme,
        font: pending.font,
        card_order: pending.card_order,
        example_rate: pending.example_rate,
        context_spoiler: pending.context_spoiler === true,
        context_spoiler_pinyin: pending.context_spoiler_pinyin === true,
        auto_pronounce: pending.auto_pronounce === true,
        write_zoom: pending.write_zoom,
        write_fullscreen_size: pending.write_fullscreen_size,
        brush_style: pending.brush_style,
        brush_size: pending.brush_size,
        brush_opacity: pending.brush_opacity,
        brush_color: pending.brush_color,
        draw_sound: pending.draw_sound === true,
        draw_sound_style: pending.draw_sound_style,
        draw_sound_volume: pending.draw_sound_volume,
        auto_update: pending.auto_update === true,
        new_limit: pending.new_limit,
        review_limit: pending.review_limit,
        leech_threshold: pending.leech_threshold,
      };
      HOTKEYS.forEach((item) => {
        payload[item.key] = pending[item.key];
      });
      return payload;
    }

    function showValidationError(problem) {
      successBox.hidden = true;
      errorBox.textContent = problem.message;
      errorBox.hidden = false;
    }

    function markEdited() {
      editRev += 1;
      pendingToast = "";
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      hideMessages();
    }

    async function saveSettings(toastMessage) {
      if (toastMessage) pendingToast = toastMessage;
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      if (saving) {
        queuedSave = true;
        return;
      }
      saving = true;
      try {
        let keepSaving = true;
        while (keepSaving) {
          keepSaving = false;
          queuedSave = false;
          const problem = validatePending();
          if (problem) {
            showValidationError(problem);
            pendingToast = "";
            break;
          }
          const revAtStart = editRev;
          let res;
          try {
            res = await HD.api("/api/settings", { method: "PUT", body: payloadFromPending() });
          } catch (err) {
            successBox.hidden = true;
            errorBox.textContent = (err && err.message) || "Не удалось сохранить настройки.";
            errorBox.hidden = false;
            pendingToast = "";
            break;
          }
          HD.state.settings = res;
          if (queuedSave) {
            keepSaving = true;
            continue;
          }
          if (editRev !== revAtStart) {
            // A newer edit is waiting for its debounce timer; let that save run.
            break;
          }
          applyServerSettings(res);
          errorBox.hidden = true;
          successBox.textContent = "Сохранено.";
          successBox.hidden = false;
          const message = pendingToast || "Настройки сохранены.";
          pendingToast = "";
          HD.showToast(message, "ok");
        }
      } finally {
        saving = false;
      }
    }

    function scheduleSave(delay, toastMessage) {
      if (toastMessage) pendingToast = toastMessage;
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      if (delay > 0) {
        saveTimer = setTimeout(() => {
          saveTimer = null;
          saveSettings();
        }, delay);
      } else {
        saveSettings();
      }
    }

    fontSelect.addEventListener("change", () => {
      pending.font = HD.fontByKey(fontSelect.value).key;
      markEdited();
      HD.applyFont(pending.font);
      refreshPreview();
      scheduleSave(0);
    });

    orderSelect.addEventListener("change", () => {
      pending.card_order = CARD_ORDERS.some((item) => item.key === orderSelect.value)
        ? orderSelect.value
        : DEFAULTS.card_order;
      markEdited();
      scheduleSave(0);
    });

    themeSelect.addEventListener("change", () => {
      pending.theme = HD.themeByKey(themeSelect.value).key;
      markEdited();
      HD.applyTheme(pending.theme);
      refreshThemeDot();
      scheduleSave(0);
    });

    rateSelect.addEventListener("change", () => {
      pending.example_rate = rateOption(rateSelect.value).value;
      markEdited();
      scheduleSave(0);
    });

    if (spoilerToggle) {
      spoilerToggle.addEventListener("change", () => {
        pending.context_spoiler = !!spoilerToggle.checked;
        markEdited();
        scheduleSave(0);
      });
    }

    if (pinyinSpoilerToggle) {
      pinyinSpoilerToggle.addEventListener("change", () => {
        pending.context_spoiler_pinyin = !!pinyinSpoilerToggle.checked;
        markEdited();
        scheduleSave(0);
      });
    }

    if (autoPronounceToggle) {
      autoPronounceToggle.addEventListener("change", () => {
        pending.auto_pronounce = !!autoPronounceToggle.checked;
        markEdited();
        scheduleSave(0);
      });
    }

    if (writeZoomSelect) {
      writeZoomSelect.addEventListener("change", () => {
        pending.write_zoom = zoomOption(writeZoomSelect.value);
        markEdited();
        scheduleSave(0);
      });
    }

    if (writeFullscreenSizeSelect) {
      writeFullscreenSizeSelect.addEventListener("change", () => {
        pending.write_fullscreen_size = fullscreenSizeOption(writeFullscreenSizeSelect.value);
        markEdited();
        scheduleSave(0);
      });
    }

    if (drawSoundToggle) {
      drawSoundToggle.addEventListener("change", () => {
        pending.draw_sound = !!drawSoundToggle.checked;
        markEdited();
        scheduleSave(0);
      });
    }

    if (drawSoundStyleSelect) {
      drawSoundStyleSelect.addEventListener("change", () => {
        const next = HD.normalizeDrawSoundStyle(drawSoundStyleSelect.value);
        if (next === pending.draw_sound_style) return;
        pending.draw_sound_style = next;
        markEdited();
        refreshDrawSoundControl();
        scheduleSave(0);
      });
    }

    if (brushStyleSelect) {
      brushStyleSelect.addEventListener("change", () => {
        const next = HD.brushStyleByKey(brushStyleSelect.value).key;
        if (next === pending.brush_style) return;
        pending.brush_style = next;
        markEdited();
        refreshBrushStyleControl();
        drawBrushPreview();
        scheduleSave(0);
      });
    }

    function bindRangeSetting(rangeInput, numInput, key, min, max, onChange) {
      function applyRange(value, immediate) {
        pending[key] = value;
        if (numInput) numInput.value = String(value);
        markEdited();
        if (onChange) onChange();
        scheduleSave(immediate ? 0 : 200);
      }
      if (rangeInput) {
        rangeInput.addEventListener("input", () => {
          applyRange(intOption(rangeInput.value, pending[key], min, max), false);
        });
        rangeInput.addEventListener("change", () => {
          applyRange(intOption(rangeInput.value, pending[key], min, max), true);
        });
      }
      if (numInput) {
        numInput.addEventListener("input", () => {
          // Valid values update the dependent control while typing; an
          // out-of-range value is reported by validatePending when the save fires.
          const raw = String(numInput.value || "").trim();
          if (/^\d+$/.test(raw)) {
            const value = Number(raw);
            if (value >= min && value <= max) {
              pending[key] = value;
              if (rangeInput) rangeInput.value = String(value);
              markEdited();
              if (onChange) onChange();
            }
          }
          scheduleSave(450);
        });
        numInput.addEventListener("change", () => {
          const value = parseCountInput(numInput);
          if (value !== null && value >= min && value <= max) {
            pending[key] = value;
            if (rangeInput) rangeInput.value = String(value);
            if (onChange) onChange();
          }
          markEdited();
          scheduleSave(0);
        });
      }
    }
    bindRangeSetting(brushSizeRange, brushSizeNum, "brush_size", HD.BRUSH_SIZE_MIN, HD.BRUSH_SIZE_MAX, drawBrushPreview);
    bindRangeSetting(brushOpacityRange, brushOpacityNum, "brush_opacity", HD.BRUSH_OPACITY_MIN, HD.BRUSH_OPACITY_MAX, drawBrushPreview);
    bindRangeSetting(
      drawSoundVolumeRange,
      drawSoundVolumeNum,
      "draw_sound_volume",
      HD.DRAW_SOUND_VOLUME_MIN,
      HD.DRAW_SOUND_VOLUME_MAX,
      null
    );

    if (brushSwatchesEl) {
      brushSwatchesEl.addEventListener("click", (event) => {
        const target = event.target && event.target.closest ? event.target.closest("[data-brush-color]") : null;
        if (!target) return;
        const next = HD.brushColorByKey(target.dataset.brushColor).hex;
        if (next === pending.brush_color) return;
        pending.brush_color = next;
        markEdited();
        refreshBrushControls();
        scheduleSave(0);
      });
    }

    if (brushCustomInput) {
      const applyCustomColor = (immediate) => {
        const raw = String(brushCustomInput.value || "").trim().toLowerCase();
        if (!/^#[0-9a-f]{6}$/.test(raw) || raw === pending.brush_color) return;
        pending.brush_color = raw;
        markEdited();
        refreshBrushControls(true);
        scheduleSave(immediate ? 0 : 220);
      };
      brushCustomInput.addEventListener("input", () => applyCustomColor(false));
      brushCustomInput.addEventListener("change", () => applyCustomColor(true));
    }

    if (autoUpdateToggle) {
      autoUpdateToggle.addEventListener("change", () => {
        pending.auto_update = !!autoUpdateToggle.checked;
        markEdited();
        scheduleSave(0);
      });
    }

    [newLimitInput, reviewLimitInput, leechInput].forEach((input) => {
      input.addEventListener("input", () => {
        if (!input) return;
        markEdited();
        scheduleSave(500);
      });
      input.addEventListener("change", () => {
        if (!input) return;
        markEdited();
        scheduleSave(0);
      });
    });

    $$("[data-capture]", view).forEach((btn) => {
      const key = btn.dataset.capture;
      btn.addEventListener("click", () => {
        hideMessages();
        if (capturing === key) {
          capturing = null;
        } else {
          capturing = key;
          try { btn.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
        }
        refreshHotkeys();
      });
      btn.addEventListener("keydown", (event) => {
        if (capturing !== key) return;
        if (event.key === "Tab" && !event.ctrlKey && !event.altKey && !event.metaKey) {
          capturing = null;
          refreshHotkeys();
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        if (event.key === "Escape") {
          capturing = null;
          refreshHotkeys();
          return;
        }
        if (HD.isHotkeyModifierEvent(event)) {
          btn.classList.add("is-listening");
          return;
        }
        const combo = HD.eventHotkey(event);
        if (!combo) return;
        pending[key] = combo;
        capturing = null;
        markEdited();
        refreshHotkeys();
        scheduleSave(0);
      });
      btn.addEventListener("blur", () => {
        if (capturing === key) {
          capturing = null;
          refreshHotkeys();
        }
      });
    });

    const defaultsBtn = $("#settings-defaults", view);
    if (defaultsBtn) {
      defaultsBtn.addEventListener("click", () => {
        pending.theme = DEFAULTS.theme;
        pending.font = DEFAULTS.font;
        HOTKEYS.forEach((item) => {
          pending[item.key] = DEFAULTS[item.key];
        });
        pending.card_order = DEFAULTS.card_order;
        pending.example_rate = DEFAULTS.example_rate;
        pending.context_spoiler = DEFAULTS.context_spoiler;
        pending.context_spoiler_pinyin = DEFAULTS.context_spoiler_pinyin;
        pending.auto_pronounce = DEFAULTS.auto_pronounce;
        pending.write_zoom = DEFAULTS.write_zoom;
        pending.write_fullscreen_size = DEFAULTS.write_fullscreen_size;
        pending.brush_style = DEFAULTS.brush_style;
        pending.brush_size = DEFAULTS.brush_size;
        pending.brush_opacity = DEFAULTS.brush_opacity;
        pending.brush_color = DEFAULTS.brush_color;
        pending.draw_sound = DEFAULTS.draw_sound;
        pending.draw_sound_style = DEFAULTS.draw_sound_style;
        pending.draw_sound_volume = DEFAULTS.draw_sound_volume;
        pending.auto_update = DEFAULTS.auto_update;
        pending.new_limit = DEFAULTS.new_limit;
        pending.review_limit = DEFAULTS.review_limit;
        pending.leech_threshold = DEFAULTS.leech_threshold;
        capturing = null;
        markEdited();
        syncControlsFromPending();
        HD.applyFont(pending.font);
        HD.applyTheme(pending.theme);
        scheduleSave(0, "Настройки сброшены по умолчанию.");
      });
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (capturing) {
        capturing = null;
        refreshHotkeys();
      }
      scheduleSave(0);
    });

    if (backupCreateBtn) {
      backupCreateBtn.addEventListener("click", async () => {
        if (backupCreateBtn.disabled) return;
        setDataMessage(backupMessage, "", "");
        backupCreateBtn.disabled = true;
        backupCreateBtn.textContent = "Создаём…";
        try {
          const res = await HD.api("/api/backups", { method: "POST" });
          backupState.backups = Array.isArray(res.backups) ? res.backups : [];
          backupState.dir = res.dir || backupState.dir;
          renderBackups();
          const entry = res.backup || {};
          setDataMessage(
            backupMessage,
            "Резервная копия создана: " + entry.name + " · " + formatBytes(entry.size) + ".",
            "ok"
          );
          HD.showToast("Резервная копия создана.", "ok");
        } catch (err) {
          const message = (err && err.message) || "Не удалось создать резервную копию базы.";
          setDataMessage(backupMessage, message, "error");
          HD.showToast(message, "error");
        } finally {
          backupCreateBtn.disabled = false;
          backupCreateBtn.textContent = "Создать резервную копию";
        }
      });
    }

    if (backupList) {
      backupList.addEventListener("click", (event) => {
        const target =
          event.target && event.target.closest
            ? event.target.closest("button[data-backup-restore], button[data-backup-delete]")
            : null;
        if (!target) return;
        const restoreName = target.getAttribute("data-backup-restore");
        const deleteName = target.getAttribute("data-backup-delete");
        if (restoreName) askRestoreBackup(restoreName);
        else if (deleteName) askDeleteBackup(deleteName);
      });
    }

    if (exportBtn) {
      exportBtn.addEventListener("click", async () => {
        if (exportBtn.disabled) return;
        setDataMessage(exportMessage, "", "");
        exportBtn.disabled = true;
        exportBtn.textContent = "Экспортируем…";
        try {
          const raw = exportDeck ? exportDeck.value : "all";
          const deckId = raw === "all" ? null : Number(raw);
          const res = await HD.api("/api/exports/cards", {
            method: "POST",
            body: { deck_id: deckId },
          });
          exportState.exports = Array.isArray(res.exports) ? res.exports : [];
          exportState.dir = res.dir || exportState.dir;
          renderExports();
          const entry = res.export || {};
          setDataMessage(
            exportMessage,
            "CSV сохранён: " + entry.name + " · строк: " + formatInt(entry.rows) + " · " + formatBytes(entry.size) + ".",
            "ok"
          );
          HD.showToast("Экспорт CSV сохранён.", "ok");
        } catch (err) {
          const message = (err && err.message) || "Не удалось сохранить экспорт CSV.";
          setDataMessage(exportMessage, message, "error");
          HD.showToast(message, "error");
        } finally {
          exportBtn.disabled = false;
          exportBtn.textContent = "Экспортировать в CSV";
        }
      });
    }

    if (exportList) {
      exportList.addEventListener("click", (event) => {
        const target =
          event.target && event.target.closest
            ? event.target.closest("button[data-export-delete]")
            : null;
        if (!target) return;
        const name = target.getAttribute("data-export-delete");
        if (name) askDeleteExport(name);
      });
    }

    renderExportDecks();
    renderBackups();
    renderExports();
    if (HD.update && typeof HD.update.attachPanel === "function") HD.update.attachPanel();
    if (initialNotice) setDataMessage(backupMessage, initialNotice, "ok");

    refreshPreview();
    refreshThemeDot();
    refreshBrushControls();
    refreshHotkeys();
  }

  HD.pages.settings = {
    async enter(seq) {
      HD.els.view.innerHTML = loadingHtml("Загружаем настройки…");
      let notice = null;
      try {
        notice = sessionStorage.getItem("kai.data.notice");
        if (notice) sessionStorage.removeItem("kai.data.notice");
      } catch (_err) { /* ignore */ }
      const [settings, backups, exportsData, overview] = await Promise.all([
        HD.api("/api/settings"),
        HD.api("/api/backups"),
        HD.api("/api/exports"),
        HD.api("/api/overview"),
      ]);
      if (seq !== HD.routeSeq) return;
      HD.state.settings = settings;
      HD.state.decks = (overview && overview.decks) || [];
      renderSettings({ backups, exports: exportsData, decks: HD.state.decks }, notice);
    },
  };
})();
