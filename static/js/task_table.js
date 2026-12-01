document.addEventListener("DOMContentLoaded", () => {
  if (typeof TomSelect === "undefined") {
    return;
  }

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
});
