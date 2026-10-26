import { useEffect } from "react";
import { useBlocker } from "react-router";
import { useConfirm } from "@/components/common/confirm";

/**
 * Navigation state for leaving without being asked, when what the page edits is gone (an organisation just
 * removed): there is nothing left to save the changes to. `navigate(to, { state: LEAVE_WITHOUT_ASKING })`.
 */
export const LEAVE_WITHOUT_ASKING = { leaveWithoutAsking: true } as const;

const leavesWithoutAsking = (state: unknown) =>
  (state as Partial<typeof LEAVE_WITHOUT_ASKING> | null)?.leaveWithoutAsking === true;

/**
 * While `dirty`, ask before leaving: a styled dialog for in-app navigation, and the browser's
 * own prompt for closing or reloading the tab.
 */
export function useUnsavedChangesGuard(dirty: boolean) {
  const confirm = useConfirm();
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname && !leavesWithoutAsking(nextLocation.state),
  );

  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void confirm({
      title: "Discard unsaved changes?",
      description: "You've changed settings on this page that haven't been saved.",
      confirmLabel: "Discard changes",
      cancelLabel: "Keep editing",
      destructive: true,
    }).then((ok) => (ok ? blocker.proceed() : blocker.reset()));
  }, [blocker, confirm]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);
}
