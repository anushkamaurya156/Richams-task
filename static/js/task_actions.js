document.addEventListener("DOMContentLoaded", function () {
  ["request-modal", "reject-modal"].forEach(function (modalId) {
    const modalEl = document.getElementById(modalId);
    if (!modalEl) {
      return;
    }

    const form = modalEl.querySelector("form");
    const taskNameEl = modalEl.querySelector(".js-modal-task-name");
    const textarea = modalEl.querySelector("textarea");
    const counter = modalEl.querySelector(".js-char-count");

    if (textarea && counter) {
      textarea.addEventListener("input", function () {
        counter.textContent = String(textarea.value.length);
      });
    }

    modalEl.addEventListener("show.bs.modal", function (event) {
      const trigger = event.relatedTarget;
      if (!trigger) {
        return;
      }
      if (form && trigger.dataset.actionUrl) {
        form.setAttribute("action", trigger.dataset.actionUrl);
      }
      if (taskNameEl) {
        taskNameEl.textContent = trigger.dataset.taskName || "";
      }
      if (textarea) {
        textarea.value = "";
      }
      if (counter) {
        counter.textContent = "0";
      }
    });

    if (modalId === "reject-modal" && form && textarea) {
      form.addEventListener("submit", function (event) {
        const reason = textarea.value.trim();
        if (!reason) {
          event.preventDefault();
          if (window.AppDialog) {
            window.AppDialog.alert({
              title: "Rejection reason required",
              message: "Please enter a rejection reason before rejecting this completion request.",
              variant: "warning",
            });
          }
          textarea.focus();
        }
      });
    }
  });
});
