/** Exactly six digits once spaces are removed: a code from an authenticator app or an email. */
export const isSixDigits = (value: string) => /^\d{6}$/.test(value.replace(/\s/g, ""));

/**
 * For link-style buttons just below a code field ("Use a recovery code instead", "Back"): pressing one keeps
 * focus in the field, so leaving it doesn't show a validation message that shifts the button mid-click and
 * swallows the click. Keyboard use is unchanged.
 */
export const keepFieldFocus = { onMouseDown: (event: { preventDefault(): void }) => event.preventDefault() };
