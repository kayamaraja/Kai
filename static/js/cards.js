/* Cards section: deck/all-decks selector, list, search, filters, create/edit/delete. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, loadingHtml } = HD;

  const STATUS_RANK = { new: 0, learning: 1, relearning: 1, review: 2 };
  const PAGE_SIZE = 500;
  const FILTER_OPTIONS = [
    { value: "all", label: "Все карточки" },
    { value: "writing-new", label: "Writing: новые" },
    { value: "writing-learning", label: "Writing: изучается" },
    { value: "writing-review", label: "Writing: повторение" },
    { value: "writing-suspended", label: "Writing: отложенные" },
    { value: "writing-leech", label: "Writing: трудные" },
    { value: "anki-new", label: "Anki/Quizlet: новые" },
    { value: "anki-learning", label: "Anki/Quizlet: изучается" },
    { value: "anki-review", label: "Anki/Quizlet: повторение" },
    { value: "anki-suspended", label: "Anki/Quizlet: отложенные" },
    { value: "anki-leech", label: "Anki/Quizlet: трудные" },
  ];
  let cardsVisible = PAGE_SIZE;
  let searchTimer = 0;
  let loadSeq = 0;
  const SORT_OPTIONS = [
    { value: "default", label: "По порядку (№)" },
    { value: "writing-asc", label: "Writing: новые → повторение" },
    { value: "writing-desc", label: "Writing: повторение → новые" },
    { value: "anki-asc", label: "Anki/Quizlet: новые → повторение" },
    { value: "anki-desc", label: "Anki/Quizlet: повторение → новые" },
  ];

  /* ------------------------------------------------------------- helpers */

  function formatSpaces(n) {
    return String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  }

  function cardsListUrl(deckId) {
    const params = ["compact=1"];
    if (deckId) params.unshift("deck_id=" + encodeURIComponent(deckId));
    return "/api/cards?" + params.join("&");
  }

  /* -------------------------------------------------------------- search */

  function ruKey(text) {
    return String(text || "").toLowerCase().replace(/ё/g, "е");
  }

  // Fold pinyin to lowercase plain letters without spaces or tone marks,
  // remembering which raw character produced each folded one (for <mark>).
  function foldPinyinWithMap(text) {
    const raw = String(text || "");
    let folded = "";
    const starts = [];
    for (let i = 0; i < raw.length; i += 1) {
      const ch = raw[i];
      if (/[\s'’\-]/.test(ch)) continue;
      const base = window.Pinyin ? window.Pinyin.stripToneMarks(ch) : ch;
      const low = base.toLowerCase().replace(/ü/g, "u");
      for (let k = 0; k < low.length; k += 1) {
        folded += low[k];
        starts.push(i);
      }
    }
    return { folded, starts };
  }

  function pinyinSearchKey(text) {
    const raw = String(text || "").trim();
    if (!raw) return "";
    let prepared = raw;
    if (window.Pinyin && /[1-5]/.test(raw)) {
      try {
        prepared = window.Pinyin.numericToMarks(raw);
      } catch (_err) {
        prepared = raw;
      }
    }
    return foldPinyinWithMap(prepared).folded;
  }

  // Whitespace-separated tokens (all must match); "quoted phrase" is one token.
  function parseSearchTokens(raw) {
    const text = String(raw || "");
    const tokens = [];
    let i = 0;
    while (i < text.length) {
      while (i < text.length && /\s/.test(text[i])) i += 1;
      if (i >= text.length) break;
      if (text[i] === '"') {
        const end = text.indexOf('"', i + 1);
        if (end > i) {
          const phrase = text.slice(i + 1, end).trim();
          if (phrase) tokens.push(phrase);
          i = end + 1;
          continue;
        }
      }
      let j = i;
      while (j < text.length && !/\s/.test(text[j])) j += 1;
      const token = text.slice(i, j).replace(/^"+|"+$/g, "").trim();
      if (token) tokens.push(token);
      i = j;
    }
    return tokens;
  }

  function wrapRanges(text, ranges) {
    if (!ranges.length) return esc(text);
    ranges.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const merged = [];
    for (const [start, end] of ranges) {
      const last = merged[merged.length - 1];
      if (last && start <= last[1]) last[1] = Math.max(last[1], end);
      else merged.push([start, end]);
    }
    let html = "";
    let pos = 0;
    for (const [start, end] of merged) {
      if (start > pos) html += esc(text.slice(pos, start));
      html += '<mark class="search-hit">' + esc(text.slice(start, end)) + "</mark>";
      pos = end;
    }
    return html + esc(text.slice(pos));
  }

  function highlightRu(text, tokens) {
    const raw = String(text || "");
    const hay = ruKey(raw);
    const ranges = [];
    for (const token of tokens) {
      const key = ruKey(token);
      if (!key) continue;
      let from = 0;
      while (from <= hay.length - key.length) {
        const at = hay.indexOf(key, from);
        if (at === -1) break;
        ranges.push([at, at + key.length]);
        from = at + 1;
      }
    }
    return wrapRanges(raw, ranges);
  }

  function highlightPinyin(text, tokens) {
    const raw = String(text || "");
    const { folded, starts } = foldPinyinWithMap(raw);
    const ranges = [];
    for (const token of tokens) {
      const key = pinyinSearchKey(token);
      if (!key) continue;
      let from = 0;
      while (from <= folded.length - key.length) {
        const at = folded.indexOf(key, from);
        if (at === -1) break;
        const startRaw = starts[at];
        const endRaw = starts[at + key.length - 1] + 1;
        ranges.push([startRaw, endRaw]);
        from = at + 1;
      }
    }
    return wrapRanges(raw, ranges);
  }

  /* ------------------------------------------------------------- filters */

  function filterSelectValue(value) {
    return FILTER_OPTIONS.some((option) => option.value === value) ? value : "all";
  }

  function parseCardsFilter(value) {
    const match = /^(writing|anki)-(new|learning|review|suspended|leech)$/.exec(value || "");
    return match ? { mode: match[1], kind: match[2] } : null;
  }

  function matchesCardsFilter(card, filter) {
    if (!filter) return true;
    const stats = cardModeStats(card, filter.mode);
    switch (filter.kind) {
      case "new":
        return (stats.state || "new") === "new";
      case "learning":
        return stats.state === "learning" || stats.state === "relearning";
      case "review":
        return stats.state === "review";
      case "suspended":
        return !!stats.suspended;
      case "leech":
        return !!stats.leech;
      default:
        return true;
    }
  }

  function filterOptionsHtml(selected) {
    const current = filterSelectValue(selected);
    return FILTER_OPTIONS.map((option) =>
      '<option value="' + option.value + '"' + (option.value === current ? " selected" : "") + ">" + esc(option.label) + "</option>"
    ).join("");
  }

  /* ------------------------------------------------------------- statuses */

  function cardModeStats(card, mode) {
    const modes = card && card.modes;
    return modes && modes[mode] ? modes[mode] : card || {};
  }

  function formatDueMoment(ms, now) {
    const d = new Date(ms);
    const n = new Date(now);
    const pad = (value) => String(value).padStart(2, "0");
    const time = pad(d.getHours()) + ":" + pad(d.getMinutes());
    if (d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()) {
      return "сегодня, " + time;
    }
    const tomorrow = new Date(n.getFullYear(), n.getMonth(), n.getDate() + 1);
    if (d.getFullYear() === tomorrow.getFullYear() && d.getMonth() === tomorrow.getMonth() && d.getDate() === tomorrow.getDate()) {
      return "завтра, " + time;
    }
    return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" }) + ", " + time;
  }

  function modeStatusTitle(stats, modeLabel) {
    const s = stats || {};
    const state = s.state || "new";
    const parts = [];
    if (state === "new") {
      parts.push("Новая карточка — ещё не изучалась");
    } else if (state === "learning" || state === "relearning" || state === "review") {
      parts.push(state === "review" ? "Повторение" : state === "relearning" ? "Повторное изучение" : "Изучается");
      const due = Number(s.due_at) || 0;
      const now = Date.now();
      if (state === "review") {
        parts.push(due && due > now ? "следующее повторение: " + formatDueMoment(due, now) : "к повторению сейчас");
        const interval = Number(s.interval_days) || 0;
        if (interval > 0) {
          const days = Math.round(interval);
          parts.push("интервал: " + days + " " + HD.pluralDays(days));
        }
      } else {
        parts.push(due && due > now ? "следующий показ: " + formatDueMoment(due, now) : "пора повторить");
      }
    } else {
      parts.push(String(state));
    }
    if (s.suspended) parts.push("отложена — не участвует в тренировке " + modeLabel);
    if (s.leech) parts.push("трудная карточка");
    if (state === "learning" || state === "relearning" || state === "review") {
      const ease = Number(s.ease);
      parts.push("оценок: " + (Number(s.reps) || 0));
      parts.push("срывов: " + (Number(s.lapses) || 0));
      parts.push("лёгкость: " + (Number.isFinite(ease) ? ease : 2.5).toFixed(2));
    }
    return parts.join(" · ");
  }

  function cardStatusHtml(stats, modeLabel) {
    const state = stats && stats.state ? stats.state : "new";
    const title = ' title="' + esc(modeStatusTitle(stats, modeLabel)) + '"';
    let base;
    if (state === "learning" || state === "relearning") base = '<span class="badge badge-learning"' + title + ">Изучается</span>";
    else if (state === "review") base = '<span class="badge badge-review"' + title + ">Повторение</span>";
    else if (state === "new") base = '<span class="badge badge-new"' + title + ">Новая</span>";
    else base = '<span class="badge badge-new"' + title + ">" + esc(state) + "</span>";
    if (stats && stats.suspended) {
      base += '<span class="badge badge-suspended" title="Карточка отложена в этом режиме и не попадает в тренировку">Отложена</span>';
    }
    if (stats && stats.leech) {
      base += '<span class="badge badge-leech" title="Трудная карточка: число срывов достигло порога">Трудная</span>';
    }
    return base;
  }

  function cardModeState(card, mode) {
    const stats = cardModeStats(card, mode);
    return stats && stats.state ? stats.state : "new";
  }

  function cardModeStatusHtml(card, mode) {
    const stats = cardModeStats(card, mode);
    const suspended = !!stats.suspended;
    const modeLabel = mode === "anki" ? "Anki/Quizlet" : "Writing";
    const title = suspended
      ? "Вернуть карточку в тренировку (" + modeLabel + ")"
      : "Отложить карточку и не показывать в тренировке (" + modeLabel + ")";
    return (
      '<div class="status-wrap">' +
        '<span class="status-badges">' + cardStatusHtml(stats, modeLabel) + "</span>" +
        '<button type="button" class="status-toggle" data-action="suspend" data-id="' + card.id + '" data-mode="' + mode + '" title="' + esc(title) + '">' +
          (suspended ? "Вернуть" : "Отложить") +
        "</button>" +
      "</div>"
    );
  }

  /* ----------------------------------------------------------- sort / head */

  function sortCards(list, sortKey) {
    const match = /^(writing|anki)-(asc|desc)$/.exec(sortKey || "");
    if (!match) return list;
    const mode = match[1];
    const direction = match[2] === "desc" ? -1 : 1;
    const rank = (card) => {
      const value = STATUS_RANK[cardModeState(card, mode)];
      return value === undefined ? 99 : value;
    };
    return list.slice().sort((a, b) => {
      const diff = rank(a) - rank(b);
      if (diff !== 0) return diff * direction;
      return (a.idx - b.idx) || (a.id - b.id);
    });
  }

  function sortOptionsHtml(selected) {
    const current = SORT_OPTIONS.some((option) => option.value === selected) ? selected : "default";
    return SORT_OPTIONS.map((option) =>
      '<option value="' + option.value + '"' + (option.value === current ? " selected" : "") + ">" + esc(option.label) + "</option>"
    ).join("");
  }

  function sortHeadHtml(mode, label) {
    const sort = HD.state.cardsSort || "default";
    const asc = sort === mode + "-asc";
    const desc = sort === mode + "-desc";
    const cls = "status-head" + (asc ? " is-sorted-asc" : desc ? " is-sorted-desc" : "");
    const aria = asc ? "ascending" : desc ? "descending" : "none";
    let title;
    if (asc) title = label + ": новые → повторение. Нажмите, чтобы сменить на «повторение → новые»";
    else if (desc) title = label + ": повторение → новые. Нажмите, чтобы вернуть порядок по №";
    else title = "Сортировать: " + label + " — новые → повторение";
    return (
      '<th class="' + cls + '" data-mode="' + mode + '" aria-sort="' + aria + '">' +
        '<button type="button" class="th-sort" data-sort-mode="' + mode + '" title="' + esc(title) + '">' + label + "</button>" +
      "</th>"
    );
  }

  function cardsHeadHtml(allScope) {
    return (
      "<tr>" +
        "<th>№</th>" +
        (allScope ? '<th class="deck-col">Колода</th>' : "") +
        "<th>Слово</th><th>Иероглифы</th><th>Пиньинь</th>" +
        sortHeadHtml("writing", "Writing") +
        sortHeadHtml("anki", "Anki/Quizlet") +
        '<th aria-label="Действия"></th>' +
      "</tr>"
    );
  }

  /* ------------------------------------------------------------ deck scope */

  function currentDeck() {
    const decks = HD.state.decks || [];
    return decks.find((deck) => deck.id === HD.state.cardsDeckId) || decks[0] || null;
  }

  function deckScopeValue() {
    if (HD.state.cardsAllDecks) return "all";
    return HD.state.cardsDeckId == null ? "all" : HD.state.cardsDeckId;
  }

  function columnCount(allScope) {
    return allScope ? 8 : 7;
  }

  function shortDeckTitle(title) {
    const text = String(title || "").trim();
    if (!text) return "Колода";
    return text.split(" · ")[0] || text;
  }

  function deckOptionsHtml(scopeValue) {
    const decks = HD.state.decks || [];
    const total = decks.reduce((sum, deck) => sum + (Number(deck.cards_count) || 0), 0);
    const selected = scopeValue === "all" ? "all" : String(scopeValue == null ? "" : scopeValue);
    return (
      '<option value="all"' + (selected === "all" ? " selected" : "") + ">Все колоды · " + formatSpaces(total) + "</option>" +
      decks.map((deck) => {
        const value = String(deck.id);
        return (
          '<option value="' + esc(value) + '"' + (value === selected ? " selected" : "") + ">" +
            esc(deck.title) + " · " + (deck.cards_count || 0) +
          "</option>"
        );
      }).join("")
    );
  }

  /* ------------------------------------------------------------- rendering */

  function syncSearchClearUi() {
    const view = HD.els.view;
    const btn = $("#cards-search-clear", view);
    const input = $("#cards-search", view);
    if (btn) btn.hidden = !(input && input.value);
  }

  function renderCardsRows() {
    HD.stopAudio();
    window.clearTimeout(searchTimer);
    searchTimer = 0;
    const view = HD.els.view;
    const tbody = $("#cards-tbody", view);
    if (!tbody) return;
    const allScope = !!HD.state.cardsAllDecks;
    const cols = columnCount(allScope);
    const thead = view.querySelector(".cards-table thead");
    if (thead) thead.innerHTML = cardsHeadHtml(allScope);

    const all = HD.state.cards || [];
    const rawQuery = HD.state.cardsQuery || "";
    const tokens = parseSearchTokens(rawQuery);
    const filterValue = filterSelectValue(HD.state.cardsFilter);
    const filterInfo = parseCardsFilter(filterValue);
    const needles = tokens.map((token) => ({
      raw: token,
      ru: ruKey(token),
      py: pinyinSearchKey(token),
    }));

    const filtered = [];
    for (const card of all) {
      if (filterInfo && !matchesCardsFilter(card, filterInfo)) continue;
      if (needles.length) {
        const keys = {
          idx: String(card.idx),
          ru: ruKey(card.ru),
          hanzi: String(card.hanzi || ""),
          py: pinyinSearchKey(card.pinyin),
        };
        let ok = true;
        for (const needle of needles) {
          if (needle.raw === keys.idx) continue;
          if (needle.ru && keys.ru.includes(needle.ru)) continue;
          if (keys.hanzi.includes(needle.raw)) continue;
          if (needle.py && keys.py.includes(needle.py)) continue;
          ok = false;
          break;
        }
        if (!ok) continue;
      }
      filtered.push(card);
    }
    const sorted = sortCards(filtered, HD.state.cardsSort);

    const active = needles.length > 0 || !!filterInfo;
    const countEl = $("#cards-count", view);
    if (countEl) {
      const total = formatSpaces(all.length);
      const found = formatSpaces(filtered.length);
      countEl.textContent = active ? "Найдено " + found + " из " + total : "Карточек: " + total;
    }
    if (!sorted.length) {
      const hasFilters = needles.length > 0 || !!filterInfo;
      const message = !all.length
        ? (allScope ? "Карточек пока нет" : "В колоде пока нет карточек")
        : "Ничего не найдено";
      tbody.innerHTML =
        '<tr><td colspan="' + cols + '"><div class="cards-empty">' + message +
          (all.length && hasFilters
            ? '<div><button type="button" class="btn btn-secondary btn-sm" id="cards-reset-filters">Сбросить поиск и фильтр</button></div>'
            : "") +
        "</div></td></tr>";
      return;
    }

    const shown = sorted.slice(0, cardsVisible);
    const moreCount = sorted.length - shown.length;
    const rowsHtml = shown.map((card) => {
      const hitChars = new Set();
      if (needles.length) {
        for (const needle of needles) {
          const token = needle.raw;
          if (token && card.hanzi.includes(token)) {
            for (const ch of token) hitChars.add(ch);
          }
        }
      }
      const ruHtml = needles.length ? highlightRu(card.ru, tokens) : esc(card.ru);
      const pinyinHtml = needles.length ? highlightPinyin(card.pinyin, tokens) : esc(card.pinyin);
      return (
        "<tr>" +
          '<td class="col-idx">' + card.idx + "</td>" +
          (allScope
            ? '<td class="deck-cell"><span class="deck-chip" title="' + esc(card.deck_title || "") + '">' +
              esc(shortDeckTitle(card.deck_title)) + "</span></td>"
            : "") +
          '<td class="ru-cell">' + ruHtml + "</td>" +
          '<td class="hanzi-cell">' +
            '<span class="hanzi-text hanzi-clickable" lang="zh">' + HD.hanziHtml(card.hanzi, { hits: hitChars }) + "</span>" +
            (card.audio
              ? '<button type="button" class="row-say" data-action="say" data-id="' + card.id + '" aria-label="Прослушать: ' + esc(card.hanzi) + '" title="Прослушать">' + HD.SAY_ICON + "</button>"
              : "") +
          "</td>" +
          '<td class="pinyin-cell">' + pinyinHtml + "</td>" +
          '<td class="status-cell" data-mode="writing">' + cardModeStatusHtml(card, "writing") + "</td>" +
          '<td class="status-cell" data-mode="anki">' + cardModeStatusHtml(card, "anki") + "</td>" +
          '<td class="actions-cell">' +
            '<button type="button" class="row-btn" data-action="edit" data-id="' + card.id + '">Изменить</button>' +
            '<button type="button" class="row-btn is-danger" data-action="delete" data-id="' + card.id + '">Удалить</button>' +
          "</td>" +
        "</tr>"
      );
    }).join("");
    const moreHtml = moreCount > 0
      ? '<tr class="cards-more-row"><td colspan="' + cols + '"><button type="button" class="btn btn-secondary btn-sm" id="cards-more">Показать ещё ' +
        Math.min(PAGE_SIZE, moreCount) + "</button>" +
        '<span class="cards-more-note">Показано ' + formatSpaces(shown.length) +
        " из " + formatSpaces(sorted.length) + "</span></td></tr>"
      : "";
    tbody.innerHTML = rowsHtml + moreHtml;
  }

  function syncCardsHeadActions() {
    const view = HD.els.view;
    const allScope = !!HD.state.cardsAllDecks;
    const setAction = (id, title, disabled) => {
      const btn = $("#" + id, view);
      if (!btn) return;
      btn.disabled = disabled;
      if (title) btn.title = title;
      else btn.removeAttribute("title");
    };
    setAction(
      "reset-cards-writing",
      allScope ? "Выберите колоду, чтобы сбросить статусы Writing" : "Сбросить статусы Writing в выбранной колоде",
      allScope
    );
    setAction(
      "reset-cards-anki",
      allScope ? "Выберите колоду, чтобы сбросить статусы Anki/Quizlet" : "Сбросить статусы Anki/Quizlet в выбранной колоде",
      allScope
    );
    setAction("add-card", allScope ? "Выберите колоду, чтобы добавить карточку" : "", allScope);
  }

  function clearCardsSearch(focus) {
    window.clearTimeout(searchTimer);
    searchTimer = 0;
    HD.state.cardsQuery = "";
    const input = $("#cards-search", HD.els.view);
    if (input) {
      input.value = "";
      if (focus) input.focus();
    }
    cardsVisible = PAGE_SIZE;
    syncSearchClearUi();
    renderCardsRows();
  }

  function resetCardsSearchAndFilter(focus) {
    window.clearTimeout(searchTimer);
    searchTimer = 0;
    HD.state.cardsQuery = "";
    HD.state.cardsFilter = "all";
    const view = HD.els.view;
    const input = $("#cards-search", view);
    if (input) {
      input.value = "";
      if (focus) input.focus();
    }
    const filterSelect = $("#cards-filter", view);
    if (filterSelect) filterSelect.value = "all";
    cardsVisible = PAGE_SIZE;
    syncSearchClearUi();
    renderCardsRows();
  }

  function handleKeydown(event) {
    if (HD.isAndroid) return;
    if (event.defaultPrevented) return;
    const target = event.target;
    const tag = target && target.tagName;
    const editable = !!target && (
      tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable
    );
    const isSearch = !!target && target.id === "cards-search";
    const mod = event.ctrlKey || event.metaKey;

    if (mod && !event.altKey && !event.shiftKey && (event.code === "KeyF" || (event.key || "").toLowerCase() === "f")) {
      const input = $("#cards-search", HD.els.view);
      if (input) {
        event.preventDefault();
        input.focus();
        input.select();
      }
      return;
    }
    if (editable) {
      if (isSearch && event.key === "Escape") {
        event.preventDefault();
        if (target.value) clearCardsSearch(true);
        else target.blur();
      }
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.code === "Slash" || event.code === "NumpadDivide" || event.key === "/") {
      const input = $("#cards-search", HD.els.view);
      if (input) {
        event.preventDefault();
        input.focus();
        input.select();
      }
      return;
    }
    if (event.key === "Escape") {
      if ((HD.state.cardsQuery || "") !== "" || filterSelectValue(HD.state.cardsFilter) !== "all") {
        event.preventDefault();
        resetCardsSearchAndFilter(false);
      }
    }
  }

  function renderCards() {
    const view = HD.els.view;
    const deck = currentDeck();
    const allScope = !!HD.state.cardsAllDecks;
    const deckValue = allScope ? "all" : (deck ? String(deck.id) : "all");
    const disabledAttr = allScope ? " disabled" : "";
    const writingTitle = allScope
      ? "Выберите колоду, чтобы сбросить статусы Writing"
      : "Сбросить статусы Writing в выбранной колоде";
    const ankiTitle = allScope
      ? "Выберите колоду, чтобы сбросить статусы Anki/Quizlet"
      : "Сбросить статусы Anki/Quizlet в выбранной колоде";
    const addTitle = allScope ? ' title="Выберите колоду, чтобы добавить карточку"' : "";
    view.innerHTML =
      '<div class="page cards-page">' +
        '<div class="page-head">' +
          "<h1>Карточки</h1>" +
          '<div class="page-head-actions">' +
            '<button type="button" class="btn btn-secondary" id="reset-cards-writing" title="' + writingTitle + '"' + disabledAttr + ">Сбросить Writing</button>" +
            '<button type="button" class="btn btn-secondary" id="reset-cards-anki" title="' + ankiTitle + '"' + disabledAttr + ">Сбросить Anki</button>" +
            '<button type="button" class="btn btn-primary" id="add-card"' + addTitle + disabledAttr + ">Новая карточка</button>" +
          "</div>" +
        "</div>" +
        '<section class="panel cards-panel">' +
          '<div class="cards-toolbar">' +
            '<div class="search-box">' +
              '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>' +
              '<input id="cards-search" type="search" placeholder="Поиск по слову, иероглифам или пиньиню" aria-label="Поиск по карточкам" title="Слова через пробел — все должны совпасть; фраза в кавычках — целиком' + (HD.isAndroid ? "" : ". / или Ctrl+F — перейти к поиску") + '" autocomplete="off" value="' + esc(HD.state.cardsQuery || "") + '">' +
              '<button type="button" class="search-clear" id="cards-search-clear" aria-label="Очистить поиск" title="Очистить поиск' + (HD.isAndroid ? "" : " (Esc)") + '"' + ((HD.state.cardsQuery || "") ? "" : " hidden") + ">×</button>" +
            "</div>" +
            '<div class="cards-filters">' +
              '<label class="sort-select-wrap" for="cards-sort">' +
                '<span class="deck-select-label">Сортировка</span>' +
                '<select id="cards-sort" class="select-input" aria-label="Сортировка карточек" title="Сортировка по статусу Writing или Anki/Quizlet">' + sortOptionsHtml(HD.state.cardsSort) + "</select>" +
              "</label>" +
              '<label class="filter-select-wrap" for="cards-filter">' +
                '<span class="deck-select-label">Фильтр</span>' +
                '<select id="cards-filter" class="select-input" aria-label="Фильтр по статусу" title="Оставить карточки с выбранным статусом Writing или Anki/Quizlet">' + filterOptionsHtml(HD.state.cardsFilter) + "</select>" +
              "</label>" +
              '<label class="deck-select-wrap" for="cards-deck">' +
                '<span class="deck-select-label">Колода</span>' +
                '<select id="cards-deck" class="select-input" aria-label="Колода" title="Колода для списка или все колоды сразу">' + deckOptionsHtml(deckValue) + "</select>" +
              "</label>" +
            "</div>" +
          "</div>" +
          '<div class="cards-meta">' +
            '<span class="cards-count" id="cards-count"></span>' +
          "</div>" +
          '<div class="table-scroll">' +
            '<table class="cards-table">' +
              "<thead>" + cardsHeadHtml(allScope) + "</thead>" +
              '<tbody id="cards-tbody"></tbody>' +
            "</table>" +
          "</div>" +
        "</section>" +
        '<p class="cards-footnote">В колонках Writing и Anki/Quizlet — независимые статусы слова; список можно сортировать по порядку или по статусу Writing / Anki/Quizlet (в том числе кликом по заголовку колонки). Кнопка «Отложить» убирает карточку из тренировок этого режима (бейдж «Отложена»), «Вернуть» — возвращает обратно; бейдж «Трудная» отмечает карточки, у которых число срывов достигло порога из настроек, а подсказка на бейдже статуса показывает срок, интервал, число оценок, срывов и лёгкость. Поиск понимает несколько слов (все должны совпасть; фраза в кавычках ищется целиком), иероглифы, пиньинь с тонами, цифрами и без тонов, номер карточки; буквы ё и е не различаются, совпадения подсвечиваются. В селекторе колод «Все колоды» показывает сквозной список и поиск по всем колодам с колонкой «Колода», а «Фильтр» оставляет карточки с выбранным статусом, отложенные или трудные. ' + (HD.isAndroid ? "Крестик в поле очищает поиск и фильтр." : "Клавиша / или Ctrl+F переводит фокус в поиск, Esc очищает поиск и фильтр.") + ' Нажмите на иероглиф, чтобы увидеть его состав и значения частей. Значок динамика проигрывает произношение слова.</p>' +
      "</div>";

    const addBtn = $("#add-card", view);
    if (addBtn) addBtn.addEventListener("click", () => openCardModal(null));
    const resetWriting = $("#reset-cards-writing", view);
    if (resetWriting) resetWriting.addEventListener("click", () => confirmResetCards("writing"));
    const resetAnki = $("#reset-cards-anki", view);
    if (resetAnki) resetAnki.addEventListener("click", () => confirmResetCards("anki"));
    const search = $("#cards-search", view);
    if (search) {
      search.addEventListener("input", () => {
        HD.state.cardsQuery = search.value;
        syncSearchClearUi();
        cardsVisible = PAGE_SIZE;
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
          searchTimer = 0;
          renderCardsRows();
        }, 120);
      });
    }
    const searchClear = $("#cards-search-clear", view);
    if (searchClear) {
      searchClear.addEventListener("click", () => clearCardsSearch(true));
    }
    const sortSelect = $("#cards-sort", view);
    if (sortSelect) {
      sortSelect.addEventListener("change", () => {
        HD.state.cardsSort = sortSelect.value;
        cardsVisible = PAGE_SIZE;
        renderCardsRows();
      });
    }
    const filterSelect = $("#cards-filter", view);
    if (filterSelect) {
      filterSelect.addEventListener("change", () => {
        HD.state.cardsFilter = filterSelectValue(filterSelect.value);
        cardsVisible = PAGE_SIZE;
        renderCardsRows();
      });
    }
    const deckSelect = $("#cards-deck", view);
    if (deckSelect) {
      deckSelect.addEventListener("change", () => {
        if (deckSelect.value === "all") {
          HD.state.cardsAllDecks = true;
        } else {
          HD.state.cardsAllDecks = false;
          HD.state.cardsDeckId = Number(deckSelect.value);
        }
        cardsVisible = PAGE_SIZE;
        loadDeckCards();
      });
    }
    const thead = view.querySelector(".cards-table thead");
    if (thead) {
      thead.addEventListener("click", (event) => {
        const btn = event.target.closest("button.th-sort");
        if (!btn) return;
        const mode = btn.dataset.sortMode === "anki" ? "anki" : "writing";
        const current = HD.state.cardsSort || "default";
        const asc = mode + "-asc";
        const desc = mode + "-desc";
        HD.state.cardsSort = current === asc ? desc : current === desc ? "default" : asc;
        const select = $("#cards-sort", view);
        if (select) select.value = HD.state.cardsSort;
        cardsVisible = PAGE_SIZE;
        renderCardsRows();
      });
    }
    const tbody = $("#cards-tbody", view);
    if (tbody) {
      tbody.addEventListener("click", (event) => {
        if (event.target.closest("#cards-more")) {
          cardsVisible += PAGE_SIZE;
          renderCardsRows();
          return;
        }
        if (event.target.closest("#cards-reset-filters")) {
          resetCardsSearchAndFilter(false);
          return;
        }
        const btn = event.target.closest("button[data-action]");
        if (!btn) return;
        const id = Number(btn.dataset.id);
        const card = (HD.state.cards || []).find((item) => item.id === id);
        if (!card) return;
        if (btn.dataset.action === "say") HD.playAudio(card.audio, btn, "card:" + card.id);
        else if (btn.dataset.action === "suspend") toggleSuspend(card, btn.dataset.mode === "anki" ? "anki" : "writing", btn);
        else if (btn.dataset.action === "edit") openCardModal(card);
        else if (btn.dataset.action === "delete") confirmDeleteCard(card);
      });
    }
    renderCardsRows();
    syncSearchClearUi();
  }

  /* -------------------------------------------------------------- loading */

  async function toggleSuspend(card, mode, btn) {
    const next = !cardModeStats(card, mode).suspended;
    if (btn) btn.disabled = true;
    try {
      const res = await HD.api("/api/cards/" + card.id + "/suspend", {
        method: "POST",
        body: { mode, suspended: next },
      });
      const target = (HD.state.cards || []).find((item) => item.id === card.id) || card;
      if (res.modes) {
        target.modes = res.modes;
        const writing = res.modes.writing || {};
        // Legacy top-level fields mirror Writing.
        target.suspended = !!writing.suspended;
        target.leech = !!writing.leech;
      }
      try {
        const ov = await HD.api("/api/overview");
        HD.state.decks = ov.decks || HD.state.decks;
      } catch (_err) {
        /* keep the previous deck statistics */
      }
      if (HD.state.view === "cards") renderCardsRows();
      const label = mode === "anki" ? "Anki/Quizlet" : "Writing";
      HD.showToast(
        next ? "Карточка отложена (" + label + ")." : "Карточка возвращена в тренировку (" + label + ").",
        "ok"
      );
    } catch (err) {
      if (btn) btn.disabled = false;
      HD.showToast((err && err.message) || "Не удалось изменить статус карточки.", "error");
    }
  }

  async function fetchCardsForScope() {
    const data = await HD.api(cardsListUrl(HD.state.cardsAllDecks ? null : HD.state.cardsDeckId));
    return data.cards || [];
  }

  async function loadDeckCards() {
    const view = HD.els.view;
    const seq = ++loadSeq;
    const allScope = !!HD.state.cardsAllDecks;
    cardsVisible = PAGE_SIZE;
    syncCardsHeadActions();
    const tbody = $("#cards-tbody", view);
    if (tbody) {
      tbody.innerHTML = '<tr><td colspan="' + columnCount(allScope) + '"><div class="cards-empty">Загружаем карточки…</div></td></tr>';
    }
    const thead = view.querySelector(".cards-table thead");
    if (thead) thead.innerHTML = cardsHeadHtml(allScope);
    try {
      const cards = await fetchCardsForScope();
      if (seq !== loadSeq || HD.state.view !== "cards") return;
      HD.state.cards = cards;
      renderCardsRows();
    } catch (err) {
      if (seq !== loadSeq || HD.state.view !== "cards") return;
      HD.state.cards = [];
      if (tbody) {
        tbody.innerHTML = '<tr><td colspan="' + columnCount(allScope) + '"><div class="cards-empty">' + esc(err.message || "Не удалось загрузить карточки") + "</div></td></tr>";
      }
    }
  }

  async function refreshCards() {
    const view = HD.els.view;
    const seq = ++loadSeq;
    const results = await Promise.all([
      HD.api(cardsListUrl(HD.state.cardsAllDecks ? null : HD.state.cardsDeckId)),
      HD.api("/api/overview").catch(() => null),
    ]);
    if (seq !== loadSeq) return;
    const data = results[0];
    const ov = results[1];
    HD.state.cards = data.cards || [];
    if (ov && ov.decks) HD.state.decks = ov.decks;
    const select = $("#cards-deck", view);
    if (select) select.innerHTML = deckOptionsHtml(deckScopeValue());
    syncCardsHeadActions();
    if (HD.state.view === "cards") renderCardsRows();
  }

  /* ---------------------------------------------------------------- modal */

  function openCardModal(card) {
    HD.stopAudio();
    const isEdit = !!card;
    const deck = currentDeck();
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">' + (isEdit ? "Изменить карточку" : "Новая карточка") + '</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<form id="card-form" novalidate>' +
              '<div class="form-error" id="card-form-error" hidden></div>' +
              (deck && !isEdit
                ? '<p class="modal-note card-deck-note">Колода: <b>' + esc(deck.title) + "</b></p>"
                : "") +
              '<div class="form-field">' +
                '<label for="cf-ru">По-русски</label>' +
                '<textarea id="cf-ru" class="text-input" name="ru" rows="2" maxlength="140" placeholder="привет">' + esc(card ? card.ru : "") + "</textarea>" +
              "</div>" +
              '<div class="form-grid">' +
                '<div class="form-field">' +
                  '<label for="cf-hanzi">Иероглифы</label>' +
                  '<input id="cf-hanzi" class="text-input hanzi-input" name="hanzi" lang="zh" autocomplete="off" spellcheck="false" placeholder="你好" value="' + esc(card ? card.hanzi : "") + '">' +
                "</div>" +
                '<div class="form-field">' +
                  '<label for="cf-pinyin">Пиньинь</label>' +
                  '<input id="cf-pinyin" class="text-input pinyin-field-input" name="pinyin" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="nǐ hǎo" value="' + esc(card ? card.pinyin : "") + '">' +
                "</div>" +
              "</div>" +
              (isEdit && (card.has_example || card.example_hanzi || (card.example && card.example.hanzi))
                ? '<p class="modal-note">Если изменить иероглифы или пиньинь, прогресс карточки сбросится, а контекст и записи будут очищены.</p>'
                : "") +
              '<div class="modal-actions">' +
                '<button type="button" class="btn btn-ghost" data-close-modal>Отмена</button>' +
                '<button type="submit" class="btn btn-primary" id="card-submit">' + (isEdit ? "Сохранить" : "Добавить") + "</button>" +
              "</div>" +
            "</form>" +
          "</div>" +
        "</div>" +
      "</div>";
    HD.mountModal(html);

    const form = $("#card-form");
    if (!form) return;
    const ruInput = $("#cf-ru", form);
    const hanziInput = $("#cf-hanzi", form);
    const pinyinInput = $("#cf-pinyin", form);
    const errorBox = $("#card-form-error", form);
    const submitBtn = $("#card-submit", form);

    window.Pinyin.attachToneInput(pinyinInput);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      errorBox.hidden = true;
      const payload = {
        ru: ruInput.value,
        hanzi: hanziInput.value,
        pinyin: window.Pinyin.numericToMarks(pinyinInput.value),
      };
      if (!isEdit && deck) payload.deck_id = deck.id;
      submitBtn.disabled = true;
      try {
        const res = isEdit
          ? await HD.api("/api/cards/" + card.id, { method: "PUT", body: payload })
          : await HD.api("/api/cards", { method: "POST", body: payload });
        HD.closeModal();
        await refreshCards();
        if (isEdit) {
          HD.showToast(res.progress_reset ? "Сохранено. Прогресс сброшен." : "Сохранено.", "ok");
        } else {
          HD.showToast("Карточка добавлена.", "ok");
        }
      } catch (err) {
        errorBox.textContent = err.message || "Не удалось сохранить карточку.";
        errorBox.hidden = false;
        submitBtn.disabled = false;
      }
    });
  }

  function confirmResetCards(mode) {
    HD.stopAudio();
    const deck = currentDeck();
    if (!deck) return;
    const isAnki = mode === "anki";
    const targetMode = isAnki ? "anki" : "writing";
    const label = isAnki ? "Anki" : "Writing";
    const fullLabel = isAnki ? "Anki/Quizlet" : "Writing";
    const otherLabel = isAnki ? "Writing" : "Anki/Quizlet";
    const total = deck.cards_count || 0;
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">Сбросить статус ' + label + '?</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<p class="modal-text">Все карточки колоды <b>' + esc(deck.title) + "</b> (" + total + ") в режиме <b>" + fullLabel + "</b> вернутся в состояние «Новая». Прогресс и расписание «" + fullLabel + "» будут очищены; статусы «" + otherLabel + "», карточки, контекст и аудио сохранятся.</p>" +
            '<div class="modal-actions">' +
              '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
              '<button type="button" class="btn btn-primary" id="confirm-reset-cards">Сбросить ' + label + "</button>" +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>";
    HD.mountModal(html);
    const btn = $("#confirm-reset-cards");
    if (!btn) return;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Сбрасываем…";
      try {
        const res = await HD.api("/api/decks/" + deck.id + "/reset", { method: "POST", body: { mode: targetMode } });
        HD.closeModal();
        await refreshCards();
        const n = res.reset || 0;
        HD.showToast("Статус " + label + " сброшен: " + n + " " + HD.plural(n, ["карточка", "карточки", "карточек"]) + ".", "ok");
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Сбросить " + label;
        HD.showToast(err.message || "Не удалось сбросить статус.", "error");
      }
    });
  }

  function confirmDeleteCard(card) {
    HD.stopAudio();
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">Удалить карточку?</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<p class="modal-text">Карточка и её прогресс будут удалены.</p>' +
            '<div class="modal-quote"><b lang="zh">' + esc(card.hanzi) + "</b><span>" + esc(card.ru) + " · " + esc(card.pinyin) + "</span></div>" +
            '<div class="modal-actions">' +
              '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
              '<button type="button" class="btn btn-danger" id="confirm-delete">Удалить</button>' +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>";
    HD.mountModal(html);
    const btn = $("#confirm-delete");
    if (!btn) return;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Удаляем…";
      try {
        await HD.api("/api/cards/" + card.id, { method: "DELETE" });
        HD.closeModal();
        await refreshCards();
        HD.showToast("Карточка удалена.", "ok");
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Удалить";
        HD.showToast(err.message || "Не удалось удалить карточку.", "error");
      }
    });
  }

  HD.pages.cards = {
    async enter(seq) {
      HD.els.view.innerHTML = loadingHtml("Загружаем карточки…");
      const ov = await HD.api("/api/overview");
      if (seq !== HD.routeSeq) return;
      const decks = ov.decks || [];
      HD.state.decks = decks;
      if (HD.state.cardsDeckId && !decks.some((deck) => deck.id === HD.state.cardsDeckId)) {
        HD.state.cardsDeckId = null;
      }
      if (!HD.state.cardsDeckId && decks.length) HD.state.cardsDeckId = decks[0].id;
      cardsVisible = PAGE_SIZE;
      loadSeq += 1;
      const data = await HD.api(cardsListUrl(HD.state.cardsAllDecks ? null : HD.state.cardsDeckId));
      if (seq !== HD.routeSeq) return;
      HD.state.cards = data.cards || [];
      renderCards();
    },
    handleKeydown,
  };
})();
