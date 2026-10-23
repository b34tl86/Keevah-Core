// Runs before first paint so the page never flashes the wrong theme. An external file (not an
// inline script) because the CSP only allows same-origin scripts. Keep in sync with src/theme/theme.ts.
(function () {
  var choice = "system";
  try {
    choice = localStorage.getItem("ng:theme") || "system";
  } catch (e) {}
  var dark = choice === "dark" || (choice !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
})();
