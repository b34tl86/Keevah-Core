"use strict";

document.addEventListener("DOMContentLoaded", async () => {
  const form = document.getElementById("login-form");
  const errorBox = document.getElementById("login-error");
  const submit = document.getElementById("login-submit");
  const next = NG.safeNext(new URLSearchParams(window.location.search).get("next"));

  // A still-valid refresh token means the access token merely expired: skip the form.
  if (NG.getCookie("csrf_token") && (await NG.refreshSession())) {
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
