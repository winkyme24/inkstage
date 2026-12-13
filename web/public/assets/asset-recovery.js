(() => {
  let missingAsset = false;

  function showNotice() {
    const language = document.getElementById("root")?.hasChildNodes()
      ? document.documentElement.lang
      : navigator.language;
    const locale = language.toLowerCase().startsWith("zh") ? "zh-CN" : "en";
    const notice = document.querySelector(
      `[data-asset-recovery][lang="${locale}"]`,
    );
    if (notice) notice.hidden = false;
  }

  function localAsset(source) {
    if (!source) return;
    const url = new URL(source, location.href);
    if (url.origin === location.origin && url.pathname.startsWith("/assets/")) {
      return url;
    }
  }

  function reportMissingAsset() {
    if (missingAsset) return;
    missingAsset = true;
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", showNotice, { once: true });
    } else {
      showNotice();
    }
  }

  async function checkAsset(source) {
    const url = localAsset(source);
    if (missingAsset || !url) return;
    try {
      const response = await fetch(url, {
        method: "HEAD",
        cache: "no-store",
        redirect: "error",
      });
      if (response.status === 404) reportMissingAsset();
    } catch {
      // A connection failure is separate from an asset removed by an update.
    }
  }

  if (window.PerformanceObserver?.supportedEntryTypes.includes("resource")) {
    new PerformanceObserver((list) => {
      if (
        list
          .getEntries()
          .some(
            (entry) => entry.responseStatus === 404 && localAsset(entry.name),
          )
      ) {
        reportMissingAsset();
      }
    }).observe({ type: "resource", buffered: true });
  }

  window.addEventListener(
    "error",
    (event) => {
      const target = event.target;
      if (target instanceof HTMLScriptElement) {
        void checkAsset(target.src);
      } else if (target instanceof HTMLImageElement) {
        void checkAsset(target.currentSrc || target.src);
      } else if (target instanceof HTMLLinkElement) {
        void checkAsset(target.href);
      }
    },
    true,
  );

  window.addEventListener("vite:preloadError", (event) => {
    const source = event.payload?.message?.match(/https?:\/\/[^\s)]+/u)?.[0];
    void checkAsset(source);
  });

  document.addEventListener("click", (event) => {
    if (
      !(event.target instanceof HTMLButtonElement) ||
      !event.target.hasAttribute("data-asset-reload")
    )
      return;
    // Draft editors can veto a reload until they have saved their text locally.
    const beforeReload = new Event("inkstage:before-asset-reload", {
      cancelable: true,
    });
    if (window.dispatchEvent(beforeReload)) {
      location.reload();
    } else {
      const blocked = event.target.parentElement?.querySelector(
        "[data-asset-reload-blocked]",
      );
      if (blocked) blocked.hidden = false;
    }
  });
})();
