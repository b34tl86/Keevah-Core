// The organisation's settings, one short page per job. Each page shows some of the cards of one form (SettingsForm),
// so saving works as it always has: the whole organisation is saved, and only this page's cards are on screen.
import { possessive } from "@/lib/wording";
import type { Me } from "@/types/api";
import { canUseSection, SECTIONS, type FormPageId, type SectionId } from "./settings-form";

export interface FormPage {
  id: FormPageId;
  path: string;
  /** In the Settings menu and the browser tab. */
  label: string;
  /** Under the page title; names the organisation. */
  describe: (organisation: string) => string;
}

export const FORM_PAGES: Record<FormPageId, FormPage> = {
  receptionist: {
    id: "receptionist",
    path: "/settings/receptionist",
    label: "Voice and greeting",
    describe: (org) => `How the receptionist sounds and what it knows about ${org}.`,
  },
  "ai-notice": {
    id: "ai-notice",
    path: "/settings/ai-notice",
    label: "AI notice",
    describe: (org) => `What callers to ${org} hear first: that they're talking to an AI and the call is transcribed.`,
  },
  "waiting-audio": {
    id: "waiting-audio",
    path: "/settings/waiting-audio",
    label: "Waiting audio",
    describe: (org) => `What callers to ${org} hear while they wait for someone.`,
  },
  hours: {
    id: "hours",
    path: "/settings/hours",
    label: "Opening hours",
    describe: (org) => `When staff at ${org} take transferred calls, and the clock the receptionist goes by.`,
  },
  "call-timing": {
    id: "call-timing",
    path: "/settings/call-timing",
    label: "Call timing",
    describe: (org) => `How long things take on a call to ${org}.`,
  },
  departments: {
    id: "departments",
    path: "/settings/departments",
    label: "Departments",
    describe: (org) => `Teams at ${org} the receptionist puts callers through to, and where a call goes when it can't.`,
  },
  staff: {
    id: "staff",
    path: "/settings/staff",
    label: "Staff directory",
    describe: (org) => `People at ${org} callers can ask for by name.`,
  },
  "dial-out": {
    id: "dial-out",
    path: "/settings/dial-out",
    label: "Dialling out",
    describe: (org) => `Whether staff at ${org} can ask Keevah to ring an outside number.`,
  },
  email: {
    id: "email",
    path: "/settings/email-summaries",
    label: "Email summaries",
    describe: (org) => `Who gets an email after a call to ${org}, and what's in it.`,
  },
  retention: {
    id: "retention",
    path: "/settings/retention",
    label: "Data retention",
    describe: (org) => `How long ${possessive(org)} call history is kept.`,
  },
  "phone-system": {
    id: "phone-system",
    path: "/settings/phone-system",
    label: "Phone system",
    describe: (org) => `How Keevah connects to ${possessive(org)} PBX.`,
  },
};

export const sectionsOf = (page: FormPageId): SectionId[] =>
  SECTIONS.filter((s) => s.page === page).map((s) => s.id);

export const pageOfSection = (id: string): FormPage | null => {
  const section = SECTIONS.find((s) => s.id === id);
  return section ? FORM_PAGES[section.page] : null;
};

/** The person can change something on this page (so it's in their Settings menu). */
export const canOpenFormPage = (me: Me, page: FormPageId): boolean => sectionsOf(page).some((id) => canUseSection(me, id));
