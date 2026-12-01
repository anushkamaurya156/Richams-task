document.addEventListener("DOMContentLoaded", function () {
  const form = document.getElementById("add-task-form");
  if (!form) {
    return;
  }

  const poRefUrl = form.dataset.poRefUrl;
  const taskNameUrl = form.dataset.taskNameUrl;
  const todayStr = form.dataset.today;

  function initLookupSelect(selector, lookupUrl) {
    const el = document.querySelector(selector);
    if (!el || typeof TomSelect === "undefined") {
      return;
    }
    new TomSelect(el, {
      maxItems: 1,
      create: true,
      createOnBlur: true,
      openOnFocus: true,
      preload: "focus",
      valueField: "value",
      labelField: "text",
      searchField: ["text"],
      load: function (query, callback) {
        const url = lookupUrl + "?q=" + encodeURIComponent(query || "");
        fetch(url, { headers: { Accept: "application/json" } })
          .then(function (resp) {
            if (!resp.ok) {
              throw new Error("Lookup request failed");
            }
            return resp.json();
          })
          .then(function (json) {
            callback(json.results || []);
          })
          .catch(function () {
            callback();
          });
      },
    });
  }

  function initPersonSelect(selector) {
    const el = document.querySelector(selector);
    if (!el || typeof TomSelect === "undefined") {
      return;
    }
    new TomSelect(el, {
      maxItems: 1,
      create: function (input) {
        const trimmed = (input || "").trim();
        if (!trimmed) {
          return false;
        }
        return {
          value: "manual:" + trimmed,
          text: trimmed,
        };
      },
    });
  }

  initLookupSelect("#id_po_ref", poRefUrl);
  initLookupSelect("#id_task_name", taskNameUrl);
  initPersonSelect("#id_assignee");
  initPersonSelect("#id_assigned_by");

  const startInput = document.getElementById("id_start_date");
  const endInput = document.getElementById("id_end_date");
  const durationDisplay = document.getElementById("duration-display");

  if (endInput && todayStr) {
    endInput.min = todayStr;
  }

  function parseIsoDateUtc(value) {
    if (!value) {
      return null;
    }
    const parts = value.split("-");
    if (parts.length !== 3) {
      return null;
    }
    const year = Number(parts[0]);
    const month = Number(parts[1]);
    const day = Number(parts[2]);
    if (!year || !month || !day) {
      return null;
    }
    return Date.UTC(year, month - 1, day);
  }

  function updateDuration() {
    if (!startInput || !endInput || !durationDisplay) {
      return;
    }
    const startUtc = parseIsoDateUtc(startInput.value);
    const endUtc = parseIsoDateUtc(endInput.value);
    if (startUtc !== null && endUtc !== null && endUtc >= startUtc) {
      const days = Math.round((endUtc - startUtc) / 86400000) + 1;
      durationDisplay.value = days + (days === 1 ? " day" : " days");
    } else {
      durationDisplay.value = "—";
    }
  }

  if (startInput) {
    startInput.addEventListener("input", updateDuration);
    startInput.addEventListener("change", updateDuration);
  }
  if (endInput) {
    endInput.addEventListener("input", updateDuration);
    endInput.addEventListener("change", updateDuration);
  }
  updateDuration();

  function bindCounter(textareaId, counterId) {
    const textarea = document.getElementById(textareaId);
    const counter = document.getElementById(counterId);
    if (!textarea || !counter) {
      return;
    }
    function updateCount() {
      counter.textContent = String(textarea.value.length);
    }
    textarea.addEventListener("input", updateCount);
    updateCount();
  }

  bindCounter("id_details", "details-counter");
  bindCounter("id_followup", "followup-counter");

  const cancelDupBtn = document.getElementById("cancel-duplicate-btn");
  const dupCard = document.getElementById("duplicate-warning-card");
  if (cancelDupBtn && dupCard) {
    cancelDupBtn.addEventListener("click", function () {
      dupCard.classList.add("d-none");
    });
  }
});
