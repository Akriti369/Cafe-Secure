/* Reservation slot picker */

(function () {
  "use strict";

  const dateInput = document.getElementById("id_reservation_date");
  const guestInput = document.getElementById("id_guest_count");
  const zoneInput = document.getElementById("id_seating_preference");
  const slotContainer = document.getElementById("slot-picker-grid");
  const slotHidden = document.getElementById("id_time_slot");

  if (!dateInput || !guestInput || !slotContainer || !slotHidden) return;

  function renderSlots(slots) {
    while (slotContainer.firstChild) {
      slotContainer.removeChild(slotContainer.firstChild);
    }
    if (!slots || slots.length === 0) {
      const msg = document.createElement("p");
      msg.textContent = "No slots remaining for this date.";
      slotContainer.appendChild(msg);
      return;
    }

    slots.forEach(function (slot) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (slotHidden.value === slot.value ? " active" : "");
      btn.textContent = slot.available ? slot.label : slot.label + " (Full)";
      btn.disabled = !slot.available;
      btn.addEventListener("click", function () {
        slotHidden.value = slot.value;
        slotContainer.querySelectorAll("button").forEach(function (b) {
          b.classList.remove("active");
        });
        btn.classList.add("active");
      });
      slotContainer.appendChild(btn);
    });
  }

  function refreshSlots() {
    const params = new URLSearchParams({
      date: dateInput.value,
      guests: guestInput.value || "2",
      zone: zoneInput ? zoneInput.value : "",
    });
    fetch("/reservations/slots/?" + params.toString())
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        renderSlots(data.slots || []);
      })
      .catch(function () {});
  }

  // Bind initial server-rendered slot buttons
  slotContainer.querySelectorAll("button[data-slot]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      slotHidden.value = btn.dataset.slot || "";
      slotContainer.querySelectorAll("button").forEach(function (b) {
        b.classList.remove("active");
      });
      btn.classList.add("active");
    });
  });

  dateInput.addEventListener("change", refreshSlots);
  guestInput.addEventListener("change", refreshSlots);
  if (zoneInput) zoneInput.addEventListener("change", refreshSlots);
})();
