"use strict";

(() => {
  const TOAST_STYLES = {
    ok: "bg-emerald-950 text-emerald-200 ring-emerald-500/40",
    error: "bg-rose-950 text-rose-200 ring-rose-500/40",
  };
  let toastTimer = null;

  NG.toast = (message, kind = "ok") => {
    const box = document.getElementById("toast");
    if (!box) return;
    box.textContent = message;
    box.className = `pointer-events-none fixed bottom-4 right-4 z-50 max-w-sm rounded-lg px-4 py-3 text-sm shadow-lg ring-1 ${TOAST_STYLES[kind] || TOAST_STYLES.ok}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => box.classList.add("hidden"), 4000);
  };

  // Shared <dialog> helpers used by the admin pages.
  NG.showFormError = (form, message) => {
    const box = form.querySelector("[data-form-error]");
    if (!box) return;
    box.textContent = message || "";
    box.classList.toggle("hidden", !message);
  };

  document.addEventListener("click", (event) => {
    const close = event.target.closest("[data-close-dialog]");
    if (close) close.closest("dialog")?.close();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("nav-toggle");
    const sidebar = document.getElementById("sidebar");
    toggle?.addEventListener("click", () => {
      const open = sidebar.classList.toggle("hidden") === false;
      sidebar.classList.toggle("flex", open);
      toggle.setAttribute("aria-expanded", String(open));
    });

    document.getElementById("logout-button")?.addEventListener("click", async () => {
      try {
        await fetch("/auth/logout", {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRF-Token": NG.getCookie("csrf_token") || "" },
        });
      } finally {
        window.location.assign("/login");
      }
    });

    // Keep the 15-minute access token fresh while a page stays open.
    setInterval(() => NG.refreshSession(), 10 * 60 * 1000);
  });
})();
