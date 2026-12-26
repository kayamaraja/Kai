/* Pinyin helpers: tone marks, numeric-to-marked conversion, live tone input. */
(function () {
  "use strict";

  const TONE_MARKS = {
    1: { a: "ā", o: "ō", e: "ē", i: "ī", u: "ū", ü: "ǖ" },
    2: { a: "á", o: "ó", e: "é", i: "í", u: "ú", ü: "ǘ" },
    3: { a: "ǎ", o: "ǒ", e: "ě", i: "ǐ", u: "ǔ", ü: "ǚ" },
    4: { a: "à", o: "ò", e: "è", i: "ì", u: "ù", ü: "ǜ" },
  };

  const TONED_TO_BASE = {};
  Object.keys(TONE_MARKS).forEach((tone) => {
    const table = TONE_MARKS[tone];
    Object.keys(table).forEach((base) => {
      const marked = table[base];
      if (marked !== base) {
        TONED_TO_BASE[marked] = base;
        TONED_TO_BASE[marked.toUpperCase()] = base;
      }
    });
  });

  function stripToneMarks(text) {
    let out = "";
    for (const ch of String(text || "")) {
      out += TONED_TO_BASE[ch] || ch;
    }
    return out;
  }

  function normalizeBase(text) {
    return String(text || "")
      .replace(/u:/g, "ü")
      .replace(/U:/g, "Ü")
      .replace(/v/g, "ü")
      .replace(/V/g, "Ü");
  }

  function tonePosition(syllable) {
    const lower = syllable.toLowerCase();
    if (lower.indexOf("a") !== -1) return lower.indexOf("a");
    if (lower.indexOf("e") !== -1) return lower.indexOf("e");
    const ou = lower.indexOf("ou");
    if (ou !== -1) return ou;
    for (let i = lower.length - 1; i >= 0; i -= 1) {
      if ("aeiouü".indexOf(lower[i]) !== -1) return i;
    }
    return -1;
  }

  function applyTone(syllable, tone) {
    const base = normalizeBase(syllable);
    const t = Number(tone);
    if (!t || t === 5 || !TONE_MARKS[t]) return base;
    const pos = tonePosition(base);
    if (pos < 0) return base;
    const lower = base[pos].toLowerCase();
    const table = TONE_MARKS[t];
    if (!(lower in table)) return base;
    let marked = table[lower];
    if (base[pos] !== lower) marked = marked.toUpperCase();
    return base.slice(0, pos) + marked + base.slice(pos + 1);
  }

  // Toneless Hanyu Pinyin syllables: help find where the toned syllable starts
  // when continuous input merges neutral-tone syllables with the next one
  // (for example "zen3meyang4" or "mashi4").
  const PINYIN_SYLLABLES = new Set((
    "a ai an ang ao ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu " +
    "ca cai can cang cao ce cen ceng ci cong cou cu cuan cui cun cuo " +
    "cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo " +
    "da dai dan dang dao de dei den deng di dia dian diao die ding diu dong dou du duan dui dun duo " +
    "e ei en eng er fa fan fang fei fen feng fo fou fu " +
    "ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo " +
    "ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo " +
    "ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun " +
    "ka kai kan kang kao ke kei ken keng kong kou ku kua kuai kuan kuang kui kun kuo " +
    "la lai lan lang lao le lei leng li lia lian liang liao lie lin ling liu lo long lou lu luan lun luo lü lüe " +
    "ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu " +
    "na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu nuan nun nuo nü nüe " +
    "o ou pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu " +
    "qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun " +
    "ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo " +
    "sa sai san sang sao se sen seng si song sou su suan sui sun suo " +
    "sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo " +
    "ta tai tan tang tao te teng ti tian tiao tie ting tong tou tu tuan tui tun tuo " +
    "wa wai wan wang wei wen weng wo wu " +
    "xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun " +
    "ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun " +
    "za zai zan zang zao ze zei zen zeng zi zong zou zu zuan zui zun zuo " +
    "zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui zhun zhuo " +
    "m n ng hm hng"
  ).split(" "));

  function splitLastSyllable(raw) {
    const value = normalizeBase(String(raw || ""));
    const lower = value.toLowerCase();
    if (PINYIN_SYLLABLES.has(lower)) return ["", value];
    for (let idx = 1; idx < lower.length; idx += 1) {
      if (PINYIN_SYLLABLES.has(lower.slice(idx))) return [value.slice(0, idx), value.slice(idx)];
    }
    if (lower.length > 2 && lower.endsWith("r")) {
      const base = value.slice(0, -1);
      if (PINYIN_SYLLABLES.has(base.toLowerCase())) return ["", base + (value.endsWith("R") ? "R" : "r")];
      const split = splitLastSyllable(base);
      const last = split[1];
      if (PINYIN_SYLLABLES.has(last.toLowerCase())) {
        return [split[0], last + (value.endsWith("R") ? "R" : "r")];
      }
    }
    return ["", value];
  }

  // Apply a tone to the last syllable of a typed run (continuous input).
  function applyToneToRun(run, tone) {
    const clean = normalizeBase(stripToneMarks(String(run || "")));
    const split = splitLastSyllable(clean);
    if (split[0] && split[1]) return split[0] + applyTone(split[1], tone);
    return applyTone(clean, tone);
  }

  function numericToMarks(text) {
    let raw = String(text || "").normalize("NFC").trim();
    if (!raw) return "";
    raw = raw.replace(/u:/g, "ü").replace(/U:/g, "Ü");
    if (!/[0-5]/.test(raw)) {
      return normalizeBase(raw).replace(/ {2,}/g, " ").replace(/\s*'\s*/g, "'");
    }
    raw = raw.replace(/([A-Za-züÜ]+)([0-5])?/g, (match, syllable, digit) => {
      if (digit === undefined) return normalizeBase(syllable);
      return applyToneToRun(syllable, Number(digit));
    });
    return raw
      .replace(/v/g, "ü")
      .replace(/V/g, "Ü")
      .replace(/ {2,}/g, " ")
      .replace(/\s*'\s*/g, "'")
      .trim();
  }

  // Convert every raw tone digit left in the field (paste, drag-and-drop,
  // IME commit, autofill or a multi-character insertion) in one pass while
  // keeping the caret where the learner was typing.
  function convertDigits(input) {
    const before = input.value;
    if (!/[0-5]/.test(before)) return false;
    const converted = numericToMarks(before);
    if (converted === before) return false;
    const start = input.selectionStart == null ? before.length : input.selectionStart;
    input.value = converted;
    try {
      const caret = start >= before.length ? converted.length : Math.min(converted.length, start);
      input.setSelectionRange(caret, caret);
    } catch (_err) {
      /* ignore */
    }
    return true;
  }

  // Remove spaces and other whitespace while keeping the caret beside the same
  // character. Training pinyin fields use this so Space always reveals the answer.
  function stripWhitespace(input) {
    const before = input.value;
    if (!/\s/.test(before)) return false;
    const caret = input.selectionStart == null ? before.length : input.selectionStart;
    const cleaned = before.replace(/\s+/g, "");
    const removedBefore = (before.slice(0, caret).match(/\s/g) || []).length;
    const pos = Math.max(0, Math.min(cleaned.length, caret - removedBefore));
    input.value = cleaned;
    try {
      input.setSelectionRange(pos, pos);
    } catch (_err) {
      /* ignore */
    }
    return true;
  }

  /**
   * Attach live tone conversion to a text input:
   * typing vowel+digit (1–5, 0 = neutral) turns the syllable into tone marks.
   * Continuous input works with or without spaces: "yi1xia4" and "yīxià" are
   * both valid, and numeric strings inserted in one go are converted too.
   * With { blockSpaces: true } whitespace can never be entered (typing, paste,
   * drop or IME) and Space stays available for the training reveal shortcut.
   * Returns the bound input for convenience.
   */
  function attachToneInput(input, options) {
    if (!input || input.dataset.toneBound === "1") return input;
    const blockSpaces = !!(options && options.blockSpaces);
    input.dataset.toneBound = "1";

    if (blockSpaces) {
      input.addEventListener("keydown", (event) => {
        if (event.key === " " || event.key === "Spacebar" || event.code === "Space") {
          event.preventDefault();
        }
      });
    }

    input.addEventListener("beforeinput", (event) => {
      if (blockSpaces && event.inputType === "insertText" && /^\s+$/.test(event.data || "")) {
        event.preventDefault();
        return;
      }
      if (event.inputType !== "insertText" || !event.data || !/^[0-5]$/.test(event.data)) return;
      const value = input.value;
      const start = input.selectionStart == null ? value.length : input.selectionStart;
      const end = input.selectionEnd == null ? value.length : input.selectionEnd;
      if (start !== end) return;
      const before = value.slice(0, start);
      const match = before.match(/[A-Za-züÜ:]+$/);
      if (!match) return;
      const syllable = match[0];
      const plainSyllable = normalizeBase(syllable);
      if (!/[aeiouü]/i.test(plainSyllable)) return;
      event.preventDefault();
      const tone = event.data === "0" ? 5 : Number(event.data);
      const marked = applyToneToRun(syllable, tone);
      const insertStart = start - syllable.length;
      const nextValue = value.slice(0, insertStart) + marked + value.slice(end);
      input.value = nextValue;
      const caret = insertStart + marked.length;
      try {
        input.setSelectionRange(caret, caret);
      } catch (_err) {
        /* ignore */
      }
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });

    input.addEventListener("input", (event) => {
      if (blockSpaces) stripWhitespace(input);
      const type = (event && event.inputType) || "";
      if (type === "deleteContentBackward" || type === "deleteContentForward") return;
      convertDigits(input);
    });
    input.addEventListener("compositionend", () => {
      if (blockSpaces) stripWhitespace(input);
      convertDigits(input);
    });

    return input;
  }

  window.Pinyin = {
    TONE_MARKS,
    tonePosition,
    applyTone,
    numericToMarks,
    stripToneMarks,
    attachToneInput,
  };
})();
