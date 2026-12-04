document.addEventListener("DOMContentLoaded", () => {
  if (typeof TomSelect !== "undefined") {
    document.querySelectorAll("select.js-person-filter").forEach((el) => {
      if (el.tomselect) {
        return;
      }
      new TomSelect(el, {
        create: false,
        allowEmptyOption: true,
        maxItems: 1,
      });
    });
  }

  const resetBtn = document.getElementById("reset-filters-btn");
  const filterForm = document.getElementById("filter-form");
  if (resetBtn && filterForm) {
    resetBtn.addEventListener("click", (event) => {
      event.preventDefault();

      filterForm.querySelectorAll('input[type="date"]').forEach((input) => {
        input.value = "";
      });

      filterForm.querySelectorAll("select").forEach((select) => {
        if (select.tomselect) {
          select.tomselect.setValue("all", true);
        }
        select.value = "all";
      });

      const searchInput = document.getElementById("search-input");
      if (searchInput) {
        searchInput.value = "";
      }

      const sortInput = document.getElementById("sort-input");
      if (sortInput) {
        sortInput.value = "end_date";
      }
      const dirInput = document.getElementById("dir-input");
      if (dirInput) {
        dirInput.value = "asc";
      }

      const awaitingInput = filterForm.querySelector('input[name="awaiting"]');
      if (awaitingInput) {
        awaitingInput.remove();
      }

      if (typeof htmx !== "undefined") {
        htmx.trigger(filterForm, "submit");
      } else {
        filterForm.submit();
      }
    });
  }

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    const toggleBtn = target.closest(".js-toggle-edit-action");
    if (!toggleBtn) {
      return;
    }
    const targetId = toggleBtn.getAttribute("data-target-id");
    if (!targetId) {
      return;
    }
    const formEl = document.getElementById(targetId);
    if (formEl) {
      formEl.classList.toggle("d-none");
    }
  });

  document.addEventListener("htmx:afterSwap", (event) => {
    const target = event.detail && event.detail.target;
    if (!target || target.id !== "action-log-modal-content") {
      return;
    }
    const feed = document.getElementById("action-log-feed");
    if (feed) {
      feed.scrollTop = feed.scrollHeight;
    }
    const msgInput = document.getElementById("action-log-message-input");
    if (msgInput) {
      msgInput.focus();
    }
  });
});
