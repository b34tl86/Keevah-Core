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
// Last organisation colours, so the brand is there on first paint. src/theme/branding.ts replaces or removes it
// once /auth/me answers. Keep the CSS in sync with that file.
(function () {
  try {
    var b = JSON.parse(localStorage.getItem("ng:brand:last") || "null");
    var hex = /^#[0-9a-f]{6}$/i;
    if (!b) return;
    b.color_light = hex.test(b.color_light || "") ? b.color_light : null;
    b.color_dark = hex.test(b.color_dark || "") ? b.color_dark : null;
    if (!b.color_light && !b.color_dark) return;
    var css = "";
    if (b.color_light) css += ":root:not(.dark){--primary:" + b.color_light + ";--sidebar:" + b.color_light + ";--primary-foreground:#fff;--sidebar-foreground:#fff}";
    if (b.color_dark) css += ":root.dark{--primary:" + b.color_dark + ";--primary-foreground:#14181d}";
    var el = document.createElement("style");
    el.id = "org-brand";
    el.textContent = css;
    document.head.appendChild(el);
  } catch (e) {}
})();
