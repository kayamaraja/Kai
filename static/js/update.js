/* In-app updates: check GitHub release, download with SHA-256 check, install. */
(function () {
  "use strict";

  const HD = window.HD;
  if (!HD) return;
  const { esc } = HD;

  let status = null;
  let pollTimer = null;
  let pollToken = 0;
  let overlay = null;
  let overlayVisible = false;
  let overlayNotice = "";
  let localError = "";
  let panelUnsub = null;
  let autoStarted = false;
  let actionBusy = false;
  const listeners = new Set();

  function currentPlatform(st) {
    return (st && st.platform) || "windows";
  }

  function platformName(st) {
    const p = currentPlatform(st);
    if (p === "android") return "Android";
    if (p === "windows") return "Windows";
    return p;
  }

  function formatBytes(value) {
    const num = Number(value) || 0;
    if (num < 1024) return num + " Б";
    const kb = num / 1024;
    if (kb < 1024) return (kb < 10 ? kb.toFixed(1).replace(".", ",") : String(Math.round(kb))) + " КБ";
    return (kb / 1024).toFixed(1).replace(".", ",") + " МБ";
  }

  function percentText(st) {
    const pct = Math.max(0, Math.min(100, Number(st && st.progress) || 0));
    return (pct >= 10 || pct === 0 ? Math.round(pct) : pct.toFixed(1).replace(".", ",")) + "%";
  }

  function isBusy(st) {
    const s = st && st.state;
    return s === "checking" || s === "downloading" || s === "installing";
  }

  function usingDeltaPatch(s) {
    const patchSize = Number(s && s.patch_size) || 0;
    if (!(s && s.patch_available && patchSize)) return false;
    const total = Number(s.total_bytes) || 0;
    return total === patchSize;
  }

  function isApplyingPatch(s) {
    if (!usingDeltaPatch(s)) return false;
    return (Number(s && s.progress) || 0) >= 90;
  }

  function deltaSizeNote(s) {
    const patchSize = Number(s && s.patch_size) || 0;
    const fullSize = Number(s && s.asset_size) || 0;
    const total = Number(s && s.total_bytes) || 0;
    const patch = !!(s && s.patch_available && patchSize);
    if (patch && (!total || total === patchSize || s.state !== "ready")) {
      return (
        "Загрузка по частям: ~" +
        formatBytes(patchSize) +
        (fullSize ? " вместо " + formatBytes(fullSize) : "")
      );
    }
    const actual = total || fullSize;
    if (actual) return "Размер: " + formatBytes(actual);
    return "";
  }

  function normalize(data) {
    return data && typeof data === "object" ? data : {};
  }

  function emit() {
    listeners.forEach((fn) => {
      try { fn(status); } catch (_err) { /* ignore listener errors */ }
    });
    renderOverlay();
  }

  function subscribe(fn) {
    listeners.add(fn);
    if (status) {
      try { fn(status); } catch (_err) { /* ignore */ }
    }
    return () => listeners.delete(fn);
  }

  function setStatus(next) {
    status = normalize(next);
    localError = "";
    emit();
    return status;
  }

  async function refresh() {
    try {
      return setStatus(await HD.api("/api/update/status"));
    } catch (_err) {
      return status;
    }
  }

  function stopPolling() {
    pollToken += 1;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    const token = pollToken;
    const tick = async () => {
      if (token !== pollToken) return;
      let st = null;
      try {
        st = await HD.api("/api/update/status");
      } catch (_err) {
        st = null;
      }
      if (token !== pollToken) return;
      if (st) {
        status = normalize(st);
        emit();
      }
      const state = status && status.state;
      if (state === "downloading" || state === "checking") {
        pollTimer = setTimeout(tick, 250);
        return;
      }
      pollTimer = null;
      if (state === "ready") {
        if (autoFlowActive) {
          autoFlowActive = false;
          try { await install(); } catch (err) { handleActionError(err); }
        }
      } else if (state === "error") {
        autoFlowActive = false;
      }
    };
    pollTimer = setTimeout(tick, 200);
  }

  let autoFlowActive = false;

  function handleActionError(err) {
    const server = err && err.data && err.data.status ? normalize(err.data.status) : null;
    if (server) status = server;
    localError = (err && err.message) || "Не удалось выполнить действие.";
    emit();
    HD.showToast(localError, "error");
  }

  async function check(options) {
    const opts = options || {};
    const previous = status;
    status = Object.assign({}, previous || {}, { state: "checking", error: "" });
    localError = "";
    emit();
    try {
      const res = await HD.api("/api/update/check", { method: "POST" });
      setStatus(res);
    } catch (err) {
      localError = (err && err.message) || "Не удалось проверить обновления.";
      status = Object.assign({}, previous || {}, { state: "error", error: localError, checked_at: 0 });
      emit();
      if (!opts.silent) HD.showToast(localError, "error");
    }
    return status;
  }

  async function download() {
    if (actionBusy) return status;
    actionBusy = true;
    try {
      const res = await HD.api("/api/update/download", { method: "POST" });
      status = normalize(res);
      localError = "";
      emit();
      startPolling();
    } catch (err) {
      handleActionError(err);
      if (status && status.state === "downloading") startPolling();
    } finally {
      actionBusy = false;
    }
    return status;
  }

  function waitForPywebviewApi(method, timeoutMs) {
    return new Promise((resolve) => {
      const deadline = Date.now() + (timeoutMs || 3000);
      const probe = () => {
        const api = window.pywebview && window.pywebview.api;
        if (api && typeof api[method] === "function") {
          resolve(api);
          return true;
        }
        return false;
      };
      if (probe()) return;
      const timer = setInterval(() => {
        if (probe() || Date.now() > deadline) {
          clearInterval(timer);
          resolve(window.pywebview && window.pywebview.api ? window.pywebview.api : null);
        }
      }, 100);
    });
  }

  async function invokeAndroidInstall(apkName) {
    const bridge = window.KaiAndroid;
    if (!bridge || typeof bridge.installApk !== "function") {
      localError = "Установщик Android недоступен в этой версии приложения.";
      emit();
      return false;
    }
    try {
      bridge.installApk(String(apkName || ""));
      return true;
    } catch (_err) {
      localError = "Не удалось открыть установщик Android.";
      emit();
      return false;
    }
  }

  async function quitForWindowsUpdate() {
    const api = await waitForPywebviewApi("quit_for_update", 4000);
    if (api && typeof api.quit_for_update === "function") {
      try {
        await api.quit_for_update();
        return true;
      } catch (_err) { /* fall through */ }
    }
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.quit_for_update === "function") {
      return true;
    }
    overlayNotice = "Закройте окно Kai вручную — обновление установится сразу после выхода и Kai запустится заново.";
    emit();
    return false;
  }

  async function install() {
    if (actionBusy) return status;
    actionBusy = true;
    try {
      let res;
      try {
        res = await HD.api("/api/update/install", { method: "POST" });
      } catch (err) {
        handleActionError(err);
        return status;
      }
      status = normalize(res);
      localError = "";
      overlayNotice = "";
      emit();
      if (status.platform === "android" && status.android_install) {
        await invokeAndroidInstall(status.apk_name);
        overlayNotice = "Подтвердите установку в открывшемся окне Android. После установки Kai запустится заново.";
        emit();
      } else if (status.restart_required) {
        overlayNotice = "Kai закроется и запустится уже в новой версии…";
        emit();
        await quitForWindowsUpdate();
      }
      return status;
    } finally {
      actionBusy = false;
    }
  }

  function openRelease(url) {
    if (!url) return;
    const api = window.pywebview && window.pywebview.api;
    if (api && typeof api.open_external === "function") {
      try { api.open_external(String(url)); return; } catch (_err) { /* ignore */ }
    }
    const bridge = window.KaiAndroid;
    if (bridge && typeof bridge.openUrl === "function") {
      try { bridge.openUrl(String(url)); return; } catch (_err) { /* ignore */ }
    }
    window.open(String(url), "_blank", "noopener");
  }

  /* ------------------------------------------------------------- settings panel */

  function panelStatus(st) {
    const s = st || {};
    const state = s.state || "idle";
    const latest = s.latest_version || "";
    if (state === "checking") return "Проверяем обновления…";
    if (state === "downloading") {
      if (isApplyingPatch(s)) return "Применяем обновление Kai " + latest + "… " + percentText(s);
      return "Скачиваем Kai " + latest + (usingDeltaPatch(s) ? " по частям" : "") + "… " + percentText(s);
    }
    if (state === "ready") return "Kai " + latest + " скачан и проверен (SHA-256).";
    if (state === "installing") {
      if (s.android_install) return "Передаём Kai " + latest + " установщику Android…";
      return "Устанавливаем Kai " + latest + " и перезапускаем приложение…";
    }
    if (state === "available") {
      const date = s.published_at ? " · " + String(s.published_at).slice(0, 10) : "";
      return "Доступна новая версия Kai " + latest + date + ".";
    }
    if (state === "up_to_date") {
      return "У вас последняя версия Kai" + (latest ? " (" + latest + ")" : "") + ".";
    }
    if (state === "error") return "Не удалось проверить обновления.";
    return "Нажмите «Проверить обновления», чтобы узнать о новой версии.";
  }

  function panelActionsHtml(st) {
    const s = st || {};
    const state = s.state || "idle";
    const parts = [];
    if (state === "available") {
      const sizeNote = deltaSizeNote(s);
      if (sizeNote) {
        parts.push('<span class="update-meta">' + esc(sizeNote) + "</span>");
      }
      if (s.can_install) {
        parts.push('<button type="button" class="btn btn-primary btn-sm" data-update-action="download">Скачать обновление</button>');
      } else {
        parts.push('<a class="btn btn-primary btn-sm" href="' + esc(s.release_url || "#") + '" target="_blank" rel="noopener" data-update-action="release">Открыть релиз на GitHub</a>');
      }
      if (s.release_url && s.can_install) {
        parts.push('<a class="btn btn-ghost btn-sm" href="' + esc(s.release_url) + '" target="_blank" rel="noopener" data-update-action="release">Что нового</a>');
      }
    } else if (state === "ready") {
      const sizeNote = deltaSizeNote(s);
      if (sizeNote) {
        parts.push('<span class="update-meta">' + esc(sizeNote) + "</span>");
      }
      const label = s.platform === "android" ? "Установить обновление" : "Установить и перезапустить";
      parts.push('<button type="button" class="btn btn-primary btn-sm" data-update-action="install">' + label + "</button>");
      if (s.release_url) {
        parts.push('<a class="btn btn-ghost btn-sm" href="' + esc(s.release_url) + '" target="_blank" rel="noopener" data-update-action="release">Что нового</a>');
      }
    } else if (state === "installing") {
      if (s.platform === "android" && s.android_install) {
        parts.push('<button type="button" class="btn btn-primary btn-sm" data-update-action="install">Открыть установщик ещё раз</button>');
      }
      parts.push('<span class="update-meta">' + esc(s.platform === "android" ? "Ожидайте завершения установки в Android." : "Приложение перезапустится автоматически.") + "</span>");
    } else if (state === "error") {
      parts.push('<button type="button" class="btn btn-secondary btn-sm" data-update-action="check">Повторить</button>');
    }
    return parts.join("");
  }

  function renderPanel(root, st) {
    if (!root) return;
    if (!document.body.contains(root)) {
      if (panelUnsub) {
        panelUnsub();
        panelUnsub = null;
      }
      return;
    }
    const s = st || {};
    const state = s.state || "idle";
    const versionEl = root.querySelector("#update-current");
    if (versionEl) versionEl.textContent = s.current_version || "";
    const platformEl = root.querySelector("#update-platform");
    if (platformEl) platformEl.textContent = platformName(s);
    const statusEl = root.querySelector("#update-status");
    if (statusEl) statusEl.textContent = panelStatus(s);
    const progress = root.querySelector("#update-progress");
    const bar = root.querySelector("#update-progress-bar");
    const showProgress = state === "downloading" || state === "ready" || state === "installing";
    if (progress) progress.hidden = !showProgress;
    if (bar) {
      const pct = state === "ready" || state === "installing" ? 100 : Math.max(0, Math.min(100, Number(s.progress) || 0));
      bar.style.width = pct + "%";
    }
    const progressLabel = root.querySelector("#update-progress-text");
    if (progressLabel) {
      progressLabel.hidden = state !== "downloading";
      if (state === "downloading") {
        const done = Number(s.downloaded_bytes) || 0;
        const total = Number(s.total_bytes) || Number(s.asset_size) || 0;
        if (isApplyingPatch(s)) {
          progressLabel.textContent = "Применяем обновление… " + percentText(s);
        } else {
          progressLabel.textContent = total
            ? percentText(s) + " · " + formatBytes(done) + " из " + formatBytes(total)
            : percentText(s);
        }
      }
    }
    const message = root.querySelector("#update-message");
    if (message) {
      const text = localError || (state === "error" ? s.error || "" : "") ||
        (state === "available" && s.auto_blocked
          ? "Автообновление приостановлено: предыдущая попытка установки не завершилась. Установите обновление вручную или повторите позже."
          : "") ||
        (state === "available" && !s.can_install
          ? "Автоматическая установка доступна в приложении для Windows и Android. Здесь можно скачать новую версию со страницы релиза."
          : "");
      if (!text) {
        message.hidden = true;
        message.textContent = "";
        message.className = "data-message";
      } else {
        const kind = localError || state === "error" ? "is-error" : state === "available" && s.auto_blocked ? "is-warn" : "is-ok";
        message.textContent = text;
        message.className = "data-message " + kind;
        message.hidden = false;
      }
    }
    const actions = root.querySelector("#update-actions");
    if (actions) actions.innerHTML = panelActionsHtml(s);
    const checkBtn = root.querySelector("#update-check-btn");
    if (checkBtn) {
      checkBtn.disabled = isBusy(s);
      checkBtn.textContent = state === "checking" ? "Проверяем…" : state === "downloading" ? "Скачиваем…" : state === "installing" ? "Устанавливаем…" : "Проверить обновления";
    }
  }

  function attachPanel() {
    const root = document.getElementById("update-panel");
    if (!root) return;
    if (panelUnsub) {
      panelUnsub();
      panelUnsub = null;
    }
    root.addEventListener("click", (event) => {
      const target = event.target && event.target.closest ? event.target.closest("[data-update-action]") : null;
      if (!target) return;
      const action = target.getAttribute("data-update-action");
      if (action === "release") {
        const href = target.getAttribute("href");
        if (href) {
          const hasBridge =
            (window.pywebview && window.pywebview.api && typeof window.pywebview.api.open_external === "function") ||
            (window.KaiAndroid && typeof window.KaiAndroid.openUrl === "function");
          if (hasBridge) {
            event.preventDefault();
            openRelease(href);
          }
        }
        return;
      }
      event.preventDefault();
      if (action === "check") check();
      else if (action === "download") download();
      else if (action === "install") install();
    });
    const checkBtn = root.querySelector("#update-check-btn");
    if (checkBtn) {
      checkBtn.addEventListener("click", () => {
        if (!checkBtn.disabled) check();
      });
    }
    panelUnsub = subscribe((st) => renderPanel(root, st));
  }

  /* ------------------------------------------------------------- overlay */

  function ensureOverlay() {
    if (overlay && document.body.contains(overlay)) return overlay;
    overlay = document.createElement("div");
    overlay.id = "update-overlay";
    overlay.className = "update-overlay";
    overlay.hidden = true;
    overlay.innerHTML =
      '<div class="update-overlay-card" role="dialog" aria-modal="true" aria-labelledby="update-overlay-title">' +
        '<div class="update-overlay-mark" aria-hidden="true">' +
          '<svg viewBox="0 0 24 24"><path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 19h16"/></svg>' +
        "</div>" +
        '<h2 id="update-overlay-title">Обновление Kai</h2>' +
        '<p class="update-overlay-text" id="update-overlay-text"></p>' +
        '<div class="update-progress" id="update-overlay-progress-wrap"><div class="update-progress-bar" id="update-overlay-progress"></div></div>' +
        '<div class="update-progress-meta" id="update-overlay-meta"></div>' +
        '<div class="data-message" id="update-overlay-message" role="alert" hidden></div>' +
        '<div class="update-overlay-actions" id="update-overlay-actions"></div>' +
      "</div>";
    overlay.addEventListener("click", (event) => {
      const target = event.target && event.target.closest ? event.target.closest("[data-update-overlay]") : null;
      if (!target) return;
      const action = target.getAttribute("data-update-overlay");
      if (action === "close") {
        showOverlay(false);
      } else if (action === "retry") {
        overlayNotice = "";
        if (status && status.asset_url && status.state !== "error") {
          download().then(() => { if (status && status.ready) return install(); });
        } else {
          check().then(() => {
            if (status && status.update_available && status.can_install && !status.auto_blocked) {
              return download();
            }
            return null;
          });
        }
      } else if (action === "install") {
        install();
      }
    });
    document.body.appendChild(overlay);
    return overlay;
  }

  function showOverlay(visible) {
    ensureOverlay();
    overlayVisible = !!visible;
    overlay.hidden = !overlayVisible;
    renderOverlay();
  }

  function renderOverlay() {
    if (!overlay || !overlayVisible) return;
    const s = status || {};
    const state = s.state || "idle";
    const title = overlay.querySelector("#update-overlay-title");
    const text = overlay.querySelector("#update-overlay-text");
    const progressWrap = overlay.querySelector("#update-overlay-progress-wrap");
    const bar = overlay.querySelector("#update-overlay-progress");
    const meta = overlay.querySelector("#update-overlay-meta");
    const message = overlay.querySelector("#update-overlay-message");
    const actions = overlay.querySelector("#update-overlay-actions");
    if (title) title.textContent = state === "error" ? "Не удалось обновить Kai" : "Обновление Kai " + (s.latest_version || "");
    if (text) {
      if (state === "checking") text.textContent = "Проверяем наличие новой версии…";
      else if (state === "available" || state === "downloading") {
        if (state === "downloading" && isApplyingPatch(s)) {
          text.textContent = overlayNotice || ("Применяем обновление " + (s.latest_version || "") + "…");
        } else if (s.patch_available && s.patch_size) {
          text.textContent = overlayNotice || ("Скачиваем обновление " + (s.latest_version || "") + " по частям (только изменения)…");
        } else {
          text.textContent = overlayNotice || ("Скачиваем обновление " + (s.latest_version || "") + " из GitHub…");
        }
      } else if (state === "ready") text.textContent = overlayNotice || ("Kai " + (s.latest_version || "") + " скачан и проверен. Устанавливаем…");
      else if (state === "installing") {
        text.textContent = overlayNotice || (s.platform === "android"
          ? "Открылся установщик Android. Подтвердите установку."
          : "Kai закроется и запустится уже в новой версии…");
      } else if (state === "error") text.textContent = localError || s.error || "Не удалось скачать обновление.";
      else text.textContent = overlayNotice || "Подготовка обновления…";
    }
    const downloading = state === "downloading" || state === "checking";
    if (progressWrap) progressWrap.hidden = !(downloading || state === "ready" || state === "installing");
    if (bar) {
      const pct = state === "ready" || state === "installing" ? 100 : state === "checking" ? 0 : Math.max(0, Math.min(100, Number(s.progress) || 0));
      bar.style.width = pct + "%";
    }
    if (meta) {
      if (state === "downloading") {
        const done = Number(s.downloaded_bytes) || 0;
        const total = Number(s.total_bytes) || Number(s.asset_size) || 0;
        if (isApplyingPatch(s)) {
          meta.textContent = "Применяем обновление… " + percentText(s);
        } else {
          meta.textContent = total
            ? percentText(s) + " · " + formatBytes(done) + " из " + formatBytes(total)
            : percentText(s);
        }
        meta.hidden = false;
      } else {
        meta.textContent = "";
        meta.hidden = true;
      }
    }
    const errText = state === "error" ? (localError || s.error || "Не удалось скачать обновление.") : "";
    if (message) {
      message.hidden = !errText;
      message.textContent = errText;
      message.className = "data-message is-error";
    }
    if (actions) {
      const buttons = [];
      if (state === "error") {
        buttons.push('<button type="button" class="btn btn-primary btn-sm" data-update-overlay="retry">Повторить</button>');
        buttons.push('<button type="button" class="btn btn-ghost btn-sm" data-update-overlay="close">Закрыть</button>');
      } else if (state === "installing" || state === "ready") {
        if (s.can_install && state === "ready") {
          buttons.push('<button type="button" class="btn btn-primary btn-sm" data-update-overlay="install">Установить</button>');
        }
        if (state === "installing" && s.platform === "android" && s.android_install) {
          buttons.push('<button type="button" class="btn btn-primary btn-sm" data-update-overlay="install">Открыть установщик ещё раз</button>');
        }
        if (state === "installing" && (overlayNotice || s.platform === "android")) {
          buttons.push('<button type="button" class="btn btn-ghost btn-sm" data-update-overlay="close">Закрыть</button>');
        }
      } else {
        buttons.push('<button type="button" class="btn btn-ghost btn-sm" data-update-overlay="close">Свернуть</button>');
      }
      actions.innerHTML = buttons.join("");
    }
  }

  /* ------------------------------------------------------------- startup */

  async function autoRun() {
    if (autoStarted) return;
    autoStarted = true;
    let settings = HD.state && HD.state.settings;
    if (!settings || typeof settings.auto_update !== "boolean") {
      try {
        settings = await HD.api("/api/settings");
        if (!HD.state) HD.state = {};
        HD.state.settings = settings;
      } catch (_err) {
        settings = null;
      }
    }
    if (!settings || settings.auto_update !== true) {
      await refresh();
      return;
    }
    await refresh();
    await check({ silent: true });
    if (!status || !status.update_available) return;
    if (!status.can_install) {
      HD.showToast("Доступна новая версия Kai " + status.latest_version + ". Скачать её можно со страницы релиза.", "ok");
      return;
    }
    if (status.auto_blocked) {
      HD.showToast("Автообновление отложено: предыдущая попытка установки не завершилась.", "error");
      return;
    }
    autoFlowActive = true;
    showOverlay(true);
    await download();
  }

  function boot() {
    refresh().then(() => autoRun());
  }

  HD.update = {
    boot,
    refresh,
    check,
    download,
    install,
    status: () => status,
    subscribe,
    attachPanel,
    showOverlay,
    openRelease,
  };
})();
