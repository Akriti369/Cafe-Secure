/* ==========================================================================
   कॉफी — Core UI, Mobile Nav, Interactive Bag Drawer & Reveal Animations
   ========================================================================== */

(function () {
  "use strict";

  function getCsrfToken(form) {
    if (form) {
      const input = form.querySelector('input[name="csrfmiddlewaretoken"]');
      if (input && input.value) return input.value;
    }
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  // Mobile navigation toggle
  const mobileBtn = document.getElementById("mobile-menu-btn");
  const navLinks = document.getElementById("primary-nav-links");
  if (mobileBtn && navLinks) {
    mobileBtn.addEventListener("click", function () {
      const expanded = mobileBtn.getAttribute("aria-expanded") === "true";
      mobileBtn.setAttribute("aria-expanded", String(!expanded));
      navLinks.classList.toggle("open");
    });
  }

  // Shopping Bag Drawer
  const drawer = document.getElementById("bag-drawer");
  const backdrop = document.getElementById("bag-drawer-backdrop");
  const openBtn = document.getElementById("bag-open-btn");
  const closeBtn = document.getElementById("bag-close-btn");
  const bagBody = document.getElementById("bag-drawer-body");
  const bagTotalEl = document.getElementById("bag-drawer-total");
  const bagCountEl = document.getElementById("nav-bag-count");

  function openDrawer() {
    if (!drawer || !backdrop) return;
    drawer.classList.add("open");
    backdrop.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
    if (closeBtn) closeBtn.focus();
  }

  function closeDrawer() {
    if (!drawer || !backdrop) return;
    drawer.classList.remove("open");
    backdrop.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
    if (openBtn) openBtn.focus();
  }

  if (openBtn) {
    openBtn.addEventListener("click", function () {
      fetch("/cart/", {
        method: "GET",
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" },
      })
        .then(function (r) {
          return r.ok ? r.json() : null;
        })
        .then(function (data) {
          if (data) renderCartData(data);
        })
        .catch(function () {});
      openDrawer();
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", closeDrawer);
  if (backdrop) backdrop.addEventListener("click", closeDrawer);

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && drawer && drawer.classList.contains("open")) {
      closeDrawer();
    }
  });

  function renderCartData(data) {
    if (bagCountEl) {
      bagCountEl.textContent = String(data.item_count || 0);
    }
    if (bagTotalEl) {
      bagTotalEl.textContent = "₹" + (data.total_rupees || "0.00");
    }
    if (!bagBody) return;

    while (bagBody.firstChild) {
      bagBody.removeChild(bagBody.firstChild);
    }

    if (!data.lines || data.lines.length === 0) {
      const emptyBox = document.createElement("div");
      emptyBox.className = "bag-empty-state";
      const emptyMsg = document.createElement("p");
      emptyMsg.textContent = "Your bag is waiting for your first pause. Add a coffee, cooler, or snack from the menu.";
      emptyBox.appendChild(emptyMsg);
      bagBody.appendChild(emptyBox);
      return;
    }

    data.lines.forEach(function (line) {
      const row = document.createElement("div");
      row.className = "bag-line";

      const topRow = document.createElement("div");
      topRow.className = "bag-line-top";

      const title = document.createElement("strong");
      title.textContent = line.item_name;
      topRow.appendChild(title);

      const price = document.createElement("span");
      price.className = "bag-line-price";
      price.textContent = "₹" + line.line_total_rupees;
      topRow.appendChild(price);
      row.appendChild(topRow);

      if (line.option_labels && line.option_labels.length > 0) {
        const opts = document.createElement("div");
        opts.className = "bag-line-opts";
        opts.textContent = line.option_labels.join(" · ");
        row.appendChild(opts);
      }

      const controls = document.createElement("div");
      controls.className = "bag-line-controls";

      const qtyGroup = document.createElement("div");
      qtyGroup.className = "qty-pill-group";

      const decBtn = document.createElement("button");
      decBtn.type = "button";
      decBtn.className = "qty-btn";
      decBtn.setAttribute("aria-label", "Decrease quantity");
      decBtn.textContent = "−";
      decBtn.addEventListener("click", function () {
        postCartAction("/cart/update/", { line_key: line.line_key, quantity: line.quantity - 1 });
      });

      const qtyVal = document.createElement("span");
      qtyVal.className = "qty-val";
      qtyVal.textContent = String(line.quantity);

      const incBtn = document.createElement("button");
      incBtn.type = "button";
      incBtn.className = "qty-btn";
      incBtn.setAttribute("aria-label", "Increase quantity");
      incBtn.textContent = "+";
      incBtn.addEventListener("click", function () {
        postCartAction("/cart/update/", { line_key: line.line_key, quantity: line.quantity + 1 });
      });

      qtyGroup.appendChild(decBtn);
      qtyGroup.appendChild(qtyVal);
      qtyGroup.appendChild(incBtn);
      controls.appendChild(qtyGroup);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "bag-remove-link";
      removeBtn.textContent = "Remove";
      removeBtn.addEventListener("click", function () {
        postCartAction("/cart/remove/", { line_key: line.line_key });
      });
      controls.appendChild(removeBtn);

      row.appendChild(controls);
      bagBody.appendChild(row);
    });
  }

  function postCartAction(url, paramsObj, sourceForm) {
    const body = new URLSearchParams();
    Object.keys(paramsObj).forEach(function (k) {
      if (Array.isArray(paramsObj[k])) {
        paramsObj[k].forEach(function (v) {
          body.append(k, String(v));
        });
      } else {
        body.append(k, String(paramsObj[k]));
      }
    });

    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRFToken": getCsrfToken(sourceForm),
        "X-Requested-With": "XMLHttpRequest",
        Accept: "application/json",
      },
      body: body.toString(),
    })
      .then(function (resp) {
        return resp.json().then(function (json) {
          if (!resp.ok) throw new Error(json.error || "Could not update bag.");
          return json;
        });
      })
      .then(function (data) {
        renderCartData(data);
        openDrawer();
        return data;
      })
      .catch(function (err) {
        alert(err.message);
      });
  }

  // Intercept Add-to-Bag forms with data-ajax-cart
  document.addEventListener("submit", function (e) {
    const form = e.target;
    if (!form || !form.matches("form[data-ajax-cart]")) return;
    e.preventDefault();
    const formData = new FormData(form);
    const submitBtn = form.querySelector('button[type="submit"]');
    const originalText = submitBtn ? submitBtn.textContent : "";

    const collectedOptions = [];
    for (const [key, value] of formData.entries()) {
      if (key === "options" || key.startsWith("group_")) {
        collectedOptions.push(value);
      }
    }

    const params = {
      item_id: formData.get("item_id"),
      quantity: formData.get("quantity") || 1,
      options: collectedOptions,
    };

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Adding...";
    }

    postCartAction(form.getAttribute("action"), params, form).finally(function () {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Added ✓";
        window.setTimeout(function () {
          submitBtn.textContent = originalText;
        }, 1100);
      }
    });
  });

  // Our Favorites 3-card carousel toggle
  const favPrev = document.getElementById("fav-prev-btn");
  const favNext = document.getElementById("fav-next-btn");
  const favTrack = document.getElementById("favorites-track");
  if (favPrev && favNext && favTrack) {
    const cards = Array.from(favTrack.querySelectorAll(".favorite-photo-card"));
    let offset = 0;
    function updateFavWindow() {
      if (cards.length <= 3) return;
      cards.forEach(function (card, idx) {
        const visible = idx >= offset && idx < offset + 3;
        card.classList.toggle("is-hidden", !visible);
      });
    }
    favNext.addEventListener("click", function () {
      if (offset + 3 < cards.length) {
        offset += 1;
      } else {
        offset = 0;
      }
      updateFavWindow();
    });
    favPrev.addEventListener("click", function () {
      if (offset > 0) {
        offset -= 1;
      } else {
        offset = Math.max(0, cards.length - 3);
      }
      updateFavWindow();
    });
  }

  // Accessible Gallery Lightbox (Keyboard Escape + Arrow navigation)
  const lightbox = document.getElementById("gallery-lightbox");
  const lbImg = document.getElementById("lightbox-img");
  const lbCaption = document.getElementById("lightbox-caption");
  const lbClose = document.getElementById("lightbox-close");
  const polaroids = Array.from(document.querySelectorAll("[data-lightbox-src]"));

  if (lightbox && lbImg && lbCaption && polaroids.length > 0) {
    let currentIdx = 0;

    function showLightbox(idx) {
      currentIdx = (idx + polaroids.length) % polaroids.length;
      const el = polaroids[currentIdx];
      lbImg.src = el.getAttribute("data-lightbox-src") || "";
      lbImg.alt = el.getAttribute("data-lightbox-caption") || "";
      lbCaption.textContent = el.getAttribute("data-lightbox-caption") || "";
      lightbox.classList.add("open");
      lightbox.setAttribute("aria-hidden", "false");
      if (lbClose) lbClose.focus();
    }

    function hideLightbox() {
      lightbox.classList.remove("open");
      lightbox.setAttribute("aria-hidden", "true");
    }

    polaroids.forEach(function (card, idx) {
      card.addEventListener("click", function () {
        showLightbox(idx);
      });
      card.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          showLightbox(idx);
        }
      });
    });

    if (lbClose) lbClose.addEventListener("click", hideLightbox);
    lightbox.addEventListener("click", function (e) {
      if (e.target === lightbox) hideLightbox();
    });
    document.addEventListener("keydown", function (e) {
      if (!lightbox.classList.contains("open")) return;
      if (e.key === "Escape") hideLightbox();
      if (e.key === "ArrowRight") showLightbox(currentIdx + 1);
      if (e.key === "ArrowLeft") showLightbox(currentIdx - 1);
    });
  }

  // Soft reveal-on-scroll observer
  const revealEls = document.querySelectorAll(".reveal");
  if (revealEls.length > 0 && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12 }
    );
    revealEls.forEach(function (el) {
      observer.observe(el);
    });
  } else {
    revealEls.forEach(function (el) {
      el.classList.add("is-visible");
    });
  }

  // Interactive Café Highlights strip
  const highlightTabs = document.querySelectorAll("#cafe-highlights .feature-icon-item");
  const spotlightBox = document.getElementById("highlight-spotlight");
  const spotlightNote = document.getElementById("highlight-spotlight-note");
  const spotlightCta = document.getElementById("highlight-spotlight-cta");

  if (highlightTabs.length > 0 && spotlightBox && spotlightNote && spotlightCta) {
    highlightTabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        highlightTabs.forEach(function (item) {
          item.classList.remove("is-active");
          item.setAttribute("aria-selected", "false");
        });
        tab.classList.add("is-active");
        tab.setAttribute("aria-selected", "true");

        spotlightBox.classList.add("is-switching");
        window.setTimeout(function () {
          spotlightNote.textContent = tab.getAttribute("data-note") || "";
          spotlightCta.textContent = tab.getAttribute("data-cta-label") || "Explore →";
          spotlightCta.setAttribute("href", tab.getAttribute("data-cta-url") || "/menu/");
          spotlightBox.classList.remove("is-switching");
        }, 140);
      });
    });
  }

  // Printable bill & table QR buttons
  const printBillBtn = document.getElementById("print-bill-btn");
  if (printBillBtn) {
    printBillBtn.addEventListener("click", function () {
      window.print();
    });
  }
  const printTableQrsBtn = document.getElementById("print-table-qrs-btn");
  if (printTableQrsBtn) {
    printTableQrsBtn.addEventListener("click", function () {
      window.print();
    });
  }
})();
