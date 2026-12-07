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
// once /auth/me answers. Only for the organisation this tab is using (src/auth/active-org.ts: this tab's choice,
// else the last one used), and never on the sign-in pages, which stay Keevah's. brandCss is a copy of the one in
// src/theme/branding.ts; keep the two identical (a test checks).
(function () {
  function brandCss(light, dark, sidebar) {
    var css = "";
    if (light || sidebar) {
      css += ":root:not(.dark){";
      if (light) css += "--primary:" + light + ";--primary-foreground:#fff;";
      if (sidebar)
        css +=
          "--sidebar:" + sidebar + ";--sidebar-foreground:#fff;" +
          "--sidebar-muted-foreground:color-mix(in srgb,#fff 80%," + sidebar + ");" +
          "--sidebar-accent:color-mix(in srgb,#000 30%," + sidebar + ");--sidebar-accent-foreground:#fff;" +
          "--sidebar-border:color-mix(in srgb,#fff 16%," + sidebar + ");";
      css += "}";
    }
    if (dark) css += ":root.dark{--primary:" + dark + ";--primary-foreground:#14181d}";
    return css;
  }
  function activeOrg() {
    function read(storage) {
      try {
        var raw = storage.getItem("keevah:active-org");
        var id = raw === null ? NaN : Number(raw);
        return id > 0 && id % 1 === 0 ? id : null;
      } catch (e) {
        return null;
      }
    }
    var own = read(window.sessionStorage);
    return own !== null ? own : read(window.localStorage);
  }
  try {
    if (/^\/(login|forgot-password|welcome|set-password)(\/|$)/.test(location.pathname)) return;
    var b = JSON.parse(localStorage.getItem("ng:brand:last") || "null");
    if (!b || typeof b.tenantId !== "number" || b.tenantId !== activeOrg()) return;
    var hex = /^#[0-9a-f]{6}$/i;
    var light = hex.test(b.color_light || "") ? b.color_light : null;
    var dark = hex.test(b.color_dark || "") ? b.color_dark : null;
    var sidebar = hex.test(b.color_sidebar || "") ? b.color_sidebar : null;
    if (!light && !dark && !sidebar) return;
    var el = document.createElement("style");
    el.id = "org-brand";
    el.textContent = brandCss(light, dark, sidebar);
    document.head.appendChild(el);
  } catch (e) {}
})();
