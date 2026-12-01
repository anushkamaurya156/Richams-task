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
});
