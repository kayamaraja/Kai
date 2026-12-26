/* Decks: list, details, import of Anki .apkg packages, deletion. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, loadingHtml } = HD;

  function cardsWord(n) {
    return n + " " + HD.plural(n, ["карточка", "карточки", "карточек"]);
  }

  function deckTag(deck) {
    return deck.builtin
      ? '<span class="deck-tag">встроенная</span>'
      : '<span class="deck-tag deck-tag-imported">импортированная</span>';
  }

  /* ------------------------------------------------------------ details */

  function modeStatsLine(stats) {
    const s = stats || {};
    return (
      "новых " + (s.new_count || 0) +
      " · изучается " + (s.learning_count || 0) +
      " · в повторении " + (s.review_count || 0) +
      " · к повторению " + (s.due_count || 0) +
      (s.suspended_count ? " · отложено " + s.suspended_count : "")
    );
  }

  function openDeckDetails(deck, opts) {
    const options = opts || {};
    const modes = deck.modes || {};
    const facts = [
      ["Карточек в колоде", String(deck.cards_count || 0)],
      ["Writing", modeStatsLine(modes.writing || deck)],
      ["Anki/Quizlet", modeStatsLine(modes.anki || deck)],
      ["База распознавания", options.supported ? options.supported.toLocaleString("ru-RU") + " иероглифов" : "—"],
      ["Формат исходника", deck.source_format || "—"],
      ["Исходный файл", deck.source_file || "—"],
      ["Добавлена", deck.created_at ? HD.formatDateFull(deck.created_at) : "—"],
    ];
    const note = deck.builtin
      ? "Свои слова можно добавлять в разделе " +
        '<button type="button" class="modal-link" data-goto="cards">Карточки</button> — они сразу участвуют в тренировках.'
      : "Импортированную колоду можно удалить здесь или на странице «Колоды» вместе с её карточками, прогрессом, историей и аудиофайлами.";
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal deck-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">' + esc(deck.title || "Колода") + '</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            (deck.full_title && deck.full_title !== deck.title ? '<p class="modal-text">' + esc(deck.full_title) + "</p>" : "") +
            '<div class="facts">' +
              facts.map((fact) =>
                '<div><div class="fact-label">' + esc(fact[0]) + '</div><div class="fact-value">' + esc(fact[1]) + "</div></div>"
              ).join("") +
            "</div>" +
            '<p class="modal-note">' + note + "</p>" +
            '<div class="modal-actions">' +
              (deck.builtin ? "" : '<button type="button" class="btn btn-ghost deck-delete" id="deck-details-delete">Удалить колоду</button>') +
              '<button type="button" class="btn btn-primary" id="deck-details-train">Тренироваться</button>' +
              '<button type="button" class="btn btn-secondary" data-close-modal data-autofocus>Закрыть</button>' +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>";
    HD.mountModal(html);
    const deleteBtn = $("#deck-details-delete");
    if (deleteBtn) {
      deleteBtn.addEventListener("click", () => confirmDeleteDeck(deck));
    }
    const trainBtn = $("#deck-details-train");
    if (trainBtn) {
      trainBtn.addEventListener("click", () => {
        HD.closeModal();
        HD.openTraining({ type: "anki", mode: "srs", deckId: deck.id });
      });
    }
    const go = $('#modal-root [data-goto="cards"]');
    if (go) {
      go.addEventListener("click", () => {
        HD.closeModal(false);
        HD.state.cardsDeckId = deck.id;
        HD.state.cardsAllDecks = false;
        HD.navigate("cards");
      });
    }
  }

  /* ------------------------------------------------------------- import */

  function importFormHtml() {
    return (
      '<div class="modal-backdrop">' +
        '<div class="modal import-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">Импорт колоды Anki</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<form id="import-form" novalidate>' +
              '<div class="form-error" id="import-error" hidden></div>' +
              '<label class="file-drop" for="import-file">' +
                '<span class="file-drop-title">Выберите файл колоды</span>' +
                '<span class="file-drop-sub">Формат Anki: .apkg (collection.anki21 или collection.anki2), до 150 МБ</span>' +
                '<input id="import-file" class="file-input" type="file" name="file" accept=".apkg">' +
                '<span class="file-drop-chosen" id="import-file-name" hidden></span>' +
              "</label>" +
              '<p class="modal-note">Иероглифы, пиньинь, перевод, примеры и аудио определяются из полей колоды автоматически. ' +
                "Карточки без пиньиня, длиннее 6 иероглифов или с иероглифами вне базы распознавания пропускаются. " +
                "Новый формат <code>collection.anki21b</code> (zstd) пока не поддерживается — переэкспортируйте колоду с совместимостью со старыми версиями Anki.</p>" +
              '<div class="modal-actions">' +
                '<button type="button" class="btn btn-ghost" data-close-modal>Отмена</button>' +
                '<button type="submit" class="btn btn-primary" id="import-submit">Импортировать</button>' +
              "</div>" +
            "</form>" +
          "</div>" +
        "</div>" +
      "</div>"
    );
  }

  function showImportError(message) {
    const box = document.getElementById("import-error");
    if (!box) return;
    box.textContent = message;
    box.hidden = false;
  }

  function importResultHtml(res) {
    const deck = res.deck || {};
    const skipped = Array.isArray(res.skipped) ? res.skipped : [];
    const facts = [
      ["Колода", deck.title || "—"],
      ["Импортировано карточек", String(res.imported || 0)],
      ["Пропущено заметок", String(res.skipped_count || 0)],
    ];
    const skippedHtml = skipped.length
      ? '<div class="import-skipped"><div class="comp-section-title">Пропущенные заметки</div><ul class="import-skipped-list">' +
        skipped.map((item) => "<li><b>#" + esc(item.note) + "</b> — " + esc(item.reason) + "</li>").join("") +
        "</ul>" +
        (res.skipped_count > skipped.length ? '<p class="modal-note">Показаны первые ' + skipped.length + " из " + esc(res.skipped_count) + ".</p>" : "") +
        "</div>"
      : "";
    return (
      '<div class="modal-backdrop">' +
        '<div class="modal import-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">Колода импортирована</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<div class="facts">' +
              facts.map((fact) =>
                '<div><div class="fact-label">' + esc(fact[0]) + '</div><div class="fact-value">' + esc(fact[1]) + "</div></div>"
              ).join("") +
            "</div>" +
            skippedHtml +
            '<p class="modal-note">Колода добавлена в список. Тренировать её можно в режиме Anki/Quizlet; в разделе «Карточки» её можно выбрать и отредактировать.</p>' +
            '<div class="modal-actions">' +
              '<button type="button" class="btn btn-ghost" id="import-done">К списку колод</button>' +
              '<button type="button" class="btn btn-primary" id="import-start" data-autofocus>Тренироваться</button>' +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>"
    );
  }

  function openImportModal(options) {
    const opts = options || {};
    const onImported = typeof opts.onImported === "function" ? opts.onImported : function () {};
    const onStart = typeof opts.onStart === "function"
      ? opts.onStart
      : function (deckId) { HD.openTraining({ type: "anki", mode: opts.mode || "srs", deckId }); };
    HD.stopAudio();
    HD.mountModal(importFormHtml());
    const form = $("#import-form");
    if (!form) return;
    const fileInput = $("#import-file", form);
    const submitBtn = $("#import-submit", form);
    const errorBox = $("#import-error", form);
    const fileName = $("#import-file-name", form);

    fileInput.addEventListener("change", () => {
      errorBox.hidden = true;
      const file = fileInput.files && fileInput.files[0];
      if (fileName) {
        if (file) {
          const mb = file.size / (1024 * 1024);
          const size = mb < 0.1
            ? Math.max(1, Math.round(file.size / 1024)) + " КБ"
            : mb.toFixed(1).replace(".", ",") + " МБ";
          fileName.textContent = "Выбран файл: " + file.name + " (" + size + ")";
          fileName.hidden = false;
        } else {
          fileName.textContent = "";
          fileName.hidden = true;
        }
      }
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      errorBox.hidden = true;
      const file = fileInput.files && fileInput.files[0];
      if (!file) {
        showImportError("Выберите файл колоды Anki (.apkg).");
        return;
      }
      if (!/\.apkg$/i.test(file.name)) {
        showImportError("Выберите файл колоды Anki (.apkg).");
        return;
      }
      const data = new FormData();
      data.append("file", file);
      submitBtn.disabled = true;
      submitBtn.textContent = "Импортируем…";
      try {
        const res = await HD.api("/api/decks/import", { method: "POST", body: data });
        onImported(res);
        HD.mountModal(importResultHtml(res));
        const startBtn = $("#import-start");
        if (startBtn) {
          startBtn.addEventListener("click", () => {
            HD.closeModal();
            onStart(res.deck && res.deck.id);
          });
        }
        const doneBtn = $("#import-done");
        if (doneBtn) {
          doneBtn.addEventListener("click", () => {
            HD.closeModal();
            if (typeof opts.onDone === "function") opts.onDone(res);
          });
        }
      } catch (err) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Импортировать";
        showImportError((err && err.message) || "Не удалось импортировать колоду.");
      }
    });
  }

  /* ---------------------------------------------------------- deck page */

  function deckStatsRowsHtml(deck) {
    const modes = deck.modes || {};
    const row = (label, stats) => {
      const s = stats || {};
      return (
        '<span class="deck-mode-stat"><span class="deck-mode-name">' + label + ":</span> " +
          "новых <b>" + (s.new_count || 0) + "</b> · изучается <b>" + (s.learning_count || 0) + "</b> · повторение <b>" +
          (s.review_count || 0) + "</b> · к повторению <b>" + (s.due_count || 0) + "</b>" +
          (s.suspended_count ? " · отложено <b>" + s.suspended_count + "</b>" : "") + "</span>"
      );
    };
    return (
      '<span class="deck-mode-stats">' +
        row("Writing", modes.writing || deck) +
        row("Anki/Quizlet", modes.anki || deck) +
      "</span>"
    );
  }

  function deckCardHtml(deck) {
    const stats =
      "<span><b>" + (deck.cards_count || 0) + "</b> " + HD.plural(deck.cards_count || 0, ["карточка", "карточки", "карточек"]) + "</span>" +
      deckStatsRowsHtml(deck);
    const source = [deck.source_format, deck.source_file].filter(Boolean).map(esc).join(" · ");
    return (
      '<section class="deck-card" data-deck-id="' + deck.id + '">' +
        '<div class="deck-card-main">' +
          '<div class="deck-card-title">' + esc(deck.title) + " " + deckTag(deck) + "</div>" +
          (deck.full_title && deck.full_title !== deck.title ? '<div class="deck-card-sub">' + esc(deck.full_title) + "</div>" : "") +
          '<div class="deck-card-stats">' + stats + "</div>" +
          (source ? '<div class="deck-card-source">' + source + "</div>" : "") +
        "</div>" +
        '<div class="deck-card-actions">' +
          '<button type="button" class="btn btn-primary btn-sm" data-deck-action="train" data-id="' + deck.id + '">Тренироваться</button>' +
          '<button type="button" class="btn btn-secondary btn-sm" data-deck-action="details" data-id="' + deck.id + '">Подробнее</button>' +
          (deck.builtin ? "" : '<button type="button" class="btn btn-ghost btn-sm deck-delete" data-deck-action="delete" data-id="' + deck.id + '">Удалить</button>') +
        "</div>" +
      "</section>"
    );
  }

  function renderDecks(ov) {
    const view = HD.els.view;
    const decks = ov.decks || [];
    const supported = (ov.deck && ov.deck.supported_chars) || 0;
    view.innerHTML =
      '<div class="page decks-page">' +
        '<div class="page-head"><h1>Колоды</h1><button type="button" class="btn btn-primary" id="import-deck">Импортировать колоду</button></div>' +
        (decks.length
          ? '<div class="deck-list" id="deck-list">' + decks.map(deckCardHtml).join("") + "</div>"
          : '<div class="panel deck-empty">Колод пока нет.</div>') +
        '<p class="decks-footnote">Встроенные колоды HSKStory (HSK 1 – HSK 7–9) содержат русские переводы слов и предложений, а также озвучку слов и примеров. Переведённые значения и примеры импортированных колод берутся из их полей и локального кэша переводов.</p>' +
      "</div>";

    const importBtn = $("#import-deck", view);
    if (importBtn) {
      importBtn.addEventListener("click", () => {
        openImportModal({
          mode: "srs",
          onImported() { reloadDecks(); },
          onStart(deckId) { HD.openTraining({ type: "anki", mode: "srs", deckId }); },
        });
      });
    }
    const list = $("#deck-list", view);
    if (list) {
      list.addEventListener("click", (event) => {
        const btn = event.target.closest("button[data-deck-action]");
        if (!btn) return;
        const id = Number(btn.dataset.id);
        const deck = decks.find((item) => item.id === id);
        if (!deck) return;
        const action = btn.dataset.deckAction;
        if (action === "train") HD.openTraining({ type: "anki", mode: "srs", deckId: deck.id });
        else if (action === "details") openDeckDetails(deck, { supported });
        else if (action === "delete") confirmDeleteDeck(deck);
      });
    }
  }

  async function reloadDecks() {
    const ov = await HD.api("/api/overview");
    HD.state.decks = ov.decks || [];
    if (HD.state.view === "decks") renderDecks(ov);
  }

  function confirmDeleteDeck(deck, opts) {
    const options = opts || {};
    HD.stopAudio();
    const html =
      '<div class="modal-backdrop">' +
        '<div class="modal is-small" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">' +
          '<div class="modal-head"><h2 id="modal-title">Удалить колоду?</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body">' +
            '<p class="modal-text">Колода «' + esc(deck.title) + '» и все её карточки (' + cardsWord(deck.cards_count || 0) + '), прогресс и записи будут удалены с диска. Это действие нельзя отменить.</p>' +
            '<div class="modal-actions">' +
              '<button type="button" class="btn btn-ghost" data-close-modal data-autofocus>Отмена</button>' +
              '<button type="button" class="btn btn-danger" id="confirm-deck-delete">Удалить</button>' +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>";
    HD.mountModal(html);
    const btn = $("#confirm-deck-delete");
    if (!btn) return;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Удаляем…";
      try {
        await HD.api("/api/decks/" + deck.id, { method: "DELETE" });
        HD.closeModal();
        if (HD.state.cardsDeckId === deck.id) HD.state.cardsDeckId = null;
        if (HD.lastTrain && HD.lastTrain.deckId === deck.id) HD.lastTrain.deckId = null;
        if (HD.state.session && HD.state.session.deckId === deck.id) HD.state.session = null;
        if (typeof options.onDeleted === "function") await options.onDeleted(deck);
        else await reloadDecks();
        HD.showToast("Колода удалена.", "ok");
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Удалить";
        HD.showToast((err && err.message) || "Не удалось удалить колоду.", "error");
      }
    });
  }

  HD.pages.decks = {
    async enter(seq) {
      HD.els.view.innerHTML = loadingHtml("Загружаем колоды…");
      const ov = await HD.api("/api/overview");
      if (seq !== HD.routeSeq) return;
      HD.state.decks = ov.decks || [];
      renderDecks(ov);
    },
  };

  Object.assign(HD, { openImportModal, openDeckDetails, confirmDeleteDeck });
})();
