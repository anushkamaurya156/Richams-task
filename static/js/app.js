(function () {
  const VARIANT_CONFIG = {
    danger: {
      btnClass: "btn-danger",
      iconClass: "app-dialog-icon--danger",
      iconText: "!",
    },
    warning: {
      btnClass: "btn-warning",
      iconClass: "app-dialog-icon--warning",
      iconText: "!",
    },
    success: {
      btnClass: "btn-success",
      iconClass: "app-dialog-icon--success",
      iconText: "\u2713",
    },
    primary: {
      btnClass: "btn-primary",
      iconClass: "app-dialog-icon--primary",
      iconText: "i",
    },
    error: {
      btnClass: "btn-danger",
      iconClass: "app-dialog-icon--danger",
      iconText: "!",
    },
  };

  function getModalParts() {
    const modalEl = document.getElementById("app-confirm-modal");
    if (!modalEl || typeof bootstrap === "undefined") {
      return null;
    }
    return {
      modalEl,
      modal: bootstrap.Modal.getOrCreateInstance(modalEl),
      titleEl: document.getElementById("app-confirm-title"),
      messageEl: document.getElementById("app-confirm-message"),
      badgeEl: document.getElementById("app-confirm-badge"),
      cancelBtn: document.getElementById("app-confirm-cancel"),
      okBtn: document.getElementById("app-confirm-ok"),
    };
  }

  let pendingConfirmHandler = null;

  function openDialog({ title, message, variant, confirmLabel, cancelLabel, alertOnly, onConfirm }) {
    const parts = getModalParts();
    if (!parts) {
      if (onConfirm) {
        onConfirm();
      }
      return;
    }

    const cfg = VARIANT_CONFIG[variant] || VARIANT_CONFIG.primary;
    parts.titleEl.textContent = title || (alertOnly ? "Notice" : "Confirm action");
    parts.messageEl.textContent = message || "";

    parts.badgeEl.className = "app-dialog-icon " + cfg.iconClass;
    parts.badgeEl.textContent = cfg.iconText;

    parts.okBtn.className = "btn btn-sm " + cfg.btnClass;
    parts.okBtn.textContent = confirmLabel || (alertOnly ? "OK" : "Confirm");

    if (alertOnly) {
      parts.cancelBtn.classList.add("d-none");
    } else {
      parts.cancelBtn.classList.remove("d-none");
      parts.cancelBtn.textContent = cancelLabel || "Cancel";
    }

    pendingConfirmHandler = onConfirm || null;
    parts.modal.show();
  }

  document.addEventListener("DOMContentLoaded", function () {
    const parts = getModalParts();
    if (parts) {
      parts.okBtn.addEventListener("click", function () {
        const handler = pendingConfirmHandler;
        pendingConfirmHandler = null;
        parts.modal.hide();
        if (typeof handler === "function") {
          handler();
        }
      });

      parts.modalEl.addEventListener("hidden.bs.modal", function () {
        pendingConfirmHandler = null;
      });
    }
  });

  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.dataset.confirm) {
      return;
    }
    if (form.dataset.confirmed === "1") {
      delete form.dataset.confirmed;
      return;
    }

    event.preventDefault();
    openDialog({
      title: form.dataset.confirmTitle || "Confirm action",
      message: form.dataset.confirm,
      variant: form.dataset.confirmVariant || "primary",
      confirmLabel: form.dataset.confirmLabel || "Confirm",
      cancelLabel: "Cancel",
      alertOnly: false,
      onConfirm: function () {
        form.dataset.confirmed = "1";
        form.submit();
      },
    });
  });

  window.AppDialog = {
    confirm: function (options) {
      openDialog(Object.assign({ alertOnly: false }, options || {}));
    },
    alert: function (options) {
      openDialog(Object.assign({ alertOnly: true, confirmLabel: "OK" }, options || {}));
    },
  };
})();
