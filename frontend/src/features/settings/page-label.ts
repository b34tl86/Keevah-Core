import { createContext } from "react";

/** The settings page's own title. A section with the same title is the page's lead card and leaves its header out. */
export const PageLabel = createContext<string | null>(null);
