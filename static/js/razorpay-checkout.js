/* Razorpay checkout launcher */

(function () {
  "use strict";

  const btn = document.getElementById("rzp-pay-btn");
  const cfg = document.getElementById("rzp-config");
  if (!btn || !cfg) return;

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

  btn.addEventListener("click", function () {
    if (typeof window.Razorpay === "undefined") {
      alert("Payment gateway script failed to load. Please refresh or choose Pay at Café.");
      return;
    }

    const options = {
      key: cfg.dataset.key,
      amount: Number(cfg.dataset.amount),
      currency: "INR",
      name: cfg.dataset.name,
      description: "Order " + cfg.dataset.orderCode,
      order_id: cfg.dataset.rpOrderId,
      handler: function (response) {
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
            if (!r.ok) throw new Error("Payment signature verification failed.");
            window.location.href = cfg.dataset.trackUrl;
          })
          .catch(function (err) {
            alert(err.message);
          });
      },
      theme: { color: "#291B15" },
    };

    const rzp = new window.Razorpay(options);
    rzp.open();
  });
})();
