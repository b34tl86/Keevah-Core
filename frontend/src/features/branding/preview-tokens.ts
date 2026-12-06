// Keevah's own light-theme tokens (src/index.css :root), for the Light preview. The preview sets them on its panel
// so it shows the light theme whatever theme the viewer uses, and Keevah's colours when the colour field is blank
// (rather than the live brand on the page). A test keeps these equal to index.css.
export const KEEVAH_LIGHT = {
  "--background": "#f3f4f1",
  "--foreground": "#16191d",
  "--card": "#ffffff",
  "--card-foreground": "#16191d",
  "--muted-foreground": "#565d66",
  "--border": "#dcdfd8",
  "--primary": "#262b33",
  "--primary-foreground": "#ffffff",
  "--sidebar": "#262b33",
  "--sidebar-foreground": "#e6e9ec",
} as const;

/** The header colour of a call email with no brand colour (backend/services/branding.py DEFAULT_EMAIL_COLOR). */
export const DEFAULT_EMAIL_COLOR = "#0f172a";
