import { z } from "zod";

/** "123 456" -> "123456": people type or paste codes with spaces in. */
export const stripSpaces = (value: string) => value.replace(/\s/g, "");

/** Exactly six digits once spaces are removed: a code from an authenticator app or an email. */
export const isSixDigits = (value: string) => /^\d{6}$/.test(stripSpaces(value));

/** A 6-digit code field: `emptyMessage` when nothing is typed, `badMessage` when it isn't six digits. */
export const sixDigitCode = (emptyMessage: string, badMessage = "The code is 6 digits.") =>
  z.string().superRefine((value, ctx) => {
    const problem = !stripSpaces(value) ? emptyMessage : isSixDigits(value) ? null : badMessage;
    if (problem) ctx.addIssue({ code: "custom", message: problem });
  });

/**
 * For link-style buttons just below a code field ("Use a recovery code instead", "Back"): pressing one keeps
 * focus in the field, so leaving it doesn't show a validation message that shifts the button mid-click and
 * swallows the click. Keyboard use is unchanged.
 */
export const keepFieldFocus = { onMouseDown: (event: { preventDefault(): void }) => event.preventDefault() };
