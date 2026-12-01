(function () {
  "use strict";

  const DISMISS_STORAGE_KEY = "richams_pwa_install_dismissed_at";
  const DISMISS_TTL_MS = 14 * 24 * 60 * 60 * 1000;
  const SW_URL = "/sw.js";

  let deferredPrompt = null;
  let showPromptCallback = null;
  let hidePromptCallback = null;

  /**
   * Return true if the app is currently running in standalone display mode.
   * @returns {boolean}
   */
  function isStandalone() {
    return (
      window.matchMedia("(display-mode: standalone)").matches ||
      window.navigator.standalone === true
    );
  }

  /**
   * Return true if the user is on iOS Safari (where beforeinstallprompt is unavailable).
   * @returns {boolean}
   */
  function isIosSafari() {
    const ua = window.navigator.userAgent || "";
    const isIos = /iPhone|iPad|iPod/i.test(ua);
    const isWebkit = /WebKit/i.test(ua);
    const isOtherBrowser = /CriOS|FxiOS|EdgiOS|OPiOS/i.test(ua);
    return isIos && isWebkit && !isOtherBrowser;
  }

  /**
   * Check whether the install banner was dismissed within the last 14 days.
   * @returns {boolean}
   */
  function isDismissedRecently() {
    try {
      const raw = window.localStorage.getItem(DISMISS_STORAGE_KEY);
      if (!raw) {
        return false;
      }
      const timestamp = Number(raw);
      if (!Number.isFinite(timestamp)) {
        return false;
      }
      return Date.now() - timestamp < DISMISS_TTL_MS;
    } catch {
      return false;
    }
  }

  /**
   * Record the current timestamp as the dismissal time in localStorage.
   */
  function recordDismissal() {
    try {
      window.localStorage.setItem(DISMISS_STORAGE_KEY, String(Date.now()));
    } catch {
      // Ignore storage errors in restricted browsing modes.
    }
  }

  /**
   * Register the root-scoped service worker after window load.
   */
  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) {
      return;
    }
    window.addEventListener("load", () => {
      navigator.serviceWorker.register(SW_URL, { scope: "/" }).catch(() => {
        // Registration failure should not disrupt app usage.
      });
    });
  }

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    if (isStandalone() || isDismissedRecently()) {
      return;
    }
    deferredPrompt = event;
    if (typeof showPromptCallback === "function") {
      showPromptCallback();
    }
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    if (typeof hidePromptCallback === "function") {
      hidePromptCallback();
    }
  });

  /**
   * Initialize the install prompt banner and iOS Safari fallback hint.
   */
  function initInstallBanner() {
    const banner = document.getElementById("pwa-install-banner");
    const installBtn = document.getElementById("pwa-install-btn");
    const dismissBtn = document.getElementById("pwa-install-dismiss");
    const descEl = document.getElementById("pwa-install-desc");
    const iosHintEl = document.getElementById("pwa-ios-hint");

    if (!banner || !installBtn || !dismissBtn) {
      return;
    }

    if (isStandalone() || isDismissedRecently()) {
      banner.hidden = true;
      return;
    }

    const hideBanner = () => {
      banner.hidden = true;
      installBtn.hidden = true;
      if (iosHintEl) {
        iosHintEl.hidden = true;
      }
    };

    const showInstallBanner = () => {
      if (isStandalone() || isDismissedRecently()) {
        return;
      }
      if (descEl) {
        descEl.hidden = false;
      }
      if (iosHintEl) {
        iosHintEl.hidden = true;
      }
      installBtn.hidden = false;
      banner.hidden = false;
    };

    showPromptCallback = showInstallBanner;
    hidePromptCallback = hideBanner;

    dismissBtn.addEventListener("click", () => {
      recordDismissal();
      hideBanner();
    });

    installBtn.addEventListener("click", () => {
      if (!deferredPrompt) {
        return;
      }
      deferredPrompt.prompt();
      deferredPrompt.userChoice
        .then((choice) => {
          if (choice && choice.outcome === "accepted") {
            hideBanner();
          }
        })
        .catch(() => {
          hideBanner();
        })
        .finally(() => {
          deferredPrompt = null;
        });
    });

    if (deferredPrompt) {
      showInstallBanner();
      return;
    }

    if (isIosSafari() && iosHintEl) {
      if (descEl) {
        descEl.hidden = true;
      }
      installBtn.hidden = true;
      iosHintEl.hidden = false;
      banner.hidden = false;
    }
  }

  registerServiceWorker();
  document.addEventListener("DOMContentLoaded", initInstallBanner);
})();
