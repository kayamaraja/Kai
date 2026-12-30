/* Training: Writing (drawing cells) and Anki/Quizlet (flashcards) sessions. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc, $, $$, loadingHtml } = HD;
  const hintDataCache = new Map();
  const FULLSCREEN_EXPAND_ICON =
    '<svg class="tool-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/>' +
    "</svg>";
  const FULLSCREEN_COLLAPSE_ICON =
    '<svg class="tool-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M4 14h6v6"/><path d="M20 10h-6V4"/><path d="M14 10l7-7"/><path d="M3 21l7-7"/>' +
    "</svg>";

  function writeZoom() {
    return HD.writeZoomValue();
  }

  function makeCurrent(card, type) {
    return {
      card,
      cells: Array.from({ length: Math.max(1, card.char_count || 1) }, () => []),
      strokeOrder: [],
      painters: [],
      phase: type === "anki" ? "question" : "answer",
      startedAt: performance.now(),
      pinyin: "",
      candidates: null,
      evaluation: null,
      answer: null,
      ratingPreviews: null,
      revealOnly: false,
      ratingBusy: false,
      lastElapsed: 0,
      writers: [],
      hint: null,
      hintCells: null,
      hintSteps: null,
      hintShown: 0,
      hintRun: 0,
      hintLoading: false,
      hzUnlocked: false,
    };
  }

  function resetSession(data) {
    const queue = (data.queue || []).slice();
    const first = queue.shift() || null;
    const type = data.type === "anki" ? "anki" : "writing";
    return {
      type,
      mode: data.mode || "srs",
      deckId: data.deck ? data.deck.id : null,
      deckTitle: data.deck ? data.deck.title : "",
      planned: (data.queue || []).length,
      queue,
      // Cards on Anki learning/relearning steps, sorted by due time.  They
      // stay in the session and come back automatically when due instead of
      // waiting for the whole regular queue to finish.
      learning: [],
      current: first ? makeCurrent(first, type) : null,
      emptyAtStart: !first,
      goodCount: 0,
      againCount: 0,
      undoStack: [],
      undoBusy: false,
      limits: data.limits || null,
      error: null,
      waiting: false,
      waitTimer: null,
    };
  }

  // How often the waiting screen checks the clock and refreshes the countdown.
  const WAIT_TICK_MS = 250;

  function stopWaitTimer(s) {
    if (s && s.waitTimer) {
      clearInterval(s.waitTimer);
      s.waitTimer = null;
    }
  }

  function scheduleLearning(s, card, dueAt) {
    s.learning = s.learning || [];
    s.learning.push({ card, dueAt });
    s.learning.sort((a, b) => a.dueAt - b.dueAt);
  }

  function remainingCount(s) {
    return (s.current ? 1 : 0) + s.queue.length + (s.learning ? s.learning.length : 0);
  }

  function advanceSession(s) {
    const now = Date.now();
    const learning = s.learning || (s.learning = []);
    // A learning/relearning card that reached its step is shown before any
    // review or new card from the regular queue (Anki learning priority).
    if (learning.length && learning[0].dueAt <= now) {
      return learning.shift().card;
    }
    if (s.queue.length) return s.queue.shift();
    return null;
  }

  function sessionUrl(params) {
    const query = [];
    if (params.mode === "free") query.push("mode=free");
    if (params.type === "anki") query.push("type=anki");
    if (params.deckId) query.push("deck_id=" + encodeURIComponent(params.deckId));
    if (params.ignoreLimits) query.push("ignore_limits=1");
    return "/api/session" + (query.length ? "?" + query.join("&") : "");
  }

  async function loadSession(params, seq) {
    stopWaitTimer(HD.state.session);
    HD.stopAudio();
    const view = HD.els.view;
    view.classList.remove("is-home");
    view.innerHTML = loadingHtml("Загружаем тренировку…");
    let data;
    try {
      data = await HD.api(sessionUrl(params));
    } catch (err) {
      if (seq !== HD.routeSeq) return;
      view.innerHTML =
        '<section class="summary error-state"><div class="error-mark" aria-hidden="true">!</div>' +
        "<h1>Не удалось начать тренировку</h1><p>" + esc(err.message || "Ошибка сети") + "</p>" +
        '<div class="summary-actions"><button type="button" class="btn btn-primary" id="retry-session">Повторить</button>' +
        '<button type="button" class="btn btn-ghost" id="session-home">На главную</button></div></section>';
      const retry = $("#retry-session", view);
      if (retry) retry.addEventListener("click", () => restartTraining(params));
      const home = $("#session-home", view);
      if (home) home.addEventListener("click", () => HD.navigate("home"));
      return;
    }
    if (seq !== HD.routeSeq) return;
    if (data.settings) HD.state.settings = data.settings;
    HD.state.session = resetSession(data);
    renderTrain();
  }

  function restartTraining(params) {
    const normalized = HD.normalizeTrainParams(params);
    if (HD.state.view !== "train") {
      HD.openTraining(normalized);
      return;
    }
    stopWaitTimer(HD.state.session);
    HD.state.session = null;
    HD.pendingTrain = normalized;
    HD.lastTrain = normalized;
    const seq = ++HD.routeSeq;
    loadSession(normalized, seq);
  }

  /* -------------------------------------------------------------- shared */

  function playAudioUrl(cur, url, btn, kind) {
    if (!url) return;
    const options = kind === "example" ? { rate: HD.exampleRate() } : null;
    HD.playAudio(url, btn, kind + ":" + cur.card.id, options);
  }

  function maybeAutoPronounce(cur) {
    if (!cur || !cur.answer || !cur.answer.audio) return;
    if (!(HD.state.settings && HD.state.settings.auto_pronounce)) return;
    const btn = $("#say-btn", HD.els.view);
    playAudioUrl(cur, cur.answer.audio, btn, "word");
  }

  function hotkeyOf(name, fallback) {
    return HD.hotkeyFor(name, fallback);
  }

  function hotkeyLabel(name, fallback) {
    return HD.formatHotkey(hotkeyOf(name, fallback));
  }

  function keycapHtml(className, name, fallback) {
    if (HD.isAndroid) return "";
    return '<kbd class="' + className + '">' + esc(hotkeyLabel(name, fallback)) + "</kbd>";
  }

  function toolKeyHtml(name, fallback) {
    return keycapHtml("tool-key", name, fallback);
  }

  function hotkeyTitle(base, name, fallback) {
    return HD.isAndroid ? base : base + " (" + hotkeyLabel(name, fallback) + ")";
  }

  function sayKeyHtml(name, fallback) {
    return keycapHtml("say-key", name, fallback);
  }

  const ZHONGA_SEARCH = "https://zhonga.ru/search?q=";
  // Small zhonga.ru site icon (the same white 中-like mark on red as favicon.svg).
  const ZHONGA_ICON =
    '<svg class="zhonga-icon" viewBox="0 0 32 32" aria-hidden="true" focusable="false">' +
      '<rect width="32" height="32" rx="6.5" fill="#B3261E" stroke="none"/>' +
      '<path d="M8.3 11.3h15.4v9.4H8.3zM16 4.5v23" fill="none" stroke="#fff" stroke-width="2.6"/>' +
    "</svg>";

  function contextSpoilerEnabled() {
    return !!(HD.state.settings && HD.state.settings.context_spoiler);
  }

  function contextPinyinSpoilerEnabled() {
    return !!(HD.state.settings && HD.state.settings.context_spoiler_pinyin);
  }

  const SPOILER_KINDS = {
    translation: {
      hint: "Перевод скрыт · нажмите, чтобы показать",
      showTitle: "Нажмите, чтобы показать перевод",
      hideTitle: "Нажмите, чтобы скрыть перевод",
      className: "context-ru",
    },
    pinyin: {
      hint: "Пиньинь скрыт · нажмите, чтобы показать",
      showTitle: "Нажмите, чтобы показать пиньинь",
      hideTitle: "Нажмите, чтобы скрыть пиньинь",
      className: "context-pinyin",
    },
  };

  function contextSpoilerButtonHtml(kind, text, id) {
    const spec = SPOILER_KINDS[kind];
    return (
      '<button type="button" class="context-spoiler context-spoiler-' + kind + '" id="' + id + '" aria-expanded="false" data-kind="' + kind + '" data-text="' +
        esc(text) +
        '" title="' + esc(spec.showTitle) + '">' +
        '<span class="context-spoiler-hint">' + esc(spec.hint) + "</span>" +
      "</button>"
    );
  }

  function contextRuHtml(meaning) {
    if (!meaning) return "";
    if (!contextSpoilerEnabled()) {
      return '<div class="context-ru">' + esc(meaning) + "</div>";
    }
    return contextSpoilerButtonHtml("translation", meaning, "context-spoiler");
  }

  function contextPinyinHtml(pinyin) {
    if (!pinyin) return "";
    if (!contextPinyinSpoilerEnabled()) {
      return '<div class="context-pinyin">' + esc(pinyin) + "</div>";
    }
    return contextSpoilerButtonHtml("pinyin", pinyin, "context-pinyin-spoiler");
  }

  function bindContextSpoiler(root) {
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll(".context-spoiler").forEach((btn) => {
      const spec = SPOILER_KINDS[btn.dataset.kind] || SPOILER_KINDS.translation;
      const render = (open) => {
        btn.classList.toggle("is-open", open);
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        btn.title = open ? spec.hideTitle : spec.showTitle;
        btn.innerHTML = "";
        if (open) {
          const span = document.createElement("span");
          span.className = spec.className;
          span.textContent = btn.dataset.text || "";
          btn.appendChild(span);
        } else {
          const hint = document.createElement("span");
          hint.className = "context-spoiler-hint";
          hint.textContent = spec.hint;
          btn.appendChild(hint);
        }
      };
      btn.addEventListener("click", () => {
        render(btn.getAttribute("aria-expanded") !== "true");
      });
    });
  }

  function exampleBlockHtml(answer) {
    const ex = answer && answer.example;
    if (!ex || !ex.hanzi) return "";
    const meaning = ex.ru || ex.en || "";
    const zhongaUrl = ZHONGA_SEARCH + encodeURIComponent(ex.hanzi);
    return (
      '<div class="context-block" id="context-block">' +
        '<div class="context-head">' +
          '<span class="context-label">Контекст</span>' +
          '<div class="context-actions">' +
            (ex.audio
              ? '<button type="button" class="say-btn say-btn-sm" id="example-say-btn" title="Прослушать предложение" aria-label="Прослушать предложение">' + HD.SAY_ICON + sayKeyHtml("hotkey_sentence", "t") + "</button>"
              : "") +
            '<a class="say-btn say-btn-sm context-zhonga" id="example-zhonga-link" href="' + esc(zhongaUrl) + '" target="_blank" rel="noopener noreferrer" title="Найти это предложение на zhonga.ru" aria-label="Найти это предложение на zhonga.ru">' + ZHONGA_ICON + "</a>" +
          "</div>" +
        "</div>" +
        '<div class="context-hanzi" lang="zh">' + HD.hanziHtml(ex.hanzi, { target: answer.hanzi, words: answer.context_words || null }) + "</div>" +
        contextPinyinHtml(ex.pinyin) +
        contextRuHtml(meaning) +
      "</div>"
    );
  }

  function sayButtonHtml(audio) {
    return audio
      ? '<button type="button" class="say-btn" id="say-btn" title="Прослушать произношение" aria-label="Прослушать произношение">' + HD.SAY_ICON + sayKeyHtml("hotkey_word", "r") + "</button>"
      : "";
  }

  function ratingRowHtml() {
    return (
      '<div class="rating-row">' +
        '<button type="button" class="rate-btn again" data-rating="again">' +
          '<span class="rate-title">Снова</span>' + keycapHtml("rate-key", "hotkey_again", "q") +
        "</button>" +
        '<button type="button" class="rate-btn good" data-rating="good">' +
          '<span class="rate-title">Хорошо</span>' + keycapHtml("rate-key", "hotkey_good", "e") +
        "</button>" +
      "</div>"
    );
  }

  function trainBarHtml(s) {
    const typeLabel = s.type === "anki" ? "Anki/Quizlet" : "Writing";
    const typeClass = s.type === "anki" ? "is-anki" : "is-writing";
    const canUndo = !!(s.undoStack && s.undoStack.length) && !s.undoBusy;
    const undoTitle = canUndo
      ? hotkeyTitle("Вернуть предыдущую карточку с показанным ответом", "hotkey_undo_rating", "ctrl+z")
      : "Пока нечего отменять";
    return (
      '<div class="train-bar">' +
        '<div class="train-meta">' +
          '<span class="type-badge ' + typeClass + '">' + typeLabel + "</span>" +
          '<span class="train-count">Осталось: <b>' + remainingCount(s) + "</b></span>" +
          (s.deckTitle
            ? '<span class="train-deck" title="Колода: ' + esc(s.deckTitle) + '">' + esc(s.deckTitle) + "</span>"
            : "") +
        "</div>" +
        '<div class="train-bar-actions">' +
          '<button type="button" class="link-btn undo-btn" id="undo-rating"' + (canUndo ? "" : " disabled") +
            ' title="' + esc(undoTitle) + '">' +
            '<span class="undo-icon" aria-hidden="true">↶</span><span>Отменить оценку</span>' + keycapHtml("undo-key", "hotkey_undo_rating", "ctrl+z") +
          "</button>" +
          '<button type="button" class="link-btn" id="exit-session">Завершить</button>' +
        "</div>" +
      "</div>"
    );
  }

  function renderTrain() {
    HD.stopAudio();
    closeWriteFullscreen();
    const s = HD.state.session;
    if (!s) return;
    stopWaitTimer(s);
    s.waiting = false;
    if (!s.current) {
      const next = advanceSession(s);
      if (next) s.current = makeCurrent(next, s.type);
    }
    if (!s.current) {
      // Daily limits end the session right away; cards that are still on a
      // learning step are left for the next session instead of keeping the
      // user waiting past the limit.
      if (!limitsReached(s) && s.learning && s.learning.length) {
        renderWaiting(s);
        return;
      }
      renderSummary();
      return;
    }
    if (s.type === "anki") {
      renderAnki(s);
      return;
    }
    const view = HD.els.view;
    const cur = s.current;
    view.innerHTML = trainHtml(s, cur);
    bindTrainEvents(s, cur);
    if (cur.phase === "revealed") revealCard(cur);
    else if (cur.phase === "answer" && cur.hintShown > 0) restoreHint(cur);
  }

  /* ------------------------------------------------------- Anki/Quizlet */

  function ankiPinyinVerdictHtml(cur) {
    const p = cur.evaluation && cur.evaluation.pinyin;
    const status = p ? p.status : "empty";
    if (status === "correct") return '<span class="verdict ok">Пиньинь: верно ✓</span>';
    if (status === "tone_error") {
      const text = p.detail === "missing_tones" ? "Пиньинь: нет тонов" : "Пиньинь: неверный тон";
      return '<span class="verdict warn">' + text + "</span>";
    }
    if (status === "empty") return "";
    return '<span class="verdict bad">Пиньинь: неверно</span>';
  }

  function ankiCompareStatus(cur) {
    const p = cur.evaluation && cur.evaluation.pinyin;
    const status = p ? p.status : "empty";
    if (status === "correct") return "ok";
    if (status === "tone_error") return "warn";
    return "bad";
  }

  // The typed Anki answer is kept on the revealed side so it can be compared
  // with the correct reading at a glance instead of disappearing with the form.
  function ankiCompareHtml(cur, answer) {
    const typed = String(cur.pinyin || "").trim();
    const status = ankiCompareStatus(cur);
    const userValue = typed
      ? '<div class="compare-value answer-mine">' + esc(typed) + "</div>"
      : '<div class="compare-value answer-mine is-empty">не введён</div>';
    return (
      '<div class="answer-compare" aria-label="Сравнение вашего ответа с правильным">' +
        '<div class="compare-item is-user" data-status="' + status + '">' +
          '<div class="compare-label">Ваш ответ</div>' +
          userValue +
        "</div>" +
        '<div class="compare-item is-correct">' +
          '<div class="compare-label">Правильный ответ</div>' +
          '<div class="compare-value answer-pinyin">' + esc(answer.pinyin) + "</div>" +
        "</div>" +
      "</div>"
    );
  }

  function lockIconSvg(unlocked) {
    if (unlocked) {
      return (
        '<svg viewBox="0 0 24 24" aria-hidden="true">' +
          '<rect x="5" y="11" width="14" height="9" rx="2"/>' +
          '<path d="M8 11V8a4 4 0 0 1 7.5-2"/>' +
        "</svg>"
      );
    }
    return (
      '<svg viewBox="0 0 24 24" aria-hidden="true">' +
        '<rect x="5" y="11" width="14" height="9" rx="2"/>' +
        '<path d="M8 11V8a4 4 0 0 1 8 0v3"/>' +
      "</svg>"
    );
  }

  function syncLockButton(cur, lockBtn, front) {
    if (!lockBtn) return;
    const unlocked = !!cur.hzUnlocked;
    if (front) {
      if (unlocked) front.removeAttribute("data-hz-locked");
      else front.setAttribute("data-hz-locked", "");
    }
    lockBtn.classList.toggle("is-unlocked", unlocked);
    lockBtn.setAttribute("aria-pressed", unlocked ? "true" : "false");
    const label = unlocked ? "Заблокировать состав иероглифов" : "Разблокировать состав иероглифов";
    lockBtn.setAttribute("aria-label", label);
    lockBtn.title = unlocked
      ? "Состав иероглифов открыт. Нажмите, чтобы заблокировать."
      : "Состав иероглифов заблокирован. Нажмите, чтобы открыть.";
    lockBtn.innerHTML = lockIconSvg(unlocked);
  }

  function ankiHtml(s, cur) {
    const revealed = cur.phase === "revealed";
    const busy = cur.phase === "busy";
    const answer = cur.answer || { ru: "", hanzi: "", pinyin: "", audio: null, example: null };
    const unlocked = !!cur.hzUnlocked;
    let backHtml = "";
    if (revealed) {
      const contextHtml = exampleBlockHtml(answer);
      const verdictHtml = ankiPinyinVerdictHtml(cur);
      backHtml =
        '<div class="flash-back" id="flash-back">' +
          '<div class="flash-back-grid' + (contextHtml ? " has-context" : "") + '">' +
            '<div class="flash-main">' +
              '<div class="flash-main-head">' +
                '<div class="answer-label">Перевод</div>' +
                sayButtonHtml(answer.audio) +
              "</div>" +
              '<div class="answer-ru flash-ru">' + esc(answer.ru) + "</div>" +
              '<div class="answer-say">' + ankiCompareHtml(cur, answer) + "</div>" +
              (verdictHtml ? '<div class="verdict-row">' + verdictHtml + "</div>" : "") +
            "</div>" +
            contextHtml +
          "</div>" +
          ratingRowHtml() +
        "</div>";
    }
    const formHtml = revealed
      ? ""
      : '<form class="anki-answer" id="anki-answer-form" autocomplete="off" novalidate>' +
          '<label class="sr-only" for="anki-pinyin">Пиньинь</label>' +
          '<input id="anki-pinyin" class="pinyin-input anki-pinyin-input" type="text" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="Пиньинь" aria-label="Пиньинь" value="' + esc(cur.pinyin || "") + '"' + (busy ? " disabled" : "") + ">" +
          '<button type="submit" class="btn btn-primary btn-lg anki-show-btn" id="show-answer"' + (busy ? " disabled" : "") + ">" +
            '<span class="btn-main">' + (busy ? "Показываем…" : "Показать ответ") + "</span>" +
            (HD.isAndroid ? "" : '<span class="btn-sub" aria-hidden="true">Space/Enter</span>') +
          "</button>" +
        "</form>";
    return (
      '<div class="train train-anki">' +
        trainBarHtml(s) +
        '<section class="flashcard' + (revealed ? " is-revealed" : "") + '" id="flashcard">' +
          '<div class="flash-front">' +
            '<div class="flash-hanzi-row">' +
              '<div class="flash-hanzi-front" id="flash-hanzi-front" lang="zh"' + (unlocked ? "" : " data-hz-locked") + ">" + HD.hanziHtml(cur.card.hanzi) + "</div>" +
              '<button type="button" class="hz-lock-btn' + (unlocked ? " is-unlocked" : "") + '" id="hz-lock-btn" aria-pressed="' + (unlocked ? "true" : "false") + '"' +
                ' aria-label="' + (unlocked ? "Заблокировать состав иероглифов" : "Разблокировать состав иероглифов") + '"' +
                ' title="' + (unlocked ? "Состав иероглифов открыт. Нажмите, чтобы заблокировать." : "Состав иероглифов заблокирован. Нажмите, чтобы открыть.") + '">' +
                lockIconSvg(unlocked) +
              "</button>" +
            "</div>" +
            formHtml +
          "</div>" +
          backHtml +
        "</section>" +
      "</div>"
    );
  }

  function renderAnki(s) {
    const view = HD.els.view;
    const cur = s.current;
    view.innerHTML = ankiHtml(s, cur);
    bindAnkiEvents(s, cur);
  }

  function exitSession() {
    const s = HD.state.session;
    stopWaitTimer(s);
    if (s && s.current) hideHint(s.current);
    HD.state.session = null;
    HD.navigate("home");
  }

  function bindAnkiEvents(s, cur) {
    const view = HD.els.view;
    const exit = $("#exit-session", view);
    if (exit) exit.addEventListener("click", exitSession);
    const undoRating = $("#undo-rating", view);
    if (undoRating) undoRating.addEventListener("click", () => undoLastRating());
    const form = $("#anki-answer-form", view);
    const input = $("#anki-pinyin", view);
    if (input) {
      window.Pinyin.attachToneInput(input, { blockSpaces: true });
      input.addEventListener("input", () => {
        cur.pinyin = input.value;
      });
    }
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (cur.phase === "question") revealAnki();
      });
    }
    const lockBtn = $("#hz-lock-btn", view);
    if (lockBtn) {
      lockBtn.addEventListener("click", () => {
        cur.hzUnlocked = !cur.hzUnlocked;
        syncLockButton(cur, lockBtn, $("#flash-hanzi-front", view));
      });
    }
    $$("[data-rating]", view).forEach((btn) => {
      btn.addEventListener("click", () => rateCard(btn.dataset.rating));
    });
    const say = $("#say-btn", view);
    if (say) say.addEventListener("click", () => playAudioUrl(cur, cur.answer && cur.answer.audio, say, "word"));
    const exSay = $("#example-say-btn", view);
    if (exSay) {
      exSay.addEventListener("click", () =>
        playAudioUrl(cur, cur.answer && cur.answer.example && cur.answer.example.audio, exSay, "example")
      );
    }
    bindContextSpoiler(view);
    if (cur.phase === "revealed") {
      if (document.activeElement && typeof document.activeElement.blur === "function") document.activeElement.blur();
      try { view.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
    } else if (cur.phase === "question" && input && window.matchMedia && window.matchMedia("(pointer: fine)").matches) {
      setTimeout(() => {
        if (HD.state.view === "train" && HD.state.session === s && s.current === cur && cur.phase === "question") {
          try { input.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
        }
      }, 30);
    }
  }

  async function revealAnki() {
    const s = HD.state.session;
    const cur = s && s.current;
    if (!s || !cur || cur.phase !== "question") return;
    const input = $("#anki-pinyin", HD.els.view);
    if (input) cur.pinyin = input.value;
    cur.phase = "busy";
    renderAnki(s);
    try {
      const res = await HD.api("/api/cards/" + cur.card.id + "/check", {
        method: "POST",
        body: { reveal: true, pinyin: cur.pinyin, mode: "anki" },
      });
      if (HD.state.session !== s || s.current !== cur) return;
      cur.answer = res.answer;
      cur.evaluation = res.evaluation;
      cur.ratingPreviews = res.rating_previews;
      cur.candidates = null;
      cur.revealOnly = true;
      cur.lastElapsed = Math.round(performance.now() - cur.startedAt);
      cur.phase = "revealed";
      // After the answer has been shown the front hanzi are unlocked
      // automatically; the next card starts locked again.
      cur.hzUnlocked = true;
      if (HD.state.view === "train") {
        renderTrain();
        maybeAutoPronounce(cur);
      }
    } catch (err) {
      if (HD.state.session !== s || s.current !== cur) return;
      cur.phase = "question";
      if (HD.state.view === "train") renderAnki(s);
      HD.showToast((err && err.message) || "Не удалось показать ответ", "error");
    }
  }

  /* ------------------------------------------------------- Writing view */

  function trainHtml(s, cur) {
    const cellsHtml = cur.cells.map((_, i) =>
      '<div class="cell-box" data-cell="' + i + '">' +
        '<div class="cell">' +
          '<div class="cell-hint" lang="zh" aria-hidden="true"></div>' +
          '<canvas class="cell-canvas" width="512" height="512" aria-label="Клетка ' + (i + 1) + '"></canvas>' +
          '<canvas class="cell-live" width="512" height="512" aria-hidden="true"></canvas>' +
          '<button type="button" class="cell-clear" data-clear-cell="' + i + '" title="Очистить клетку" aria-label="Очистить клетку ' + (i + 1) + '">×</button>' +
        "</div>" +
        '<div class="cell-badge" data-badge="' + i + '"></div>' +
      "</div>"
    ).join("");
    const zoom = writeZoom();
    const hintTitle = hotkeyTitle("Показать подсказку по штрихам", "hotkey_hint", "h");
    const undoTitle = hotkeyTitle("Отменить последний штрих", "hotkey_undo_stroke", "z");
    const clearTitle = hotkeyTitle("Очистить все клетки", "hotkey_clear_strokes", "delete");
    return (
      '<div class="train">' +
        trainBarHtml(s) +
        '<section class="prompt"><h1 class="prompt-text">' + esc(cur.card.ru) + "</h1></section>" +
        '<div class="draw-area" id="draw-area">' +
          '<div class="draw-fullscreen-word" aria-hidden="true">' + esc(cur.card.ru) + "</div>" +
          '<div class="cells" id="cells" style="--write-zoom:' + (zoom / 100) + '">' + cellsHtml + "</div>" +
          '<div class="draw-tools">' +
            '<button type="button" class="tool-btn" id="hint-btn" title="' + esc(hintTitle) + '">Подсказка' + toolKeyHtml("hotkey_hint", "h") + "</button>" +
            '<button type="button" class="tool-btn" id="undo-stroke" disabled title="' + esc(undoTitle) + '">↶ Отменить' + toolKeyHtml("hotkey_undo_stroke", "z") + "</button>" +
            '<button type="button" class="tool-btn" id="clear-all" disabled title="' + esc(clearTitle) + '">Очистить' + toolKeyHtml("hotkey_clear_strokes", "delete") + "</button>" +
            '<button type="button" class="tool-btn tool-icon-btn" id="write-fullscreen" title="Открыть на весь экран" aria-label="Открыть поле для письма на весь экран" aria-pressed="false">' + FULLSCREEN_EXPAND_ICON + "</button>" +
          "</div>" +
        "</div>" +
        '<form class="answer-form" id="answer-form" autocomplete="off" novalidate>' +
          '<label class="field-label" for="pinyin-input">Пиньинь</label>' +
          '<div class="pinyin-row">' +
            '<input id="pinyin-input" class="pinyin-input" type="text" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="nǐ hǎo" aria-label="Пиньинь" value="' + esc(cur.pinyin || "") + '">' +
            '<button type="submit" class="btn btn-primary" id="check-btn">Проверить</button>' +
          "</div>" +
        "</form>" +
        '<div class="answer-slot" id="answer-slot"></div>' +
      "</div>"
    );
  }

  function syncTrainControls(cur) {
    const view = HD.els.view;
    const input = $("#pinyin-input", view);
    const btn = $("#check-btn", view);
    const locked = cur.phase !== "answer";
    if (input) input.disabled = locked;
    if (btn) {
      btn.hidden = cur.phase === "revealed";
      btn.disabled = locked;
      btn.textContent = cur.phase === "busy" ? "Проверяем…" : "Проверить";
    }
    if (locked && (cur.hintLoading || cur.hintSteps || cur.hintShown > 0)) hideHint(cur);
    const hasStrokes = cur.strokeOrder.length > 0;
    const undo = $("#undo-stroke", view);
    const clear = $("#clear-all", view);
    if (undo) undo.disabled = locked || !hasStrokes;
    if (clear) clear.disabled = locked || !hasStrokes;
    const hintTotal = cur.hintSteps ? cur.hintSteps.length : 0;
    const hintShown = Math.min(cur.hintShown || 0, hintTotal);
    const hintVisible = hintShown > 0 && !locked;
    const hintDone = hintTotal > 0 && hintShown >= hintTotal;
    const hintBtn = $("#hint-btn", view);
    if (hintBtn) {
      const hintKey = hotkeyLabel("hotkey_hint", "h");
      const suffix = HD.isAndroid ? "" : " (" + hintKey + ")";
      hintBtn.disabled = locked || cur.hintLoading || hintDone;
      hintBtn.title = cur.hintLoading
        ? "Загружаем подсказку…"
        : hintDone
          ? "Все черты подсказки показаны"
          : hintShown > 0
            ? "Показать следующую черту" + suffix
            : "Показать подсказку по штрихам" + suffix;
    }
    const form = $("#answer-form", view);
    if (form) form.classList.toggle("is-locked", cur.phase === "revealed");
    const cells = $("#cells", view);
    if (cells) {
      cells.classList.toggle("is-locked", cur.phase !== "answer");
      cells.classList.toggle("has-hint", hintVisible);
    }
    $$(".cell-box", view).forEach((box, idx) => {
      box.classList.toggle("has-strokes", cur.cells[idx] && cur.cells[idx].length > 0);
      const clearBtn = box.querySelector(".cell-clear");
      if (clearBtn) clearBtn.disabled = cur.phase !== "answer";
    });
  }

  function setFullscreenButton(btn, active) {
    if (!btn) return;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
    btn.title = active ? "Выйти из полноэкранного режима" : "Открыть на весь экран";
    btn.setAttribute("aria-label", active ? "Выйти из полноэкранного режима" : "Открыть поле для письма на весь экран");
    btn.innerHTML = active ? FULLSCREEN_COLLAPSE_ICON : FULLSCREEN_EXPAND_ICON;
  }

  const BASE_CANVAS = 512;
  const FS_MIN_BACKING = 1024;
  const FS_MAX_BACKING = 2048;

  // Fullscreen cells use a crisp canvas: 1024x1024 as a baseline and up to
  // 2048x2048 for large exact sizes / high-DPI screens. Normal mode stays 512.
  function resizeCellCanvases(scope, cellSize) {
    const area = scope || HD.els.view;
    const session = HD.state.session;
    const cur = session && session.current;
    const inFullscreen = !!(area && area.classList && area.classList.contains("is-fullscreen"));
    const dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    let target = BASE_CANVAS;
    if (inFullscreen) {
      const px = Math.max(1, Number(cellSize) || 0) * dpr;
      target = Math.max(FS_MIN_BACKING, Math.min(FS_MAX_BACKING, Math.ceil(px / 1024) * 1024));
    }
    const styleIsPen = brushSettings().style === "pen";
    if (area && typeof area.querySelectorAll === "function") {
      $$(".cell-canvas", area).forEach((canvas, idx) => {
        if (canvas.width !== target || canvas.height !== target) {
          canvas.width = target;
          canvas.height = target;
        }
        // The live overlay is drawn by the dab engine directly into its
        // 512x512 reference buffer; the vector pen overlay follows the
        // committed backing so the ink does not change on pointerup.
        const live = canvas.parentElement ? canvas.parentElement.querySelector(".cell-live") : null;
        if (live) {
          const want = styleIsPen ? target : 512;
          if (live.width !== want || live.height !== want) {
            live.width = want;
            live.height = want;
          }
        }
        const painter = cur && cur.painters && cur.painters[idx];
        if (typeof painter === "function") painter();
      });
    }
  }

  // Pick the number of columns and the largest square cell size that fits the
  // fullscreen viewport. With an exact size from Settings the cell keeps that
  // size and the overlay scrolls when the grid is larger than the screen.
  function layoutWriteFullscreen() {
    const view = HD.els.view;
    const area = view ? $("#draw-area", view) : null;
    if (!area) return;
    if (!area.classList.contains("is-fullscreen")) {
      area.style.removeProperty("--fs-cell");
      area.style.removeProperty("--fs-cols");
      resizeCellCanvases(area, 0);
      return;
    }
    const cells = $("#cells", area);
    const boxes = $$(".cell-box", cells || area);
    const count = Math.max(1, boxes.length);
    const style = window.getComputedStyle(area);
    const padX = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
    const padY = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
    const gap = parseFloat(style.rowGap) || 10;
    const word = $(".draw-fullscreen-word", area);
    const tools = $(".draw-tools", area);
    const wordH = word ? word.offsetHeight : 0;
    const toolsH = tools ? tools.offsetHeight : 0;
    const availW = Math.max(160, area.clientWidth - padX);
    const availH = Math.max(160, area.clientHeight - padY - wordH - toolsH - gap * 2 - 2);
    const cellGap = cells ? parseFloat(window.getComputedStyle(cells).columnGap) || 12 : 12;
    const exact = HD.writeFullscreenSizeValue();
    let cols = 1;
    let size = 0;
    if (exact > 0) {
      size = exact;
      cols = Math.max(1, Math.min(count, Math.floor((availW + cellGap) / (size + cellGap))));
    } else {
      let best = -1;
      for (let c = 1; c <= count; c += 1) {
        const rows = Math.ceil(count / c);
        const byWidth = (availW - (c - 1) * cellGap) / c;
        const byHeight = (availH - (rows - 1) * cellGap) / rows;
        const candidate = Math.min(byWidth, byHeight);
        if (candidate > best) {
          best = candidate;
          cols = c;
        }
      }
      size = Math.max(96, Math.floor(best));
    }
    area.style.setProperty("--fs-cell", size + "px");
    area.style.setProperty("--fs-cols", String(cols));
    resizeCellCanvases(area, size);
  }

  function setWriteFullscreen(active) {
    const area = $("#draw-area", HD.els.view);
    const on = !!active && !!area;
    if (area) area.classList.toggle("is-fullscreen", on);
    document.body.classList.toggle("write-fullscreen-open", on);
    setFullscreenButton($("#write-fullscreen", HD.els.view), on);
    if (area) {
      if (on) {
        area.scrollTop = 0;
        area.scrollLeft = 0;
      }
      layoutWriteFullscreen();
    }
  }

  function closeWriteFullscreen() {
    document.body.classList.remove("write-fullscreen-open");
    const view = HD.els.view;
    const area = view ? $("#draw-area", view) : null;
    if (area) area.classList.remove("is-fullscreen");
    const btn = view ? $("#write-fullscreen", view) : null;
    if (btn) setFullscreenButton(btn, false);
    if (area) layoutWriteFullscreen();
  }

  window.addEventListener("resize", () => {
    if (document.body.classList.contains("write-fullscreen-open")) layoutWriteFullscreen();
  });

  function bindTrainEvents(s, cur) {
    const view = HD.els.view;
    cur.painters = [];
    $$(".cell-canvas", view).forEach((canvas, idx) => {
      const live = canvas.parentElement ? canvas.parentElement.querySelector(".cell-live") : null;
      bindCellCanvas(canvas, live, idx, cur);
    });

    const exit = $("#exit-session", view);
    if (exit) exit.addEventListener("click", exitSession);
    const undoRating = $("#undo-rating", view);
    if (undoRating) undoRating.addEventListener("click", () => undoLastRating());

    const input = $("#pinyin-input", view);
    if (input) {
      window.Pinyin.attachToneInput(input, { blockSpaces: true });
      input.addEventListener("input", () => {
        cur.pinyin = input.value;
        syncTrainControls(cur);
      });
    }
    const form = $("#answer-form", view);
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (cur.phase === "answer") submitCheck();
      });
    }
    const hintBtn = $("#hint-btn", view);
    if (hintBtn) hintBtn.addEventListener("click", () => showNextHint(cur));
    const undo = $("#undo-stroke", view);
    if (undo) undo.addEventListener("click", () => undoStroke(cur));
    const clear = $("#clear-all", view);
    if (clear) clear.addEventListener("click", () => clearAllStrokes(cur));
    const fullscreen = $("#write-fullscreen", view);
    if (fullscreen) {
      fullscreen.addEventListener("click", () => {
        const area = $("#draw-area", view);
        setWriteFullscreen(!(area && area.classList.contains("is-fullscreen")));
      });
    }
    $$(".cell-clear", view).forEach((btn) => {
      btn.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        clearCell(cur, Number(btn.dataset.clearCell));
      });
    });
    syncTrainControls(cur);
    if (window.matchMedia && window.matchMedia("(pointer: fine)").matches && input) {
      setTimeout(() => {
        if (HD.state.view === "train" && HD.state.session === s && s.current === cur && cur.phase === "answer") {
          try { input.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
        }
      }, 30);
    }
  }

  // Writing hint: fetched on demand with the hidden hanzi, then each click on
  // "Подсказка" reveals exactly one next stroke in a pale layer behind the ink
  // (first click — first stroke, second click — second stroke, ...). There is
  // no auto-play timer; when every stroke is shown the button becomes inactive,
  // and the layers clear when the answer is checked or revealed.
  function resetHintLayers(view) {
    if (!view) return;
    $$(".cell-hint", view).forEach((layer) => {
      layer.innerHTML = "";
    });
  }

  function hideHint(cur) {
    cur.hintRun += 1;
    cur.hintLoading = false;
    cur.hintShown = 0;
    cur.hintSteps = null;
    cur.hintCells = null;
    resetHintLayers(HD.els.view);
  }

  function loadHanziData(ch) {
    if (hintDataCache.has(ch)) return hintDataCache.get(ch);
    const request = HD.api("/api/hanzi-data/" + encodeURIComponent(ch))
      .then((data) => {
        if (data && Array.isArray(data.strokes) && data.strokes.length) return data;
        hintDataCache.delete(ch);
        return null;
      })
      .catch(() => {
        hintDataCache.delete(ch);
        return null;
      });
    hintDataCache.set(ch, request);
    return request;
  }

  function buildHintLayers(cur) {
    const view = HD.els.view;
    resetHintLayers(view);
    $$(".cell-box", view).forEach((box, idx) => {
      const layer = box.querySelector(".cell-hint");
      const cell = cur.hintCells && cur.hintCells[idx];
      if (!layer || !cell) return;
      const strokes = cell.data && Array.isArray(cell.data.strokes) ? cell.data.strokes : [];
      if (strokes.length) {
        layer.innerHTML =
          '<svg class="hint-svg" viewBox="0 0 1024 1024" aria-hidden="true" focusable="false">' +
            '<g transform="translate(0, 900) scale(1, -1)"></g>' +
          "</svg>";
      }
    });
  }

  function applyHintStep(view, step) {
    if (!step) return;
    const layer = view.querySelector('.cell-box[data-cell="' + step.cell + '"] .cell-hint');
    if (!layer) return;
    if (step.d) {
      const group = layer.querySelector("g");
      if (group) {
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", step.d);
        group.appendChild(path);
      }
    } else if (step.text) {
      layer.textContent = step.text;
    }
  }

  // Rebuild the pale hint layers with the already revealed strokes after the
  // Writing view was left and opened again.
  function restoreHint(cur) {
    if (cur.phase !== "answer" || !cur.hintCells || !cur.hintSteps || !cur.hintShown) return;
    buildHintLayers(cur);
    const steps = cur.hintSteps;
    const shown = Math.min(cur.hintShown, steps.length);
    for (let i = 0; i < shown; i += 1) applyHintStep(HD.els.view, steps[i]);
  }

  async function showNextHint(cur) {
    const s = HD.state.session;
    if (!s || s.current !== cur || cur.phase !== "answer") return;
    if (cur.hintLoading) return;
    const readySteps = cur.hintSteps;
    if (readySteps) {
      if (cur.hintShown >= readySteps.length) return;
      const step = readySteps[cur.hintShown];
      cur.hintShown += 1;
      applyHintStep(HD.els.view, step);
      syncTrainControls(cur);
      return;
    }
    cur.hintLoading = true;
    cur.hintRun += 1;
    const run = cur.hintRun;
    syncTrainControls(cur);
    let chars;
    let data;
    try {
      if (!cur.hint) {
        const res = await HD.api("/api/cards/" + cur.card.id + "/hint");
        if (HD.state.session !== s || s.current !== cur || run !== cur.hintRun) return;
        cur.hint = String((res && res.hanzi) || "");
      }
      chars = Array.from(cur.hint || "");
      data = await Promise.all(chars.map((ch) => loadHanziData(ch)));
      if (HD.state.session !== s || s.current !== cur || run !== cur.hintRun) return;
    } catch (err) {
      if (HD.state.session !== s || s.current !== cur || run !== cur.hintRun) return;
      cur.hintLoading = false;
      syncTrainControls(cur);
      HD.showToast((err && err.message) || "Не удалось загрузить подсказку", "error");
      return;
    }
    cur.hintLoading = false;
    if (cur.phase !== "answer") {
      syncTrainControls(cur);
      return;
    }
    const cells = chars.map((ch, idx) => ({ ch, data: data[idx] }));
    const steps = [];
    cells.forEach((cell, idx) => {
      const strokes = cell.data && Array.isArray(cell.data.strokes) ? cell.data.strokes : [];
      if (strokes.length) {
        strokes.forEach((d) => steps.push({ cell: idx, d: d }));
      } else if (cell.ch) {
        // No stroke data (e.g. an uncached rare character offline): the click
        // reveals the plain glyph in this cell.
        steps.push({ cell: idx, text: cell.ch });
      }
    });
    if (!steps.length) {
      syncTrainControls(cur);
      HD.showToast("Не удалось загрузить подсказку", "error");
      return;
    }
    cur.hintCells = cells;
    cur.hintSteps = steps;
    cur.hintShown = 0;
    buildHintLayers(cur);
    cur.hintShown = 1;
    applyHintStep(HD.els.view, steps[0]);
    syncTrainControls(cur);
  }

  /* --------------------------------------------------------------- drawing */

  function brushSettings() {
    const settings = HD.state.settings || {};
    return {
      style: HD.brushStyleByKey(settings.brush_style).key,
      color: HD.brushColorByKey(settings.brush_color).hex,
      size: HD.normalizeBrushSize(settings.brush_size),
      opacity: HD.normalizeBrushOpacity(settings.brush_opacity),
      sound: HD.normalizeDrawSound(settings.draw_sound),
      soundStyle: HD.normalizeDrawSoundStyle(settings.draw_sound_style),
      soundVolume: HD.normalizeDrawSoundVolume(settings.draw_sound_volume),
    };
  }

  function bindCellCanvas(canvas, liveCanvas, idx, cur) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const liveCtx = liveCanvas ? liveCanvas.getContext("2d") : null;
    let active = null;
    let dabRenderer = null;
    let dabLayer = null;
    let dabLayerCtx = null;

    function dabLayerContext() {
      if (!dabLayer) {
        dabLayer = document.createElement("canvas");
        dabLayer.width = 512;
        dabLayer.height = 512;
        dabLayerCtx = dabLayer.getContext("2d");
      }
      return dabLayerCtx;
    }

    function syncLiveSize(brush) {
      if (!liveCanvas) return;
      const want = brush.style === "pen" ? canvas.width : 512;
      if (liveCanvas.width !== want || liveCanvas.height !== want) {
        liveCanvas.width = want;
        liveCanvas.height = want;
      }
    }

    function clearLive() {
      if (!liveCanvas || !liveCtx) return;
      liveCtx.setTransform(1, 0, 0, 1, 0, 0);
      liveCtx.clearRect(0, 0, liveCanvas.width, liveCanvas.height);
      liveCanvas.style.opacity = "1";
    }

    // Replays every committed stroke of the cell from cur.cells[idx].
    // Pen strokes go straight to the backing-resolution canvas (crisp at
    // 2048).  Dab brushes are rendered in their native 512x512 reference
    // buffer through a 512x512 layer (the same resolution as the live
    // overlay), so the stroke does not get blurrier when the pointer is
    // released; only the final layer is scaled to the backing canvas.
    function paintCommitted() {
      const brush = brushSettings();
      const strokes = cur.cells[idx] || [];
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (brush.style === "pen") {
        const scale = canvas.width / 256;
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        for (let si = 0; si < strokes.length; si += 1) {
          HD.drawBrushStroke(ctx, strokes[si], "pen", brush.color, {
            size: brush.size,
            opacity: brush.opacity,
          });
        }
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        return;
      }
      const layerCtx = dabLayerContext();
      for (let si = 0; si < strokes.length; si += 1) {
        const stroke = strokes[si];
        layerCtx.setTransform(1, 0, 0, 1, 0, 0);
        layerCtx.clearRect(0, 0, 512, 512);
        // The logical cell is 256x256 while the reference buffer is 512,
        // so paint the stroke at 1:1 reference pixels into the layer.
        layerCtx.setTransform(2, 0, 0, 2, 0, 0);
        HD.drawBrushStroke(layerCtx, stroke, brush.style, brush.color, {
          size: brush.size,
          opacity: brush.opacity,
          seed: HD.seedForStroke(idx, si, stroke),
          cellIndex: idx,
          strokeIndex: si,
        });
        layerCtx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.drawImage(dabLayer, 0, 0, 512, 512, 0, 0, canvas.width, canvas.height);
      }
    }

    function paintPenLive(points, brush) {
      if (!liveCanvas || !liveCtx) return;
      syncLiveSize(brush);
      const scale = liveCanvas.width / 256;
      liveCtx.setTransform(1, 0, 0, 1, 0, 0);
      liveCtx.clearRect(0, 0, liveCanvas.width, liveCanvas.height);
      liveCtx.setTransform(scale, 0, 0, scale, 0, 0);
      liveCanvas.style.opacity = "1";
      HD.drawBrushStroke(liveCtx, points, "pen", brush.color, {
        size: brush.size,
        opacity: brush.opacity,
      });
      liveCtx.setTransform(1, 0, 0, 1, 0, 0);
    }

    // Starts an incremental live dab stroke: every pointermove only adds
    // new dabs and flushes the changed rectangle to the overlay canvas.
    function startDabLive(points, brush) {
      if (!liveCanvas || !liveCtx) return null;
      syncLiveSize(brush);
      liveCtx.setTransform(1, 0, 0, 1, 0, 0);
      liveCtx.clearRect(0, 0, liveCanvas.width, liveCanvas.height);
      liveCanvas.style.opacity = String(brush.opacity / 100);
      if (!dabRenderer) dabRenderer = HD.createStrokeRenderer();
      const seed = HD.seedForStroke(idx, cur.cells[idx].length, points);
      if (!dabRenderer.begin(brush.style, {
        color: brush.color,
        size: brush.size,
        opacity: brush.opacity,
        seed,
      })) return null;
      dabRenderer.addPoint(points[0][0], points[0][1], points[0][2]);
      if (dabRenderer.hasDirty()) dabRenderer.flushTo(liveCtx);
      return dabRenderer;
    }

    function toPoint(event, rect) {
      const x = ((event.clientX - rect.left) / Math.max(1, rect.width)) * 256;
      const y = ((event.clientY - rect.top) / Math.max(1, rect.height)) * 256;
      return [Math.max(0, Math.min(256, x)), Math.max(0, Math.min(256, y))];
    }

    function eventTime(event) {
      const stamp = Number(event && event.timeStamp);
      return Number.isFinite(stamp) && stamp > 0 ? stamp : performance.now();
    }

    // Pen pressure is used as is; for mouse and touch the pressure is
    // simulated from pointer speed (slower stroke = thicker, like a real
    // brush loading ink on paper).
    function pressureFor(event, dist, dt) {
      if (event.pointerType === "pen" && Number(event.pressure) > 0) {
        return Math.max(0.08, Math.min(1, Number(event.pressure)));
      }
      const speed = dist / Math.max(1, dt);
      return Math.max(0.28, Math.min(0.92, 0.9 - speed * 0.32));
    }

    function samplePoint(event, rect) {
      const pt = toPoint(event, rect);
      const last = active && active.points.length ? active.points[active.points.length - 1] : null;
      const time = eventTime(event);
      const dt = active ? Math.max(1, time - active.lastTime) : 16;
      const dist = last ? Math.hypot(pt[0] - last[0], pt[1] - last[1]) : 0;
      return {
        x: pt[0],
        y: pt[1],
        pressure: pressureFor(event, dist, dt),
        time,
        speed: last ? dist / dt : 0,
      };
    }

    function addSample(sample) {
      if (!active) return false;
      const last = active.points[active.points.length - 1];
      if (last && Math.hypot(sample.x - last[0], sample.y - last[1]) < 0.75) return false;
      active.points.push([sample.x, sample.y, sample.pressure]);
      active.lastTime = sample.time;
      active.speed = Number(sample.speed) || 0;
      if (active.renderer) active.renderer.addPoint(sample.x, sample.y, sample.pressure);
      return true;
    }

    canvas.addEventListener("pointerdown", (event) => {
      if (cur.phase !== "answer") return;
      if (event.pointerType === "mouse" && event.button !== 0) return;
      if (active) return;
      event.preventDefault();
      // Drawing is not text entry: leave the pinyin field so custom hotkeys
      // (hint, undo stroke, clear) work right after drawing without clicking
      // outside. Clicking the field again returns to typing pinyin.
      if (document.activeElement && document.activeElement.id === "pinyin-input") {
        try { document.activeElement.blur(); } catch (_err) { /* ignore */ }
      }
      const rect = canvas.getBoundingClientRect();
      const sample = samplePoint(event, rect);
      if (!(event.pointerType === "pen" && Number(event.pressure) > 0)) sample.pressure = 0.66;
      const brush = brushSettings();
      active = {
        pointerId: event.pointerId,
        points: [[sample.x, sample.y, sample.pressure]],
        lastTime: sample.time,
        brush,
        renderer: null,
        speed: 0,
      };
      try { canvas.setPointerCapture(event.pointerId); } catch (_err) { /* ignore */ }
      if (brush.style === "pen") {
        paintPenLive(active.points, brush);
      } else {
        active.renderer = startDabLive(active.points, brush);
      }
      HD.drawSoundStart(brush.sound, brush.soundVolume, brush.soundStyle);
    });

    canvas.addEventListener("pointermove", (event) => {
      if (!active || event.pointerId !== active.pointerId) return;
      event.preventDefault();
      const rect = canvas.getBoundingClientRect();
      // Coalesced moves keep fast strokes (and the brush pressure) smooth.
      let moved = false;
      let samples = null;
      try {
        if (typeof event.getCoalescedEvents === "function") samples = event.getCoalescedEvents();
      } catch (_err) {
        samples = null;
      }
      if (samples && samples.length) {
        for (let i = 0; i < samples.length; i += 1) {
          if (addSample(samplePoint(samples[i], rect))) moved = true;
        }
      } else {
        moved = addSample(samplePoint(event, rect));
      }
      if (!moved) return;
      if (active.renderer) {
        if (active.renderer.hasDirty()) active.renderer.flushTo(liveCtx);
      } else if (active.brush.style === "pen") {
        paintPenLive(active.points, active.brush);
      }
    });

    function finishStroke(event) {
      if (!active || event.pointerId !== active.pointerId) return;
      const points = active.points;
      const soundKey = active.brush.sound;
      active = null;
      HD.drawSoundEnd(soundKey);
      try { canvas.releasePointerCapture(event.pointerId); } catch (_err) { /* ignore */ }
      clearLive();
      if (cur.phase !== "answer") {
        paintCommitted();
        return;
      }
      if (points.length === 1) {
        const p = points[0];
        points.push([Math.min(255, p[0] + 1.5), Math.min(255, p[1] + 1.5), p[2]]);
      }
      cur.cells[idx].push(points);
      cur.strokeOrder.push(idx);
      paintCommitted();
      syncTrainControls(cur);
    }

    canvas.addEventListener("pointerup", finishStroke);
    canvas.addEventListener("pointercancel", finishStroke);
    canvas.addEventListener("lostpointercapture", (event) => {
      if (active && active.pointerId === event.pointerId) finishStroke(event);
    });
    canvas.addEventListener("contextmenu", (event) => event.preventDefault());

    function resetCell() {
      syncLiveSize(brushSettings());
      clearLive();
      paintCommitted();
    }

    resetCell();
    cur.painters[idx] = resetCell;
  }

  function repaintCell(cur, idx) {
    if (cur.painters && typeof cur.painters[idx] === "function") cur.painters[idx]();
  }

  function undoStroke(cur) {
    if (cur.phase !== "answer" || !cur.strokeOrder.length) return;
    const idx = cur.strokeOrder.pop();
    if (cur.cells[idx]) cur.cells[idx].pop();
    repaintCell(cur, idx);
    syncTrainControls(cur);
  }

  function clearCell(cur, idx) {
    if (cur.phase !== "answer" || !cur.cells[idx]) return;
    cur.cells[idx] = [];
    cur.strokeOrder = cur.strokeOrder.filter((cellIdx) => cellIdx !== idx);
    repaintCell(cur, idx);
    syncTrainControls(cur);
  }

  function clearAllStrokes(cur) {
    if (cur.phase !== "answer" || !cur.strokeOrder.length) return;
    cur.cells = cur.cells.map(() => []);
    cur.strokeOrder = [];
    cur.cells.forEach((_, idx) => repaintCell(cur, idx));
    syncTrainControls(cur);
  }

  /* ------------------------------------------------------------- checking */

  async function submitCheck() {
    const s = HD.state.session;
    const cur = s && s.current;
    if (!s || !cur || cur.phase !== "answer") return;
    const input = $("#pinyin-input", HD.els.view);
    cur.pinyin = input ? input.value : cur.pinyin;
    cur.phase = "busy";
    syncTrainControls(cur);
    const ok = await window.Recognizer.ready;
    if (HD.state.session !== s || s.current !== cur) return;
    if (!ok) {
      cur.phase = "answer";
      syncTrainControls(cur);
      HD.showToast("Распознавание недоступно. Перезапустите приложение.", "error");
      return;
    }
    try {
      const candidates = await Promise.all(
        cur.cells.map((strokes) =>
          window.Recognizer.recognize(strokes, 8).then((list) => list.map((item) => item.character))
        )
      );
      if (HD.state.session !== s || s.current !== cur) return;
      const res = await HD.api("/api/cards/" + cur.card.id + "/check", {
        method: "POST",
        body: { pinyin: cur.pinyin, candidates },
      });
      if (HD.state.session !== s || s.current !== cur) return;
      cur.candidates = candidates;
      cur.evaluation = res.evaluation;
      cur.answer = res.answer;
      cur.ratingPreviews = res.rating_previews;
      cur.revealOnly = false;
      cur.lastElapsed = Math.round(performance.now() - cur.startedAt);
      cur.phase = "revealed";
      if (HD.state.view === "train") {
        revealCard(cur);
        maybeAutoPronounce(cur);
      }
    } catch (err) {
      if (HD.state.session !== s || s.current !== cur) return;
      cur.phase = "answer";
      if (HD.state.view === "train") syncTrainControls(cur);
      HD.showToast(err.message || "Не удалось проверить ответ", "error");
    }
  }

  async function revealAnswer() {
    const s = HD.state.session;
    const cur = s && s.current;
    if (!s || !cur || cur.phase !== "answer") return;
    const input = $("#pinyin-input", HD.els.view);
    cur.pinyin = input ? input.value : cur.pinyin;
    cur.phase = "busy";
    syncTrainControls(cur);
    try {
      const res = await HD.api("/api/cards/" + cur.card.id + "/check", {
        method: "POST",
        body: { reveal: true },
      });
      if (HD.state.session !== s || s.current !== cur) return;
      cur.candidates = null;
      cur.evaluation = null;
      cur.answer = res.answer;
      cur.ratingPreviews = res.rating_previews;
      cur.revealOnly = true;
      cur.lastElapsed = Math.round(performance.now() - cur.startedAt);
      cur.phase = "revealed";
      if (HD.state.view === "train") {
        revealCard(cur);
        maybeAutoPronounce(cur);
      }
    } catch (err) {
      if (HD.state.session !== s || s.current !== cur) return;
      cur.phase = "answer";
      if (HD.state.view === "train") syncTrainControls(cur);
      HD.showToast(err.message || "Не удалось показать ответ", "error");
    }
  }

  function badgeTopTitle(top) {
    return (top || []).slice(0, 5).map((ch, i) => (i + 1) + ". " + ch).join(" ");
  }

  function cellBadgeHtml(cellEval) {
    const top = cellEval.top || [];
    const topTitle = esc(badgeTopTitle(top));
    if (cellEval.status === "correct") {
      return '<span class="cell-ok" title="' + topTitle + '">✓ Распознано: <b lang="zh">' + esc(cellEval.recognized) + "</b></span>";
    }
    if (cellEval.status === "close") {
      return '<span class="cell-close" title="' + topTitle + '">≈ Похоже на <b lang="zh">' + esc(cellEval.recognized || "—") + "</b></span>";
    }
    const title = top.length ? ' title="' + topTitle + '"' : "";
    return '<span class="cell-bad"' + title + ">✗ Не распознано</span>";
  }

  function answerPanelHtml(cur) {
    const answer = cur.answer || { hanzi: "", pinyin: "", audio: null, example: null };
    let verdicts = "";
    if (cur.evaluation) {
      const ev = cur.evaluation;
      const statuses = ev.cells.map((cell) => cell.status);
      let hClass = "bad";
      let hText = "Иероглифы: не распознано";
      if (ev.hanzi_ok) {
        hClass = "ok";
        hText = "Иероглифы: верно ✓";
      } else if (statuses.indexOf("close") !== -1) {
        hClass = "warn";
        hText = "Иероглифы: распознано неточно";
      }
      let pClass = "bad";
      let pText = "Пиньинь: неверно";
      if (ev.pinyin.status === "correct") {
        pClass = "ok";
        pText = "Пиньинь: верно ✓";
      } else if (ev.pinyin.status === "tone_error") {
        pClass = "warn";
        pText = ev.pinyin.detail === "missing_tones" ? "Пиньинь: нет тонов" : "Пиньинь: неверный тон";
      } else if (ev.pinyin.status === "empty") {
        pText = "Пиньинь: не введён";
      }
      verdicts =
        '<span class="verdict ' + hClass + '">' + hText + "</span>" +
        '<span class="verdict ' + pClass + '">' + pText + "</span>";
      if (ev.all_ok) verdicts += '<span class="verdict ok">Всё верно</span>';
    }

    const replayTitle = hotkeyTitle("Повторить порядок черт", "hotkey_replay_strokes", "p");
    return (
      '<section class="answer-panel" id="answer-panel" aria-live="polite">' +
        '<div class="answer-top">' +
          '<div class="answer-main">' +
            '<div class="answer-label">Правильный ответ</div>' +
            '<div class="answer-identity">' +
              '<div class="answer-hanzi" lang="zh">' + HD.hanziHtml(answer.hanzi) + "</div>" +
              '<div class="answer-say">' +
                '<div class="answer-pinyin">' + esc(answer.pinyin) + "</div>" +
                sayButtonHtml(answer.audio) +
              "</div>" +
            "</div>" +
            (verdicts ? '<div class="verdict-row">' + verdicts + "</div>" : "") +
          "</div>" +
          '<div class="answer-anim">' +
            '<div class="answer-anim-head"><span>Порядок черт</span><button type="button" class="link-btn" id="replay-strokes" title="' + esc(replayTitle) + '">Повторить' + toolKeyHtml("hotkey_replay_strokes", "p") + "</button></div>" +
            '<div class="writers" id="writers"></div>' +
          "</div>" +
        "</div>" +
        exampleBlockHtml(answer) +
        ratingRowHtml() +
      "</section>"
    );
  }

  function initWriters(cur) {
    const host = $("#writers", HD.els.view);
    if (!host) return;
    host.innerHTML = "";
    cur.writers = [];
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#8b73f0";
    const chars = Array.from((cur.answer && cur.answer.hanzi) || "");
    chars.forEach((ch, idx) => {
      const box = document.createElement("div");
      box.className = "writer-box";
      box.title = "Нажмите, чтобы повторить написание";
      host.appendChild(box);
      if (typeof window.HanziWriter === "undefined") {
        box.classList.add("is-fallback");
        box.textContent = ch;
        return;
      }
      try {
        const writer = window.HanziWriter.create(box, ch, {
          width: 72,
          height: 72,
          padding: 6,
          showCharacter: false,
          showOutline: true,
          strokeColor: "#e9e6f5",
          radicalColor: accent,
          outlineColor: "#3c3c3c",
          strokeAnimationSpeed: 1,
          delayBetweenStrokes: 220,
          strokeFadeDuration: 250,
          charDataLoader: (char, onComplete) => {
            fetch("/api/hanzi-data/" + encodeURIComponent(char))
              .then((res) => {
                if (!res.ok) throw new Error("HTTP " + res.status);
                return res.json();
              })
              .then(onComplete)
              .catch((err) => {
                console.warn("Hanzi Writer data failed for", char, err);
                box.innerHTML = "";
                box.classList.add("is-fallback");
                box.textContent = char;
              });
          },
        });
        cur.writers.push(writer);
        setTimeout(() => {
          if (cur.phase !== "revealed") return;
          try { writer.animateCharacter(); } catch (_err) { /* ignore */ }
        }, idx * 420);
      } catch (err) {
        console.warn("Hanzi Writer init failed:", err);
        box.classList.add("is-fallback");
        box.textContent = ch;
      }
    });
  }

  function replayWriters(cur) {
    (cur.writers || []).forEach((writer) => {
      try { writer.animateCharacter(); } catch (_err) { /* ignore */ }
    });
  }

  function revealCard(cur) {
    const view = HD.els.view;
    closeWriteFullscreen();
    syncTrainControls(cur);
    const cellsEl = $("#cells", view);
    if (cellsEl) cellsEl.classList.add("is-locked");
    if (cur.evaluation) {
      cur.evaluation.cells.forEach((cellEval, idx) => {
        const box = view.querySelector('.cell-box[data-cell="' + idx + '"]');
        if (!box) return;
        const cls = cellEval.status === "correct" ? "is-correct" : cellEval.status === "close" ? "is-close" : "is-wrong";
        box.classList.add(cls);
        const badge = box.querySelector(".cell-badge");
        if (badge) badge.innerHTML = cellBadgeHtml(cellEval);
      });
    }
    const slot = $("#answer-slot", view);
    if (slot) slot.innerHTML = answerPanelHtml(cur);
    const panel = $("#answer-panel", view);
    if (!panel) return;
    initWriters(cur);
    $$("[data-rating]", panel).forEach((btn) => {
      btn.addEventListener("click", () => rateCard(btn.dataset.rating));
    });
    const replay = $("#replay-strokes", panel);
    if (replay) replay.addEventListener("click", () => replayWriters(cur));
    const say = $("#say-btn", panel);
    if (say) say.addEventListener("click", () => playAudioUrl(cur, cur.answer && cur.answer.audio, say, "word"));
    const exSay = $("#example-say-btn", panel);
    if (exSay) {
      exSay.addEventListener("click", () =>
        playAudioUrl(cur, cur.answer && cur.answer.example && cur.answer.example.audio, exSay, "example")
      );
    }
    bindContextSpoiler(panel);
    $$(".writer-box", panel).forEach((box, idx) => {
      box.addEventListener("click", () => {
        const writer = cur.writers && cur.writers[idx];
        if (writer) {
          try { writer.animateCharacter(); } catch (_err) { /* ignore */ }
        }
      });
    });
    if (document.activeElement && typeof document.activeElement.blur === "function") document.activeElement.blur();
    try { view.focus({ preventScroll: true }); } catch (_err) { /* ignore */ }
    requestAnimationFrame(() => {
      try { panel.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (_err) { /* ignore */ }
    });
  }

  /* -------------------------------------------------------------- grading */

  function setRatingDisabled(flag) {
    $$("[data-rating]", HD.els.view).forEach((btn) => {
      btn.disabled = flag;
    });
  }

  async function rateCard(rating) {
    const state = HD.state;
    const s = state.session;
    const cur = s && s.current;
    if (!s || !cur || cur.phase !== "revealed" || cur.ratingBusy) return;
    if (rating !== "again" && rating !== "good") return;
    cur.ratingBusy = true;
    setRatingDisabled(true);

    const mode = s.type === "anki" ? "anki" : "writing";
    let reviewId = null;
    let reviewRes = null;
    if (s.mode === "srs") {
      const payload = {
        rating,
        mode,
        elapsed_ms: cur.lastElapsed || Math.round(performance.now() - cur.startedAt),
      };
      if (s.type === "anki") {
        // Anki/Quizlet: the answer was shown, but the typed pinyin is still graded.
        payload.reveal = true;
        payload.pinyin = cur.pinyin;
      } else if (cur.revealOnly) {
        payload.reveal = true;
      } else {
        payload.pinyin = cur.pinyin;
        payload.candidates = cur.candidates || [];
      }
      try {
        const res = await HD.api("/api/cards/" + cur.card.id + "/review", { method: "POST", body: payload });
        if (HD.state.session !== s || s.current !== cur) return;
        reviewRes = res || null;
        reviewId = res && res.review_id ? res.review_id : null;
      } catch (err) {
        if (HD.state.session !== s || s.current !== cur) return;
        cur.ratingBusy = false;
        setRatingDisabled(false);
        HD.showToast(err.message || "Не удалось сохранить оценку", "error");
        return;
      }
    }

    // Remember everything needed to bring the graded card back (undo rating).
    s.undoStack = s.undoStack || [];
    s.undoStack.push({
      cur,
      queue: s.queue.slice(),
      learning: (s.learning || []).map((item) => ({ card: item.card, dueAt: item.dueAt })),
      goodCount: s.goodCount,
      againCount: s.againCount,
      reviewId,
      srs: s.mode === "srs",
      rating,
    });
    if (s.undoStack.length > 50) s.undoStack.shift();

    if (rating === "again") s.againCount += 1;
    else s.goodCount += 1;

    if (reviewRes && reviewRes.progress) {
      const prog = reviewRes.progress;
      const suspended = !!(reviewRes.suspended || prog.suspended);
      if (suspended) {
        if (reviewRes.leech) {
          // Difficult card reached the lapse threshold and was suspended in
          // this mode on the server: do not requeue it in the current session.
          HD.showToast("Трудная карточка отложена — вернуть её можно в разделе «Карточки».", "info");
        }
      } else if (reviewRes.requeue && (prog.state === "learning" || prog.state === "relearning")) {
        // Both «Снова» and a non-graduating «Хорошо» schedule a timed learning
        // step.  The server sends the delay relative to grading time; fall back
        // to its due timestamp when an older server response has no delay.
        const delay = Number(reviewRes.due_in_ms);
        const dueAt = Number.isFinite(delay) && delay >= 0
          ? Date.now() + delay
          : (Number(prog.due_at) || Date.now());
        scheduleLearning(s, cur.card, dueAt);
      }
    } else if (rating === "again") {
      // Free practice has no scheduler and keeps the end-of-queue repeat.
      s.queue.push(cur.card);
    }
    s.current = null;
    if (HD.state.view === "train") renderTrain();
  }

  async function undoLastRating() {
    const s = HD.state.session;
    if (!s || s.undoBusy) return;
    const stack = s.undoStack || [];
    const entry = stack[stack.length - 1];
    if (!entry) return;
    s.undoBusy = true;
    stopWaitTimer(s);
    const undoBtn = $("#undo-rating", HD.els.view);
    if (undoBtn) undoBtn.disabled = true;
    try {
      if (entry.srs) {
        if (!entry.reviewId) return;
        try {
          await HD.api("/api/reviews/" + entry.reviewId + "/undo", { method: "POST" });
        } catch (err) {
          if (HD.state.session !== s) return;
          stack.pop();
          HD.showToast((err && err.message) || "Не удалось отменить оценку", "error");
          if (HD.state.view === "train") renderTrain();
          return;
        }
        if (HD.state.session !== s) return;
      }
      stack.pop();
      s.queue = entry.queue.slice();
      s.learning = (entry.learning || []).map((item) => ({ card: item.card, dueAt: item.dueAt }));
      s.waiting = false;
      s.goodCount = entry.goodCount;
      s.againCount = entry.againCount;
      s.current = entry.cur;
      entry.cur.ratingBusy = false;
      if (HD.state.view === "train") renderTrain();
    } finally {
      s.undoBusy = false;
      const current = $("#undo-rating", HD.els.view);
      if (current && HD.state.session === s) {
        current.disabled = !(s.undoStack && s.undoStack.length);
      }
    }
  }

  function limitsReached(s) {
    const limits = s && s.limits;
    return !!(limits && !limits.ignored && Number(limits.hidden_total || 0) > 0);
  }

  function limitSummaryText(limits) {
    const parts = [];
    if (Number(limits.hidden_new || 0) > 0) parts.push("новых — " + limits.hidden_new);
    if (Number(limits.hidden_review || 0) > 0) parts.push("к повторению — " + limits.hidden_review);
    return "Дневной лимит выполнен. На сегодня осталось: " + parts.join(", ") + ".";
  }

  function formatWaitClock(ms) {
    const total = Math.max(0, Math.ceil(ms / 1000));
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    return minutes + ":" + String(seconds).padStart(2, "0");
  }

  function waitRemainingMs(s) {
    if (!s.learning || !s.learning.length) return 0;
    return Math.max(0, s.learning[0].dueAt - Date.now());
  }

  function syncWaitCountdown(s) {
    if (HD.state.view !== "train" || HD.state.session !== s || !s.waiting) return;
    const el = $("#wait-countdown", HD.els.view);
    if (el) el.textContent = formatWaitClock(waitRemainingMs(s));
  }

  function startWaitTimer(s) {
    stopWaitTimer(s);
    const tick = () => {
      if (HD.state.view !== "train" || HD.state.session !== s || !s.waiting) {
        stopWaitTimer(s);
        return;
      }
      if (waitRemainingMs(s) <= 0) {
        renderTrain();
        return;
      }
      syncWaitCountdown(s);
    };
    s.waitTimer = setInterval(tick, WAIT_TICK_MS);
    syncWaitCountdown(s);
  }

  // Shown when the regular queue is finished but cards on a learning or
  // relearning step are still scheduled for later in this session.  The next
  // card opens automatically as soon as its due time arrives.
  function renderWaiting(s) {
    s.waiting = true;
    const view = HD.els.view;
    const undoKey = hotkeyLabel("hotkey_undo_rating", "ctrl+z");
    const undoHint = HD.isAndroid
      ? "Можно отменить последнюю оценку кнопкой «Отменить оценку»"
      : "Можно отменить последнюю оценку (" + esc(undoKey) + ")";
    view.innerHTML =
      '<div class="train train-wait">' +
        trainBarHtml(s) +
        '<section class="waiting" id="waiting" aria-live="polite">' +
          '<div class="waiting-icon" aria-hidden="true">' +
            '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>' +
          "</div>" +
          '<h1 class="waiting-title">Следующая карточка скоро вернётся</h1>' +
          '<p class="waiting-text">Карточка на шаге изучения вернётся через <b class="wait-countdown" id="wait-countdown">' +
            esc(formatWaitClock(waitRemainingMs(s))) + "</b>.</p>" +
          '<p class="waiting-note">Она появится автоматически, когда подойдёт время шага. ' + undoHint + " или завершить тренировку.</p>" +
        "</section>" +
      "</div>";
    const exit = $("#exit-session", view);
    if (exit) exit.addEventListener("click", exitSession);
    const undoBtn = $("#undo-rating", view);
    if (undoBtn) undoBtn.addEventListener("click", () => undoLastRating());
    startWaitTimer(s);
  }

  function renderSummary() {
    const s = HD.state.session;
    stopWaitTimer(s);
    s.waiting = false;
    const limitScreen = limitsReached(s);
    const title = limitScreen ? "На сегодня всё" : s.emptyAtStart ? "Нечего повторять" : "Готово";
    const canUndo = !s.emptyAtStart && !!(s.undoStack && s.undoStack.length);
    const undoKey = hotkeyLabel("hotkey_undo_rating", "ctrl+z");
    const undoBtn = canUndo
      ? '<button type="button" class="btn btn-secondary btn-lg" id="sum-undo"><span>Отменить последнюю оценку</span>' +
        (HD.isAndroid ? "" : " <kbd>" + esc(undoKey) + "</kbd>") +
        "</button>"
      : "";
    let buttons;
    let noteHtml = "";
    if (limitScreen) {
      noteHtml = '<p class="summary-note" id="sum-limit-note">' + esc(limitSummaryText(s.limits)) + "</p>";
      buttons =
        '<button type="button" class="btn btn-primary btn-lg" id="sum-continue">Продолжить сверх лимита</button>' +
        undoBtn +
        '<button type="button" class="btn btn-secondary btn-lg" id="sum-home">На главную</button>' +
        '<button type="button" class="btn btn-ghost btn-lg" id="sum-cards">К карточкам</button>';
    } else if (s.emptyAtStart) {
      buttons =
        '<button type="button" class="btn btn-primary btn-lg" id="sum-home">На главную</button>' +
        '<button type="button" class="btn btn-secondary btn-lg" id="sum-cards">К карточкам</button>';
    } else {
      buttons =
        '<button type="button" class="btn btn-primary btn-lg" id="sum-home">На главную</button>' + undoBtn;
    }

    const typeLabel = s.type === "anki" ? "Anki/Quizlet" : "Writing";
    const meta = typeLabel + (s.deckTitle ? " · " + s.deckTitle : "");
    const view = HD.els.view;
    view.innerHTML =
      '<section class="summary">' +
        '<div class="summary-type">' + esc(meta) + "</div>" +
        "<h1>" + esc(title) + "</h1>" +
        noteHtml +
        '<div class="summary-actions">' + buttons + "</div>" +
      "</section>";

    const on = (id, fn) => {
      const el = $("#" + id, view);
      if (el) el.addEventListener("click", fn);
    };
    on("sum-home", () => {
      HD.state.session = null;
      HD.navigate("home");
    });
    on("sum-cards", () => {
      const current = HD.state.session;
      if (current && current.deckId) {
        HD.state.cardsDeckId = current.deckId;
        HD.state.cardsAllDecks = false;
      }
      HD.state.session = null;
      HD.navigate("cards");
    });
    on("sum-undo", () => undoLastRating());
    on("sum-continue", () => {
      const current = HD.state.session;
      if (!current) return;
      restartTraining({ type: current.type, mode: "srs", deckId: current.deckId, ignoreLimits: true });
    });
  }

  function handleKeydown(event) {
    const state = HD.state;
    const s = state.session;
    if (state.view !== "train" || !s) return;
    if (event.key === "Escape") {
      const area = $("#draw-area", HD.els.view);
      if (area && area.classList.contains("is-fullscreen")) {
        event.preventDefault();
        closeWriteFullscreen();
      }
      return;
    }
    const cur = s.current;
    const target = event.target;
    const editable = !!target && (
      target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable
    );
    const combo = HD.eventHotkey(event);

    // Undo the last rating: the configured key (Ctrl+Z by default) anywhere
    // outside a text field. Plain Z stays a legacy alias while rating undo
    // keeps its default Ctrl+Z and no other action is bound to plain Z.
    // Inside an empty pinyin field a modified or named undo key also works,
    // so rating undo is available on the freshly focused next card without
    // swallowing ordinary letters typed into the pinyin field.
    const undoKey = HD.hotkeyFor("hotkey_undo_rating", "ctrl+z");
    const plainZClaimed = HD.HOTKEY_FIELDS.some((field) => HD.hotkeyFor(field) === "z");
    const legacyUndo = undoKey === "ctrl+z" && !plainZClaimed;
    const pinyinField = editable && target && (target.id === "pinyin-input" || target.id === "anki-pinyin");
    const fieldEmpty = pinyinField && String(target.value || "").length === 0;
    const undoWorksInField = fieldEmpty && (combo.indexOf("+") !== -1 || combo.length > 1);
    if (
      combo &&
      ((!editable && (combo === undoKey || (combo === "z" && legacyUndo))) ||
        (undoWorksInField && combo === undoKey))
    ) {
      event.preventDefault();
      undoLastRating();
      return;
    }
    if (!cur) return;

    const undoStrokeKey = HD.hotkeyFor("hotkey_undo_stroke", "z");
    if (!editable && combo) {
      // Writing actions on the answer step: hint, undo last stroke, clear all.
      if (s.type === "writing" && cur.phase === "answer") {
        if (combo === HD.hotkeyFor("hotkey_hint", "h")) {
          event.preventDefault();
          showNextHint(cur);
          return;
        }
        if (combo === undoStrokeKey) {
          event.preventDefault();
          if (cur.strokeOrder && cur.strokeOrder.length) undoStroke(cur);
          return;
        }
        if (combo === HD.hotkeyFor("hotkey_clear_strokes", "delete")) {
          event.preventDefault();
          if (cur.strokeOrder && cur.strokeOrder.length) clearAllStrokes(cur);
          return;
        }
      }
      if (cur.phase === "revealed") {
        if (s.type === "writing" && combo === HD.hotkeyFor("hotkey_replay_strokes", "p")) {
          event.preventDefault();
          replayWriters(cur);
          return;
        }
        if (combo === HD.hotkeyFor("hotkey_word", "r")) {
          const audioUrl = cur.answer && cur.answer.audio;
          if (audioUrl) {
            event.preventDefault();
            playAudioUrl(cur, audioUrl, $("#say-btn", HD.els.view), "word");
          }
          return;
        }
        if (combo === HD.hotkeyFor("hotkey_sentence", "t")) {
          const exampleAudio = cur.answer && cur.answer.example && cur.answer.example.audio;
          if (exampleAudio) {
            event.preventDefault();
            playAudioUrl(cur, exampleAudio, $("#example-say-btn", HD.els.view), "example");
          }
          return;
        }
        if (combo === HD.hotkeyFor("hotkey_again", "q")) {
          event.preventDefault();
          rateCard("again");
          return;
        }
        if (combo === HD.hotkeyFor("hotkey_good", "e")) {
          event.preventDefault();
          rateCard("good");
          return;
        }
      }
    }

    // Modified keys not claimed by a configured training hotkey keep their
    // native browser behaviour (for example Ctrl+Z inside a non-empty field).
    if (event.ctrlKey || event.metaKey || event.altKey) return;

    const isSpace = event.key === " " || event.key === "Spacebar";
    const isEnter = event.key === "Enter";
    const control = target && target.closest ? target.closest("button, a") : null;

    if (s.type === "anki" && cur.phase === "question") {
      if (!isSpace && !isEnter) return;
      // Focused buttons (padlock, show answer, exit) keep native Space/Enter.
      if (control) return;
      if (editable) {
        // A space never goes into the pinyin field; it reveals the answer.
        // Enter in the field is handled by the form submit.
        if (isSpace) {
          event.preventDefault();
          revealAnki();
        }
        return;
      }
      event.preventDefault();
      revealAnki();
      return;
    }
    if (cur.phase === "answer") {
      if (!isSpace && !isEnter) return;
      // Buttons and links keep native Space/Enter activation (hint, clear, check,
      // reveal, show answer). Inside the pinyin input Enter submits the form.
      if (editable) {
        if (isSpace) {
          event.preventDefault();
          revealAnswer();
        }
        return;
      }
      if (control) return;
      event.preventDefault();
      if (isEnter) submitCheck();
      else revealAnswer();
      return;
    }
  }

  HD.pages.train = {
    async enter(seq) {
      if (HD.state.session) {
        renderTrain();
        return;
      }
      const params = HD.normalizeTrainParams(HD.pendingTrain || HD.lastTrain || {});
      HD.pendingTrain = null;
      HD.lastTrain = params;
      await loadSession(params, seq);
    },
    leave() {
      closeWriteFullscreen();
      stopWaitTimer(HD.state.session);
      HD.stopAudio();
    },
    handleKeydown,
  };
})();
