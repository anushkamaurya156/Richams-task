(function () {
  "use strict";

  const STORAGE_PREFIX = "richams_collapsible:";
  const COLLAPSED_VALUE = "collapsed";
  const EXPANDED_VALUE = "expanded";

  /**
   * Read the persisted state ("collapsed" or "expanded") for a given key.
   * @param {string} key
   * @returns {boolean} True if persisted as collapsed, false otherwise.
   */
  function readCollapsedState(key) {
    if (!key) {
      return false;
    }
    try {
      return window.localStorage.getItem(STORAGE_PREFIX + key) === COLLAPSED_VALUE;
    } catch {
      return false;
    }
  }

  /**
   * Persist the collapsed/expanded state for a given key in localStorage.
   * @param {string} key
   * @param {boolean} isCollapsed
   */
  function writeCollapsedState(key, isCollapsed) {
    if (!key) {
      return;
    }
    try {
      window.localStorage.setItem(
        STORAGE_PREFIX + key,
        isCollapsed ? COLLAPSED_VALUE : EXPANDED_VALUE
      );
    } catch {
      // Ignore storage errors in restricted browsing modes.
    }
  }

  /**
   * Apply collapsed/expanded state to a single collapsible container.
   * @param {HTMLElement} container
   * @param {boolean} isCollapsed
   * @param {boolean} animate
   */
  function applyState(container, isCollapsed, animate) {
    const toggle = container.querySelector("[data-collapsible-toggle]");
    const panel = container.querySelector("[data-collapsible-panel]");
    if (!toggle || !panel) {
      return;
    }

    if (!animate) {
      container.setAttribute("data-collapsible-no-animate", "true");
    }

    toggle.setAttribute("aria-expanded", String(!isCollapsed));
    panel.setAttribute("data-collapsed", String(isCollapsed));

    if (!animate) {
      // Force layout before re-enabling transitions so initial hydration never flashes.
      void panel.offsetHeight;
      container.removeAttribute("data-collapsible-no-animate");
    }
  }

  /**
   * Hydrate all [data-collapsible] sections from persisted localStorage state.
   */
  function initCollapsibles() {
    document.querySelectorAll("[data-collapsible]").forEach((container) => {
      const key = container.getAttribute("data-collapsible-key") || "";
      const isCollapsed = readCollapsedState(key);
      applyState(container, isCollapsed, false);
    });
  }

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    const toggle = target.closest("[data-collapsible-toggle]");
    if (!toggle) {
      return;
    }
    const container = toggle.closest("[data-collapsible]");
    if (!container) {
      return;
    }

    const currentlyExpanded = toggle.getAttribute("aria-expanded") !== "false";
    const nextCollapsed = currentlyExpanded;
    const key = container.getAttribute("data-collapsible-key") || "";

    applyState(container, nextCollapsed, true);
    writeCollapsedState(key, nextCollapsed);
  });

  document.addEventListener("DOMContentLoaded", initCollapsibles);
  document.addEventListener("htmx:afterSettle", initCollapsibles);
})();
