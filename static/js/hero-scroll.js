(function () {
  "use strict";

  const stage = document.getElementById("hero-stage");
  const cupGroup = document.getElementById("hero-cup-group");
  const beansLayer = document.getElementById("hero-beans-float");
  const dietCoke = document.getElementById("hero-diet-coke");

  if (!stage || !cupGroup) return;

  const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (prefersReducedMotion || typeof window.gsap === "undefined" || typeof window.ScrollTrigger === "undefined") {
    return;
  }

  window.gsap.registerPlugin(window.ScrollTrigger);

  // Subtle ambient float on load
  window.gsap.to(cupGroup, {
    y: -8,
    duration: 2.4,
    repeat: -1,
    yoyo: true,
    ease: "sine.inOut",
  });

  // Gentle scroll-controlled tilt & float (no spill)
  const tl = window.gsap.timeline({
    scrollTrigger: {
      trigger: stage,
      start: "top top",
      end: "+=75%",
      pin: true,
      scrub: 0.6,
      anticipatePin: 1,
    },
  });

  tl.to(
    cupGroup,
    {
      y: -30,
      x: -14,
      rotation: -14,
      transformOrigin: "50% 60%",
      ease: "power1.inOut",
    },
    0
  );

  if (beansLayer) {
    tl.to(
      beansLayer,
      {
        y: -18,
        x: 10,
        rotation: 20,
        ease: "power1.inOut",
      },
      0
    );
  }

  if (dietCoke) {
    tl.to(
      dietCoke,
      {
        y: 18,
        x: 14,
        ease: "power1.out",
      },
      0
    );
  }
})();
