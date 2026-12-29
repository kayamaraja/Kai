/* Statistics tab: review history summary, activity chart, decks and recent ratings. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, loadingHtml } = HD;
  const RANGE_KEY = "kai-stats-days";
  const RANGES = [
    { value: 7, label: "7 дней" },
    { value: 30, label: "30 дней" },
    { value: 90, label: "90 дней" },
  ];

  let statsDays = 30;
  try {
    const saved = Number(localStorage.getItem(RANGE_KEY));
    if (RANGES.some((item) => item.value === saved)) statsDays = saved;
  } catch (_err) {
    /* ignore */
  }
  let loadSeq = 0;

  function number(value) {
    return Number(value || 0).toLocaleString("ru-RU");
  }

  function pluralReviews(n) {
    return HD.plural(n, ["повторение", "повторения", "повторений"]);
  }

  function percent(counts) {
    if (!counts || !counts.checked) return null;
    return Math.round((counts.correct / counts.checked) * 100);
  }

  function pctText(counts) {
    const value = percent(counts);
    return value === null ? "—" : value + "%";
  }

  function pctTitle(label, counts) {
    if (!counts || !counts.checked) return label + ": пока нет проверенных ответов";
    return label + ": верно " + counts.correct + " из " + counts.checked;
  }

  function formatDuration(ms) {
    const total = Math.max(0, Math.round(Number(ms || 0) / 1000));
    if (total < 60) return total + " с";
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    if (minutes < 60) return minutes + " мин" + (seconds ? " " + seconds + " с" : "");
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours + " ч" + (rest ? " " + rest + " мин" : "");
  }

  function timeLabel(ms) {
    const d = new Date(Number(ms) || 0);
    const now = new Date();
    const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    if (d.toDateString() === now.toDateString()) return "сегодня, " + hm;
    const dm = String(d.getDate()).padStart(2, "0") + "." + String(d.getMonth() + 1).padStart(2, "0");
    return dm + ", " + hm;
  }

  function modeLabel(mode) {
    return mode === "anki" ? "Anki/Quizlet" : "Writing";
  }

  function modeBadgeClass(mode) {
    return mode === "anki" ? "is-anki" : "is-writing";
  }

  function rangeOptionsHtml() {
    return RANGES.map((item) =>
      '<option value="' + item.value + '"' + (item.value === statsDays ? " selected" : "") + ">" + esc(item.label) + "</option>"
    ).join("");
  }

  function tilesHtml(data) {
    const totals = data.totals || {};
    const pinyin = totals.pinyin || { correct: 0, checked: 0 };
    const hanzi = totals.hanzi || { correct: 0, checked: 0 };
    const days = data.days || 30;
    const daysWord = HD.pluralDays(days);
    const streak = data.streak || 0;
    return (
      '<section class="stats-tiles" aria-label="Сводка">' +
        '<div class="panel stat-tile">' +
          '<div class="stat-tile-label">Повторений всего</div>' +
          '<div class="stat-tile-value" id="stat-total">' + number(totals.reviews) + "</div>" +
          '<div class="stat-tile-sub">сегодня: ' + number(data.today) + " · за " + days + " " + daysWord + ": " + number(data.range_reviews) + "</div>" +
        "</div>" +
        '<div class="panel stat-tile">' +
          '<div class="stat-tile-label">Серия дней</div>' +
          '<div class="stat-tile-value" id="stat-streak">' + number(streak) + "</div>" +
          '<div class="stat-tile-sub">' + esc(HD.pluralDays(streak)) + " подряд · лучшая: " + number(data.best_streak) + " · дней с занятиями: " + number(data.days_studied) + "</div>" +
        "</div>" +
        '<div class="panel stat-tile" title="' + esc(pctTitle("Пиньинь", pinyin)) + '">' +
          '<div class="stat-tile-label">Пиньинь</div>' +
          '<div class="stat-tile-value" id="stat-pinyin">' + pctText(pinyin) + "</div>" +
          '<div class="stat-tile-sub">' + (pinyin.checked ? "верно " + number(pinyin.correct) + " из " + number(pinyin.checked) : "пока нет проверок") + "</div>" +
        "</div>" +
        '<div class="panel stat-tile" title="' + esc(pctTitle("Иероглифы", hanzi)) + '">' +
          '<div class="stat-tile-label">Иероглифы</div>' +
          '<div class="stat-tile-value" id="stat-hanzi">' + pctText(hanzi) + "</div>" +
          '<div class="stat-tile-sub">' + (hanzi.checked ? "верно " + number(hanzi.correct) + " из " + number(hanzi.checked) : "пока нет проверок") + "</div>" +
        "</div>" +
      "</section>"
    );
  }

  function modeCardHtml(mode, m) {
    const share = m.reviews ? Math.round((m.good / m.reviews) * 100) : null;
    const shareText = share === null ? "—" : share + "%";
    const pinyin = m.pinyin || { correct: 0, checked: 0 };
    const hanzi = m.hanzi || { correct: 0, checked: 0 };
    const item = (label, value, cls, title) =>
      '<div class="stats-mode-item"' + (title ? ' title="' + esc(title) + '"' : "") + ">" +
        "<span>" + label + "</span><b" + (cls ? ' class="' + cls + '"' : "") + ">" + value + "</b></div>";
    return (
      '<section class="panel stats-mode" data-mode="' + mode + '">' +
        '<div class="stats-mode-head">' +
          '<span class="type-badge ' + modeBadgeClass(mode) + '">' + modeLabel(mode) + "</span>" +
          '<span class="stats-mode-total" id="stat-mode-' + mode + '-reviews">' + number(m.reviews) + " " + pluralReviews(m.reviews) + "</span>" +
        "</div>" +
        '<div class="stats-mode-share">' +
          '<div class="stats-share-bar" role="img" aria-label="Доля оценок «Хорошо»: ' + shareText + '"><span class="stats-share-good" style="width:' + (share || 0) + '%"></span></div>' +
          '<span class="stats-share-label">Хорошо: <b>' + shareText + "</b></span>" +
        "</div>" +
        '<div class="stats-mode-grid">' +
          item("Сегодня", number(m.today)) +
          item("Снова", number(m.again), "is-again") +
          item("Хорошо", number(m.good), "is-good") +
          item("Слов", number(m.unique_cards)) +
          item("Время", formatDuration(m.time_ms)) +
          item("Доля «Хорошо»", shareText) +
          item("Пиньинь", pctText(pinyin), "", pctTitle("Пиньинь · " + modeLabel(mode), pinyin)) +
          item("Иероглифы", pctText(hanzi), "", mode === "anki" ? "Иероглифы в Anki/Quizlet не проверяются" : pctTitle("Иероглифы · Writing", hanzi)) +
        "</div>" +
      "</section>"
    );
  }

  function chartHtml(daily) {
    const maxTotal = daily.reduce((max, day) => Math.max(max, day.total || 0), 0);
    if (!daily.length || maxTotal === 0) {
      return '<div class="stats-chart-empty">За выбранный период повторений нет.</div>';
    }
    const step = daily.length <= 7 ? 1 : daily.length <= 30 ? 5 : 15;
    const columns = daily.map((day, index) => {
      const writing = Number(day.writing || 0);
      const anki = Number(day.anki || 0);
      const tip = day.label + ": " + number(day.total) + " " + pluralReviews(day.total) +
        " (Writing " + number(writing) + ", Anki/Quizlet " + number(anki) + ")";
      const showLabel = index === daily.length - 1 || index % step === 0;
      const seg = (value, cls) =>
        value > 0
          ? '<span class="stats-seg ' + cls + '" style="height:' + ((value / maxTotal) * 100).toFixed(2) + '%"></span>'
          : "";
      return (
        '<div class="stats-day" data-date="' + esc(day.date) + '" title="' + esc(tip) + '">' +
          '<div class="stats-day-stack">' + seg(anki, "is-anki") + seg(writing, "is-writing") + "</div>" +
          '<span class="stats-day-label">' + (showLabel ? day.day : "") + "</span>" +
        "</div>"
      );
    }).join("");
    return (
      '<div class="stats-chart" id="stats-chart" data-days="' + daily.length + '">' + columns + "</div>" +
      '<div class="stats-chart-foot"><span>Максимум за день: ' + number(maxTotal) + "</span><span>" +
        esc(daily[0].label) + " — " + esc(daily[daily.length - 1].label) + "</span></div>"
    );
  }

  function distHtml(stats) {
    const fresh = Number(stats.new_count || 0);
    const learning = Number(stats.learning_count || 0);
    const review = Number(stats.review_count || 0);
    const suspended = Number(stats.suspended_count || 0);
    const total = fresh + learning + review;
    const width = (value) => (total ? ((value / total) * 100).toFixed(2) + "%" : "0%");
    const tip = "новые " + number(fresh) + ", изучается " + number(learning) + ", повторение " + number(review) +
      (suspended ? ", отложено " + number(suspended) : "");
    return (
      '<div class="stats-dist" title="' + esc(tip) + '">' +
        (fresh ? '<span class="stats-dist-seg is-new" style="width:' + width(fresh) + '%"></span>' : "") +
        (learning ? '<span class="stats-dist-seg is-learning" style="width:' + width(learning) + '%"></span>' : "") +
        (review ? '<span class="stats-dist-seg is-review" style="width:' + width(review) + '%"></span>' : "") +
      "</div>" +
      '<div class="stats-deck-counts">новые ' + number(fresh) + " · изучается " + number(learning) + " · повторение " + number(review) +
        (suspended ? " · отложено " + number(suspended) : "") + "</div>"
    );
  }

  function deckRowHtml(deck) {
    const modes = deck.modes || {};
    const reviews = deck.reviews || {};
    const writing = modes.writing || {};
    const anki = modes.anki || {};
    const wr = reviews.writing || { reviews: 0 };
    const ar = reviews.anki || { reviews: 0 };
    return (
      '<tr data-deck-id="' + deck.id + '">' +
        '<td class="stats-deck-name"><b>' + esc(deck.title) + "</b> " +
          (deck.builtin ? '<span class="deck-tag">Встроенная</span>' : '<span class="deck-tag deck-tag-imported">Импорт</span>') +
        "</td>" +
        '<td class="stats-num">' + number(deck.cards_count) + "</td>" +
        "<td>" + distHtml(writing) + "</td>" +
        "<td>" + distHtml(anki) + "</td>" +
        '<td class="stats-num">' + number(Number(wr.reviews || 0) + Number(ar.reviews || 0)) +
          '<span class="stats-sub">W ' + number(wr.reviews) + " · A " + number(ar.reviews) + "</span></td>" +
      "</tr>"
    );
  }

  function recentRowHtml(row) {
    return (
      "<tr>" +
        '<td class="stats-recent-time">' + esc(timeLabel(row.reviewed_at)) + "</td>" +
        '<td><span class="type-badge stats-recent-badge ' + modeBadgeClass(row.mode) + '">' + modeLabel(row.mode) + "</span></td>" +
        '<td class="stats-recent-word"><span class="hanzi-text" lang="zh">' + HD.hanziHtml(row.hanzi || "") + "</span>" +
          '<span class="stats-recent-ru">' + esc(row.ru || "") + "</span></td>" +
        '<td class="stats-recent-deck">' + esc(row.deck_title || "") + "</td>" +
        '<td><span class="stats-rating ' + (row.rating === "again" ? "is-again" : "is-good") + '">' +
          (row.rating === "again" ? "Снова" : "Хорошо") + "</span></td>" +
      "</tr>"
    );
  }

  function renderStatsPage(data) {
    const view = HD.els.view;
    const modes = data.modes || {};
    const daily = data.daily || [];
    const decks = data.decks || [];
    const recent = data.recent || [];
    const writing = modes.writing || {};
    const anki = modes.anki || {};
    view.innerHTML =
      '<div class="page stats-page">' +
        '<div class="page-head">' +
          "<h1>Статистика</h1>" +
          '<div class="page-head-actions">' +
            '<label class="sort-select-wrap" for="stats-range">' +
              '<span class="deck-select-label">Период</span>' +
              '<select id="stats-range" class="select-input" aria-label="Период графика активности">' + rangeOptionsHtml() + "</select>" +
            "</label>" +
            '<button type="button" class="btn btn-secondary" id="stats-refresh">Обновить</button>' +
          "</div>" +
        "</div>" +
        tilesHtml(data) +
        '<div class="stats-modes">' +
          modeCardHtml("writing", writing) +
          modeCardHtml("anki", anki) +
        "</div>" +
        '<section class="panel stats-panel">' +
          '<div class="stats-panel-head">' +
            "<h2>Активность</h2>" +
            '<div class="stats-legend"><span><i class="stats-dot is-writing"></i>Writing</span><span><i class="stats-dot is-anki"></i>Anki/Quizlet</span></div>' +
          "</div>" +
          chartHtml(daily) +
        "</section>" +
        '<section class="panel stats-panel stats-decks-panel">' +
          '<div class="stats-panel-head"><h2>По колодам</h2><span class="stats-panel-note">Прогресс и число оценок</span></div>' +
          '<div class="table-scroll"><table class="stats-table stats-decks-table">' +
            "<thead><tr><th>Колода</th><th>Карточек</th><th>Writing</th><th>Anki/Quizlet</th><th>Оценок</th></tr></thead>" +
            "<tbody>" + decks.map(deckRowHtml).join("") + "</tbody>" +
          "</table></div>" +
        "</section>" +
        '<section class="panel stats-panel stats-recent-panel">' +
          '<div class="stats-panel-head"><h2>Последние оценки</h2><span class="stats-panel-note">До 15 последних</span></div>' +
          (recent.length
            ? '<div class="table-scroll"><table class="stats-table stats-recent-table">' +
                "<thead><tr><th>Когда</th><th>Режим</th><th>Слово</th><th>Колода</th><th>Оценка</th></tr></thead>" +
                "<tbody>" + recent.map(recentRowHtml).join("") + "</tbody></table></div>"
            : '<div class="stats-empty">Пока нет оценок — начните тренировку, и здесь появится история.</div>') +
        "</section>" +
        '<p class="stats-footnote">Статистика считается по истории оценок. ' +
          (HD.isAndroid
            ? "Отмена оценки кнопкой «Отменить оценку» удаляет её из истории и пересчитывает сводку."
            : "Отмена оценки (" +
              esc(HD.formatHotkey(HD.hotkeyFor("hotkey_undo_rating", "ctrl+z"))) +
              ") удаляет её из истории и пересчитывает сводку.") +
        "</p>" +
      "</div>";

    const rangeSelect = $("#stats-range", view);
    if (rangeSelect) {
      rangeSelect.addEventListener("change", () => {
        const value = Number(rangeSelect.value);
        statsDays = RANGES.some((item) => item.value === value) ? value : 30;
        try {
          localStorage.setItem(RANGE_KEY, String(statsDays));
        } catch (_err) {
          /* ignore */
        }
        refreshStats(false);
      });
    }
    const refreshBtn = $("#stats-refresh", view);
    if (refreshBtn) refreshBtn.addEventListener("click", () => refreshStats(false));
  }

  async function refreshStats(showLoading) {
    const token = ++loadSeq;
    const route = HD.routeSeq;
    const view = HD.els.view;
    if (showLoading) view.innerHTML = loadingHtml("Загружаем статистику…");
    let data;
    try {
      data = await HD.api("/api/stats?days=" + encodeURIComponent(statsDays));
    } catch (err) {
      if (token !== loadSeq || route !== HD.routeSeq || HD.state.view !== "stats") return;
      HD.renderError(err);
      return;
    }
    if (token !== loadSeq || route !== HD.routeSeq || HD.state.view !== "stats") return;
    renderStatsPage(data);
  }

  HD.pages.stats = {
    async enter(_seq) {
      await refreshStats(true);
    },
  };
})();
