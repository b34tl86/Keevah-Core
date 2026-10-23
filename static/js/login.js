"use strict";

document.addEventListener("DOMContentLoaded", async () => {
  const form = document.getElementById("login-form");
  const errorBox = document.getElementById("login-error");
  const submit = document.getElementById("login-submit");
  const params = new URLSearchParams(window.location.search);
  const next = NG.safeNext(params.get("next"));

  // Bounced here from a page (?next=): the access token may merely have expired, so try the
  // refresh token before showing the form. Not after an explicit sign-out (no ?next=).
  if (params.has("next") && (await NG.refreshSession())) {
    window.location.replace(next);
    return;
  }

  function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.remove("hidden");
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.classList.add("hidden");
    const email = form.email.value.trim();
    const password = form.password.value;
    if (!email || !password) {
      showError("Enter your email and password.");
      return;
    }
    submit.disabled = true;
    try {
      const resp = await fetch("/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": NG.getCookie("csrf_token") || "" },
        body: JSON.stringify({ email, password }),
      });
      if (resp.ok) {
        window.location.replace(next);
        return;
      }
      if (resp.status === 429) showError("Too many attempts. Wait a minute and try again.");
      else if (resp.status === 403) showError("Your session form expired. Reload the page and try again.");
      else showError(await NG.errorMessage(resp));
    } catch (_) {
      showError("Cannot reach the server. Check your connection.");
    } finally {
      submit.disabled = false;
    }
  });
});
