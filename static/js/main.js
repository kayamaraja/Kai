/* Entry point: boot the single-page app once all scripts are loaded. */
(function () {
  "use strict";
  if (!window.HD || typeof window.HD.boot !== "function") {
    console.error("Kai: core script did not load");
    return;
  }
  window.HD.boot();
})();
