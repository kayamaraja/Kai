/* Home: training type (Anki/Quizlet or Writing) → deck. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, $$ } = HD;

  const TYPE_LABELS = { anki: "Anki/Quizlet", writing: "Writing" };

  const flow = { type: null, syncedMode: null };
  let decks = [];

  function currentStage() {
    return flow.type ? "deck" : "type";
  }

  function cardsWord(n) {
    return n + " " + HD.plural(n, ["карточка", "карточки", "карточек"]);
  }

  function deckStats(deck, type) {
    const stats = (deck.modes && deck.modes[type || "writing"]) || deck;
    const parts = [cardsWord(deck.cards_count || 0)];
    parts.push("новых " + (stats.new_count || 0));
    if (stats.due_count > 0) parts.push("к повторению " + stats.due_count);
    if (stats.suspended_count > 0) parts.push("отложено " + stats.suspended_count);
    const started = (stats.learning_count || 0) + (stats.review_count || 0);
    if (started > 0) parts.push("в процессе " + started);
    return parts.join(" · ");
  }

  function optionButton(opts) {
    const showKey = !!opts.hotkey && !HD.isAndroid;
    const keyHtml = showKey
      ? '<span class="home-option-key" title="Горячая клавиша ' + opts.hotkey + '">' + opts.hotkey + "</span>"
      : '<span class="home-option-key is-empty" aria-hidden="true"></span>';
    const hotkeyAttr = showKey ? ' data-home-hotkey="' + opts.hotkey + '"' : "";
    return (
      '<button type="button" class="' + esc(opts.cls || "home-option") + '" id="' + esc(opts.id) + '"' + hotkeyAttr +
        (opts.deckId ? ' data-deck-id="' + opts.deckId + '"' : "") + ">" +
        keyHtml +
        '<span class="home-option-body">' +
          '<span class="home-option-title">' + opts.title + "</span>" +
          (opts.desc ? '<span class="home-option-desc">' + esc(opts.desc) + "</span>" : "") +
          (opts.sub ? '<span class="home-option-sub">' + esc(opts.sub) + "</span>" : "") +
        "</span>" +
        '<span class="home-option-arrow" aria-hidden="true">→</span>' +
      "</button>"
    );
  }

  function stepsHead(stage, question) {
    const back = stage === "type"
      ? ""
      : '<div class="home-head-row"><button type="button" class="link-btn home-back" id="home-back">← Назад</button></div>';
    const crumbs = stage === "deck" && flow.type
      ? '<div class="home-crumbs"><span>' + esc(TYPE_LABELS[flow.type]) + "</span></div>"
      : "";
    return (
      '<div class="home-head">' +
        back +
        crumbs +
        '<h2 class="home-question" id="home-question">' + esc(question) + "</h2>" +
      "</div>"
    );
  }

  function typeStageHtml() {
    return (
      stepsHead("type", "Выберите вариант тренировки") +
      '<div class="home-options home-options-type">' +
        optionButton({ id: "home-type-anki", hotkey: 1, title: "Anki/Quizlet" }) +
        optionButton({ id: "home-type-writing", hotkey: 2, title: "Writing" }) +
      "</div>"
    );
  }

  function deckStageHtml() {
    const isAnki = flow.type === "anki";
    let hotkey = 1;
    const deckButtons = decks.map((deck) => {
      const number = hotkey <= 9 ? hotkey : null;
      if (number) hotkey += 1;
      const title = esc(deck.title) +
        (deck.builtin ? ' <span class="deck-tag">встроенная</span>' : ' <span class="deck-tag deck-tag-imported">импортированная</span>');
      const option = optionButton({
        id: "home-deck-" + deck.id, hotkey: number, cls: "home-option home-deck-option",
        deckId: deck.id, title, desc: deckStats(deck, flow.type),
        sub: deck.full_title && deck.full_title !== deck.title ? deck.full_title : "",
      });
      if (deck.builtin) return option;
      // Imported decks can be removed right from the home deck step.
      return (
        '<div class="home-deck-row" data-deck-id="' + deck.id + '">' + option +
          '<button type="button" class="btn btn-ghost btn-sm home-deck-delete" data-home-delete="' + deck.id + '"' +
            ' aria-label="Удалить колоду ' + esc(deck.title) + '" title="Удалить импортированную колоду">Удалить</button>' +
        "</div>"
      );
    });
    let importHtml = "";
    if (isAnki) {
      const number = hotkey <= 9 ? hotkey : null;
      importHtml = optionButton({
        id: "home-import", hotkey: number, cls: "home-option home-import-option",
        title: "Импортировать колоду",
        desc: "Файл Anki .apkg — колода появится в списке и станет доступна для тренировки",
      });
    }
    const listHtml = decks.length
      ? '<div class="home-options home-deck-list">' + deckButtons.join("") + "</div>"
      : '<p class="home-empty">Колод пока нет.</p>';
    return (
      stepsHead("deck", "Выберите колоду") +
      listHtml +
      (importHtml ? '<div class="home-import-block">' + importHtml + "</div>" : "")
    );
  }

  function renderHome() {
    const view = HD.els.view;
    const stage = currentStage();
    const stageHtml = stage === "type" ? typeStageHtml() : deckStageHtml();
    view.innerHTML =
      '<div class="home">' +
        '<div class="home-mark" lang="zh" aria-hidden="true">开</div>' +
        '<h1 class="home-title">Kai</h1>' +
        '<div class="home-flow" id="home-flow">' + stageHtml + "</div>" +
      "</div>";

    const on = (selector, handler) => {
      const el = $(selector, view);
      if (el) el.addEventListener("click", handler);
    };
    on("#home-type-anki", () => {
      flow.type = "anki";
      flow.syncedMode = "anki";
      HD.lastMode = "anki";
      renderHome();
    });
    on("#home-type-writing", () => {
      flow.type = "writing";
      flow.syncedMode = "writing";
      HD.lastMode = "writing";
      renderHome();
    });
    on("#home-back", goBack);
    $$(".home-deck-option", view).forEach((btn) => {
      btn.addEventListener("click", () => startTraining(Number(btn.dataset.deckId)));
    });
    $$(".home-deck-delete", view).forEach((btn) => {
      btn.addEventListener("click", () => {
        const deck = decks.find((item) => item.id === Number(btn.dataset.homeDelete));
        if (deck && HD.confirmDeleteDeck) {
          HD.confirmDeleteDeck(deck, { onDeleted: () => refreshDecks() });
        }
      });
    });
    on("#home-import", openImport);
  }

  function goBack() {
    if (currentStage() === "deck") flow.type = null;
    renderHome();
  }

  function startTraining(deckId) {
    if (!deckId) return;
    HD.openTraining({ type: flow.type || "writing", mode: "srs", deckId });
  }

  function openImport() {
    if (!HD.openImportModal) return;
    HD.openImportModal({
      mode: "srs",
      onImported() {
        refreshDecks();
      },
      onStart(deckId) {
        startTraining(deckId);
      },
    });
  }

  async function refreshDecks() {
    try {
      const data = await HD.api("/api/overview");
      decks = data.decks || [];
      HD.state.decks = decks;
      if (HD.state.view === "home") renderHome();
    } catch (_err) {
      /* keep the list we already have */
    }
  }

  function handleKeydown(event) {
    if (HD.isAndroid) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    const editable = !!target && (
      target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable
    );
    if (editable) return;
    if (event.key === "Escape") {
      if (currentStage() !== "type") {
        event.preventDefault();
        goBack();
      }
      return;
    }
    const key = HD.eventKeyChar(event);
    if (!key || !/^[1-9]$/.test(key)) return;
    const btn = HD.els.view.querySelector('[data-home-hotkey="' + key + '"]');
    if (!btn) return;
    event.preventDefault();
    btn.click();
  }

  HD.pages.home = {
    async enter(seq) {
      // Keep the home step and last selected mode across tab switches; sync it
      // only when training was explicitly opened in another mode from elsewhere.
      if (HD.lastMode && HD.lastMode !== flow.syncedMode) {
        flow.type = HD.lastMode;
      }
      if (HD.lastMode) flow.syncedMode = HD.lastMode;
      HD.els.view.innerHTML = HD.loadingHtml("Загружаем колоды…");
      const data = await HD.api("/api/overview");
      if (seq !== HD.routeSeq) return;
      decks = data.decks || [];
      HD.state.decks = decks;
      if (data.settings) HD.state.settings = data.settings;
      renderHome();
    },
    handleKeydown,
  };
})();
