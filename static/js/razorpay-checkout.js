/* Razorpay checkout launcher */

(function () {
  "use strict";

  const btn = document.getElementById("rzp-pay-btn");
  const cfg = document.getElementById("rzp-config");
  const statusBanner = document.getElementById("rzp-status-banner");
  if (!btn || !cfg) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

  function showIncomplete(message) {
    if (statusBanner) {
      statusBanner.textContent = message || "Payment incomplete — Retry Payment";
      statusBanner.hidden = false;
    }
    btn.disabled = false;
    btn.textContent = "Retry Payment";
  }

  btn.addEventListener("click", function () {
    if (typeof window.Razorpay === "undefined") {
      showIncomplete("Payment gateway script failed to load. Please refresh or choose Pay at Café.");
      return;
    }

    if (statusBanner) {
      statusBanner.hidden = true;
    }

    const options = {
      key: cfg.dataset.key,
      amount: Number(cfg.dataset.amount),
      currency: "INR",
      name: cfg.dataset.name,
      description: "Order " + cfg.dataset.orderCode,
      order_id: cfg.dataset.rpOrderId,
      modal: {
        ondismiss: function () {
          showIncomplete("Payment incomplete — Retry Payment");
        },
      },
      handler: function (response) {
        btn.disabled = true;
        btn.textContent = "Verifying Payment...";
        const body = new URLSearchParams({
          razorpay_order_id: response.razorpay_order_id,
          razorpay_payment_id: response.razorpay_payment_id,
          razorpay_signature: response.razorpay_signature,
        });

        fetch("/payments/verify/", {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-CSRFToken": csrfToken,
          },
          body: body.toString(),
        })
          .then(function (r) {
            if (!r.ok) throw new Error("Payment incomplete — Retry Payment");
            window.location.href = cfg.dataset.trackUrl;
          })
          .catch(function (err) {
            showIncomplete(err.message || "Payment incomplete — Retry Payment");
          });
      },
      theme: { color: "#174F43" },
    };

    const rzp = new window.Razorpay(options);
    rzp.on("payment.failed", function () {
      showIncomplete("Payment incomplete — Retry Payment");
    });
    rzp.open();
  });
})();
