/* Character components: clickable hanzi and the composition modal. */
(function () {
  "use strict";

  const HD = window.HD;
  const { esc } = HD;

  const cache = new Map();
  let stack = [];

  function isCjk(ch) {
    return /[\u2e80-\u2eff\u3400-\u4dbf\u4e00-\u9fff]/.test(ch);
  }

  // Punctuation that must not start a line stays glued to the character
  // before it, and opening punctuation stays with the character after it.
  const OPENING_PUNCT = "（【《「『〈“‘([{";
  const CLOSING_PUNCT = "，。、；：！？…）】》」』〉”’·,.;:!?%)]}";

  // Turn text into HTML where every Chinese character is a button that opens
  // the composition modal.  opts.target highlights the studied word; with
  // opts.words (tokens from the context sentence) every character also carries
  // the pinyin and meaning of the word it belongs to in the sentence.
  function hanziHtml(text, opts) {
    const value = String(text == null ? "" : text);
    const target = opts && opts.target ? String(opts.target) : "";
    const hits = opts && opts.hits ? opts.hits : null;
    const hitClass = (ch) => (hits && hits.has && hits.has(ch) ? " is-hit" : "");
    let targetStart = -1;
    let targetEnd = -1;
    if (target) {
      const pos = value.indexOf(target);
      if (pos !== -1) {
        targetStart = pos;
        targetEnd = pos + target.length;
      }
    }
    const tokens = opts && Array.isArray(opts.words) ? opts.words : null;
    const wordAt = new Map();
    if (tokens && tokens.length) {
      const joined = tokens.map((tok) => String((tok && tok.text) || "")).join("");
      if (joined === value) {
        let pos = 0;
        for (const tok of tokens) {
          const tokenText = String((tok && tok.text) || "");
          const chars = Array.from(tokenText);
          if (chars.length > 1 && chars.every((ch) => isCjk(ch))) {
            for (let k = 0; k < tokenText.length; k += 1) {
              wordAt.set(pos + k, tok);
            }
          }
          pos += tokenText.length;
        }
      }
    }
    const plain = (s) => '<span class="hz-plain">' + esc(s) + "</span>";
    const clusters = [];
    let lastChar = null; // cluster of the CJK character right before the cursor
    let pendingOpen = ""; // opening punctuation waiting for the next character
    let i = 0;
    while (i < value.length) {
      const ch = value[i];
      if (isCjk(ch)) {
        const isTarget = i >= targetStart && i < targetEnd;
        const tok = wordAt.get(i);
        const wordAttrs = tok
          ? ' data-word="' + esc(tok.text) + '"' +
            (tok.pinyin ? ' data-word-pinyin="' + esc(tok.pinyin) + '"' : "") +
            (tok.meaning ? ' data-word-meaning="' + esc(tok.meaning) + '"' : "")
          : "";
        const btn =
          '<button type="button" class="hz-char' + hitClass(ch) + (isTarget ? " is-target" : "") + '" data-hz="' + esc(ch) + '"' + wordAttrs +
          ' title="Состав иероглифа ' + esc(ch) + '" aria-label="Иероглиф ' + esc(ch) + ': состав">' +
          esc(ch) +
          "</button>";
        const cluster = { html: pendingOpen + btn, extra: "", keep: !!pendingOpen };
        pendingOpen = "";
        clusters.push(cluster);
        lastChar = cluster;
        i += 1;
        continue;
      }
      // Gather a whole non-CJK run so Latin words and spaces wrap naturally.
      let j = i;
      while (j < value.length && !isCjk(value[j])) j += 1;
      let run = value.slice(i, j);
      // Closing punctuation glued to the previous character never starts a line.
      if (lastChar) {
        let k = 0;
        while (k < run.length && CLOSING_PUNCT.includes(run[k])) k += 1;
        if (k > 0) {
          lastChar.extra += plain(run.slice(0, k));
          lastChar.keep = true;
          run = run.slice(k);
        }
      }
      // Opening punctuation stays with the character that follows it.
      let tail = "";
      while (run.length && OPENING_PUNCT.includes(run[run.length - 1])) {
        tail = run[run.length - 1] + tail;
        run = run.slice(0, -1);
      }
      if (tail) pendingOpen += plain(tail);
      if (run) {
        clusters.push({ html: pendingOpen + plain(run), extra: "", keep: false });
        pendingOpen = "";
        lastChar = null;
      }
      i = j;
    }
    let html = "";
    for (const c of clusters) {
      const body = c.html + c.extra;
      html += c.keep ? '<span class="hz-keep">' + body + "</span>" : body;
    }
    return html + pendingOpen;
  }

  /* ------------------------------------------------------- IDS formula art */

  // Ideographic description characters (⿰⿱…) are missing from common Windows
  // fonts and render as tofu, so each operator is drawn as a small inline SVG
  // pictogram followed by the component characters.
  const IDS_ICONS = {
    "⿰": '<rect x="3" y="4.5" width="8" height="15" rx="2"/><rect x="13" y="4.5" width="8" height="15" rx="2"/>',
    "⿱": '<rect x="4.5" y="3" width="15" height="8" rx="2"/><rect x="4.5" y="13" width="15" height="8" rx="2"/>',
    "⿲": '<rect x="2.5" y="4.5" width="5.5" height="15" rx="1.8"/><rect x="9.25" y="4.5" width="5.5" height="15" rx="1.8"/><rect x="16" y="4.5" width="5.5" height="15" rx="1.8"/>',
    "⿳": '<rect x="4.5" y="2.5" width="15" height="5.5" rx="1.8"/><rect x="4.5" y="9.25" width="15" height="5.5" rx="1.8"/><rect x="4.5" y="16" width="15" height="5.5" rx="1.8"/>',
    "⿴": '<rect x="3" y="3" width="18" height="18" rx="3"/><rect x="8.5" y="8.5" width="7" height="7" rx="1.5" fill="currentColor" stroke="none"/>',
    "⿵": '<path d="M5 19.5V6a2.5 2.5 0 0 1 2.5-2.5h9A2.5 2.5 0 0 1 19 6v13.5"/><rect x="8.8" y="9" width="6.4" height="6.4" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿶": '<path d="M5 4.5V18a2.5 2.5 0 0 0 2.5 2.5h9A2.5 2.5 0 0 0 19 18V4.5"/><rect x="8.8" y="8.6" width="6.4" height="6.4" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿷": '<path d="M19.5 5H6a2.5 2.5 0 0 0-2.5 2.5v9A2.5 2.5 0 0 0 6 19h13.5"/><rect x="9.2" y="8.8" width="6.4" height="6.4" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿸": '<path d="M19 4.5H8.5A4 4 0 0 0 4.5 8.5V19"/><rect x="10.5" y="9.5" width="6.5" height="6.5" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿹": '<path d="M5 4.5h10.5a4 4 0 0 1 4 4V19"/><rect x="7" y="9.5" width="6.5" height="6.5" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿺": '<path d="M4.5 5v10.5a4 4 0 0 0 4 4H19"/><rect x="10.5" y="7" width="6.5" height="6.5" rx="1.4" fill="currentColor" stroke="none"/>',
    "⿻": '<rect x="3.5" y="4" width="11" height="11" rx="2.2"/><rect x="9.5" y="9" width="11" height="11" rx="2.2"/>',
  };

  function formulaHtml(decomposition) {
    const ids = String(decomposition || "");
    if (!ids) return "";
    const rootOp = IDS_ICONS[ids[0]] ? ids[0] : "";
    let parts = "";
    for (let i = rootOp ? 1 : 0; i < ids.length; i += 1) {
      const ch = ids[i];
      if (IDS_ICONS[ch]) continue; // nested operator, the root pictogram describes the layout
      const unknown = ch === "？" || ch === "?";
      parts +=
        '<span class="comp-formula-part' + (unknown ? " is-unknown" : "") + '"' +
        (unknown ? "" : ' lang="zh"') + ">" + esc(unknown ? "？" : ch) + "</span>";
    }
    const icon = rootOp
      ? '<svg class="ids-op" data-op="' + rootOp + '" viewBox="0 0 24 24" fill="none" stroke="currentColor"' +
        ' stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + IDS_ICONS[rootOp] + "</svg>"
      : "";
    return (
      '<span class="comp-formula" data-ids="' + esc(ids) + '">' + icon +
      '<span class="comp-formula-parts">' + parts + "</span></span>"
    );
  }

  /* ------------------------------------------------------------ modal body */

  function componentsModalOpen() {
    return !!document.querySelector("#modal-root .components-modal");
  }

  function modalShell(bodyHtml, title) {
    return (
      '<div class="modal-backdrop">' +
        '<div class="modal components-modal" role="dialog" aria-modal="true" aria-labelledby="components-title">' +
          '<div class="modal-head"><h2 id="components-title">' + esc(title || "Состав иероглифа") + '</h2><button type="button" class="icon-btn" data-close-modal aria-label="Закрыть">×</button></div>' +
          '<div class="modal-body" id="components-body">' + bodyHtml + "</div>" +
        "</div>" +
      "</div>"
    );
  }

  function meaningHtml(text) {
    return text ? esc(text) : '<span class="comp-nomeaning">значение не указано</span>';
  }

  function componentCardHtml(part, radical) {
    const badges = [];
    if (radical && part.char === radical) badges.push('<span class="comp-badge">ключ</span>');
    if (part.decomposable) badges.push('<span class="comp-badge comp-badge-more">состоит из частей</span>');
    return (
      '<button type="button" class="comp-card' + (part.decomposable ? " is-more" : "") + '" data-hz="' + esc(part.char) + '"' +
        ' title="' + (part.decomposable ? "Нажмите, чтобы узнать состав " + esc(part.char) : "Иероглиф " + esc(part.char)) + '">' +
        '<span class="comp-card-char" lang="zh">' + esc(part.char) + "</span>" +
        '<span class="comp-card-info">' +
          '<span class="comp-card-top">' +
            (part.pinyin ? '<span class="comp-card-pinyin">' + esc(part.pinyin) + "</span>" : "") +
            badges.join("") +
          "</span>" +
          '<span class="comp-card-meaning">' + meaningHtml(part.meaning) + "</span>" +
        "</span>" +
      "</button>"
    );
  }

  function compositionHtml(data, includeHint) {
    let html =
      '<div class="comp-hero">' +
        '<div class="comp-hero-char" lang="zh">' + esc(data.char) + "</div>" +
        '<div class="comp-hero-info">' +
          (data.pinyin ? '<div class="comp-hero-pinyin">' + esc(data.pinyin) + "</div>" : "") +
          '<div class="comp-hero-meaning">' + meaningHtml(data.meaning) + "</div>" +
          (data.radical
            ? '<div class="comp-hero-radical">Ключ (радикал): <b lang="zh">' + esc(data.radical) + "</b>" +
              (data.radical_info && data.radical_info.meaning ? " — " + esc(data.radical_info.meaning) : "") +
              "</div>"
            : "") +
        "</div>" +
      "</div>";

    if (data.components && data.components.length) {
      html +=
        '<div class="comp-section-title">Из чего состоит</div>' +
        '<div class="comp-structure">' +
          formulaHtml(data.decomposition) +
          (data.operator_label ? '<span class="comp-op">' + esc(data.operator_label) + "</span>" : "") +
        "</div>" +
        '<div class="comp-list">' +
          data.components.map((part) => componentCardHtml(part, data.radical)).join("") +
        "</div>" +
        (includeHint === false ? "" : '<p class="modal-note comp-hint">Нажмите на часть, чтобы узнать, из чего она состоит.</p>');
      if (data.unknown_parts > 0) {
        html += '<p class="modal-note">Часть состава в словаре не определена.</p>';
      }
    } else if (data.decomposition) {
      html +=
        '<div class="comp-section-title">Из чего состоит</div>' +
        '<div class="comp-structure">' + formulaHtml(data.decomposition) + "</div>" +
        '<p class="modal-note">Точный состав этого знака в словаре не определён.</p>';
    } else {
      html += '<p class="modal-text comp-atomic">Иероглиф не делится на части — это цельный знак.</p>';
    }
    return html;
  }

  function componentBodyHtml(data) {
    return compositionHtml(data, true);
  }

  function wordCardHtml(word, opts) {
    const options = opts || {};
    const label = options.label || "Слово в предложении";
    const showAll = options.allLink !== false;
    return (
      '<div class="comp-word-card">' +
        '<div class="comp-word-card-label">' + esc(label) + "</div>" +
        '<div class="comp-word-card-main">' +
          '<div class="comp-word-card-hanzi" lang="zh">' + esc(word.text) + "</div>" +
          '<div class="comp-word-card-info">' +
            (word.pinyin ? '<div class="comp-word-card-pinyin">' + esc(word.pinyin) + "</div>" : "") +
            '<div class="comp-word-card-meaning">' + meaningHtml(word.meaning) + "</div>" +
          "</div>" +
        "</div>" +
        (showAll
          ? '<button type="button" class="link-btn comp-word-all" id="comp-word-all">Состав всех иероглифов слова</button>'
          : "") +
      "</div>"
    );
  }

  function wordBodyHtml(items, word) {
    const hasComponents = items.some((item) => item.components && item.components.length);
    let html = word ? wordCardHtml(word, { label: "Слово", allLink: false }) : "";
    html += items.map((item, idx) =>
      '<section class="comp-word-item">' +
        '<div class="comp-word-label">Иероглиф ' + (idx + 1) + " из " + items.length + "</div>" +
        compositionHtml(item, false) +
      "</section>"
    ).join("");
    if (hasComponents) {
      html += '<p class="modal-note comp-hint">Нажмите на часть, чтобы узнать, из чего она состоит.</p>';
    }
    return html;
  }

  function contextBodyHtml(data, word) {
    if (!isWordText(word && word.text)) return componentBodyHtml(data);
    return (
      wordCardHtml(word, { label: "Слово в предложении", allLink: true }) +
      '<div class="comp-char-label">Иероглиф <b lang="zh">' + esc(data.char) + "</b></div>" +
      compositionHtml(data, true)
    );
  }

  function backLinkHtml() {
    if (stack.length <= 1) return "";
    const prev = stack[stack.length - 2];
    return '<button type="button" class="link-btn comp-back" id="comp-back">← Назад к «' + esc(prev.key) + "»</button>";
  }

  function isWordText(text) {
    return Array.from(String(text || "")).length > 1;
  }

  function normalizeWord(word) {
    if (!word) return null;
    return {
      text: String(word.text || ""),
      pinyin: String(word.pinyin || ""),
      meaning: String(word.meaning || ""),
    };
  }

  function stackEntryFromChar(ch, word) {
    const normalized = normalizeWord(word);
    if (normalized && isWordText(normalized.text)) {
      return { type: "context", key: ch, word: normalized };
    }
    return { type: "char", key: ch };
  }

  function sameEntry(a, b) {
    if (!a || !b || a.type !== b.type || a.key !== b.key) return false;
    if (a.type === "context") {
      return !!a.word && !!b.word &&
        a.word.text === b.word.text &&
        a.word.pinyin === b.word.pinyin &&
        a.word.meaning === b.word.meaning;
    }
    return true;
  }

  function fetchComposition(ch) {
    if (cache.has(ch)) return Promise.resolve(cache.get(ch));
    return HD.api("/api/components/" + encodeURIComponent(ch)).then((data) => {
      cache.set(ch, data);
      return data;
    });
  }

  function showError(message) {
    HD.mountModal(
      modalShell(
        backLinkHtml() +
        '<div class="comp-loading comp-error">' + esc(message || "Не удалось загрузить данные о составе.") + "</div>"
      )
    );
    bindModal();
  }

  function renderModal() {
    const entry = stack[stack.length - 1];
    if (!entry) {
      HD.closeModal();
      return;
    }
    const word = entry.word || null;
    let title = "Состав иероглифа";
    if (entry.type === "word") title = "Состав слова " + entry.key;
    else if (entry.type === "context" && isWordText(word && word.text)) title = "Слово " + word.text;
    const bodyFor = (data) => {
      if (entry.type === "word") return backLinkHtml() + wordBodyHtml(data, word);
      if (entry.type === "context" && isWordText(word && word.text)) return backLinkHtml() + contextBodyHtml(data, word);
      return backLinkHtml() + componentBodyHtml(data);
    };
    const cacheKey = entry.key;
    if (cache.has(cacheKey)) {
      HD.mountModal(modalShell(bodyFor(cache.get(cacheKey)), title));
      bindModal();
      return;
    }
    HD.mountModal(
      modalShell(
        backLinkHtml() +
        '<div class="comp-loading"><span class="spinner"></span><span>Загружаем состав…</span></div>',
        title
      )
    );
    bindModal();
    const wordView = entry.type === "word";
    const request = wordView
      ? Promise.all(Array.from(entry.key).map((part) => fetchComposition(part)))
      : fetchComposition(entry.key);
    request
      .then((data) => {
        cache.set(cacheKey, data);
        if (stack[stack.length - 1] !== entry || !componentsModalOpen()) return;
        HD.mountModal(modalShell(bodyFor(data), title));
        bindModal();
      })
      .catch((err) => {
        if (stack[stack.length - 1] !== entry || !componentsModalOpen()) return;
        showError(err && err.message ? err.message : "");
      });
  }

  function openWordComposition(wordText, word) {
    if (!wordText) return;
    if (!componentsModalOpen()) stack = [];
    const entry = { type: "word", key: wordText, word: normalizeWord(word) };
    if (!sameEntry(stack[stack.length - 1], entry)) stack.push(entry);
    renderModal();
  }

  function bindModal() {
    const back = document.getElementById("comp-back");
    if (back) {
      back.addEventListener("click", () => {
        if (stack.length > 1) {
          stack.pop();
          renderModal();
        }
      });
    }
    const all = document.getElementById("comp-word-all");
    if (all) {
      all.addEventListener("click", () => {
        const entry = stack[stack.length - 1];
        if (entry && entry.type === "context" && entry.word) {
          openWordComposition(entry.word.text, entry.word);
        }
      });
    }
  }

  function openComponents(ch, opts) {
    if (!ch) return;
    if (!componentsModalOpen()) stack = [];
    const entry = stackEntryFromChar(ch, opts && opts.word);
    if (!sameEntry(stack[stack.length - 1], entry)) stack.push(entry);
    renderModal();
  }

  // One delegated listener serves panels, cards, tables and nested modals.
  // Areas marked with data-hz-locked (the Anki front before unlocking) keep
  // their characters inert until the lock button removes the attribute.
  document.addEventListener("click", (event) => {
    const target = event.target && event.target.closest ? event.target.closest("[data-hz]") : null;
    if (!target || !target.dataset.hz) return;
    if (target.closest("[data-hz-locked]")) return;
    event.preventDefault();
    const wordText = target.dataset.word || "";
    const word = wordText
      ? { text: wordText, pinyin: target.dataset.wordPinyin || "", meaning: target.dataset.wordMeaning || "" }
      : null;
    openComponents(target.dataset.hz, { word });
  });

  Object.assign(HD, { hanziHtml, openComponents, isCjkChar: isCjk });
})();
