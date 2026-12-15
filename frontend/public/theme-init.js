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
// The organisation's last look (theme, colours and typeface), so it's there on first paint. src/theme/branding.ts
// replaces or removes it once /auth/me answers. Only for the organisation this tab is using (src/auth/active-org.ts:
// this tab's choice, else the last one used), and never on the sign-in pages, which stay Keevah's.
// The cache is untrusted: only the theme's variables set to a colour, bundled sheets under /assets/, a family from
// the list and font files on the font route are painted. brandCss (cache v1, v1.21.0) and lookCss (v2) are copies of the ones in
// src/theme/branding.ts; keep them identical (a test checks).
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
  function lookCss(look) {
    var css = "";
    // The light block ends every declaration with ";" and the dark block not its last: part 1's exact bytes.
    var light = Object.keys(look.light).map(function (k) { return "--" + k + ":" + look.light[k] + ";"; }).join("");
    var dark = Object.keys(look.dark).map(function (k) { return "--" + k + ":" + look.dark[k]; }).join(";");
    if (light) css += ":root:not(.dark){" + light + "}";
    if (dark) css += ":root.dark{" + dark + "}";
    var font = look.font;
    if (font) {
      font.faces.forEach(function (f) {
        css += '@font-face{font-family:"' + font.family + '";src:url(' + f.url + ') format("woff2");font-weight:' + f.weight + ";font-display:swap}";
      });
      css += ':root{--org-font:"' + font.family + '","Fira Sans"}';
      // Missing weights map to the nearest file the organisation gave; the browser never fakes bold.
      if (font.faces.length) css += "html{font-synthesis-weight:none}";
    }
    return css;
  }
  // #rgb or #rrggbb, or part 1's color-mix(in srgb,#hex N%,#hex).
  var COLOUR =
    /^(?:#(?:[0-9a-f]{3}|[0-9a-f]{6})|color-mix\(in srgb,#(?:[0-9a-f]{3}|[0-9a-f]{6}) \d{1,3}%,#(?:[0-9a-f]{3}|[0-9a-f]{6})\))$/i;
  // The variables a look sets: src/theme/themes.ts THEME_VARS, in its order (a test checks). Never the focus ring,
  // the yellow marker or --org-font.
  var VARS = ["background", "foreground", "card", "card-foreground", "popover", "popover-foreground", "primary",
    "primary-foreground", "secondary", "secondary-foreground", "muted", "muted-foreground", "accent",
    "accent-foreground", "destructive", "border", "input", "sidebar", "sidebar-foreground",
    "sidebar-muted-foreground", "sidebar-accent", "sidebar-accent-foreground", "sidebar-border", "board-head",
    "board-head-foreground", "board-rule", "tone-success-bg", "tone-success-fg", "tone-warning-bg",
    "tone-warning-fg", "tone-danger-bg", "tone-danger-fg"];
  var UPLOADED = "Keevah Org Font";
  var FAMILIES = ["Fira Sans", "Inter", "IBM Plex Sans", "Noto Sans", "IBM Plex Sans Arabic", UPLOADED];
  var SHEET = /^\/assets\/[\w.-]+\.css$/;
  var FACE_URL = /^\/api\/branding\/font\/\d+\/(?:400|500|600|700|variable)\.[0-9a-f]{16}\.woff2$/;
  var FACE_WEIGHT = /^\d{3}( \d{3})?$/;
  function vars(given) {
    var out = {};
    if (!given || typeof given !== "object" || Array.isArray(given)) return out;
    Object.keys(given).forEach(function (k) {
      if (VARS.indexOf(k) >= 0 && typeof given[k] === "string" && COLOUR.test(given[k])) out[k] = given[k];
    });
    return out;
  }
  // A bundled family takes its sheets, the uploaded one its faces; the uploaded one without a face is no font.
  function fontOf(given) {
    if (!given || typeof given !== "object" || FAMILIES.indexOf(given.family) < 0) return null;
    var uploaded = given.family === UPLOADED;
    var links = !uploaded && Array.isArray(given.links)
      ? given.links.filter(function (h) { return typeof h === "string" && SHEET.test(h); })
      : [];
    var faces = uploaded && Array.isArray(given.faces)
      ? given.faces
          .filter(function (f) {
            return !!f && typeof f.url === "string" && FACE_URL.test(f.url) &&
              typeof f.weight === "string" && FACE_WEIGHT.test(f.weight);
          })
          .map(function (f) { return { url: f.url, weight: f.weight }; })
      : [];
    if (uploaded && !faces.length) return null;
    return { family: given.family, links: links, faces: faces };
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
    // Any case: the router matches paths case-insensitively, so /LOGIN is the sign-in page too.
    if (/^\/(login|forgot-password|welcome|set-password|o)(\/|$)/i.test(location.pathname)) return;
    var b = JSON.parse(localStorage.getItem("ng:brand:last") || "null");
    if (!b || typeof b.tenantId !== "number" || b.tenantId !== activeOrg()) return;
    var css = "";
    var links = [];
    if (b.v === 2) {
      var given = b.look || {};
      var look = { light: vars(given.light), dark: vars(given.dark), font: fontOf(given.font) };
      css = lookCss(look);
      if (look.font) links = look.font.links;
    } else if (b.v === undefined) {
      var hex = /^#[0-9a-f]{6}$/i;
      var light = hex.test(b.color_light || "") ? b.color_light : null;
      var dark = hex.test(b.color_dark || "") ? b.color_dark : null;
      var sidebar = hex.test(b.color_sidebar || "") ? b.color_sidebar : null;
      css = brandCss(light, dark, sidebar);
    }
    if (css) {
      var el = document.createElement("style");
      el.id = "org-brand";
      el.textContent = css;
      document.head.appendChild(el);
    }
    links.forEach(function (href) {
      var link = document.createElement("link");
      link.rel = "stylesheet";
      link.setAttribute("data-org-font", "");
      link.setAttribute("href", href);
      document.head.appendChild(link);
    });
  } catch (e) {}
})();
