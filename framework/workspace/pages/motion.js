"use strict";

{
  const enabled = matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)");
  const header = document.querySelector(".site-header");
  let frame;
  function follow(event) {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      const offset = event.clientX / innerWidth - 0.5;
      header.style.setProperty("--light", 76 + offset * 28 + "%");
      header.style.setProperty("--glow", 90 - offset * 14 + "%");
      header.style.setProperty("--shift", offset * 8 + "px");

      const card = event.target.closest(".cover, .node, .stack button, .entry, #list .row, .kpis > div");
      if (!card) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--x", event.clientX - rect.left + "px");
      card.style.setProperty("--y", event.clientY - rect.top + "px");
    });
  }
  function syncMotion() {
    if (enabled.matches) document.addEventListener("pointermove", follow);
    else {
      cancelAnimationFrame(frame);
      document.removeEventListener("pointermove", follow);
    }
  }
  enabled.addEventListener("change", syncMotion);
  syncMotion();
}
