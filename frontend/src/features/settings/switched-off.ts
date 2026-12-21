/** A line of the receptionist's instructions that starts with // (after any spaces) is switched off: it stays in
 * Settings and is never sent to the receptionist (backend/services/instructions.py, the same rule). */
export const OFF_MARK = "//";

export function isSwitchedOff(line: string): boolean {
  return line.trimStart().startsWith(OFF_MARK);
}

export function switchedOffCount(text: string): number {
  return text.split(/\r?\n/).filter(isSwitchedOff).length;
}
