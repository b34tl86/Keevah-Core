// My account → Live call alerts: what this person hears and sees when a call comes in while the page is behind another.
import { useState } from "react";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { Section } from "@/components/common/Section";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { can } from "@/lib/capabilities";
import { useAlertPrefs } from "./alert-prefs";
import { playChime } from "./chime";

function Choice({ id, label, help, checked, onChange }: {
  id: string;
  label: string;
  help: string;
  checked: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <Field orientation="horizontal" className="items-start gap-3">
      <Checkbox id={id} className="mt-0.5" checked={checked} aria-describedby={`${id}-help`} onCheckedChange={(v) => onChange(v === true)} />
      <div>
        <FieldLabel htmlFor={id} className="cursor-pointer">
          {label}
        </FieldLabel>
        <FieldDescription id={`${id}-help`}>{help}</FieldDescription>
      </div>
    </Field>
  );
}

export function AlertsSection() {
  const me = useUser();
  const [prefs, update] = useAlertPrefs(me);
  const [blocked, setBlocked] = useState(false);
  // Only for people who see live calls at all.
  if (me.is_super_admin || !can(me, "dashboard.view")) return null;
  const supported = typeof Notification !== "undefined";

  const setNotify = async (on: boolean) => {
    if (!on) return update({ notify: false });
    if (!supported) return;
    const answer = Notification.permission === "default" ? await Notification.requestPermission() : Notification.permission;
    setBlocked(answer !== "granted");
    update({ notify: answer === "granted" });
    if (answer !== "granted") toast.info("Notifications are blocked for this site. Allow them in your browser's site settings, then try again.");
  };

  return (
    <Section
      id="alerts"
      title="Live call alerts"
      info="These apply in this browser only. They are for when Keevah is open but not in front of you."
    >
      <div className="grid gap-5">
        <Choice
          id="alerts-chime"
          label="Play a chime when a call comes in"
          help="A soft chime for a new call, and a different one for a call that needs attention. Quiet while you are on a call you have taken."
          checked={prefs.chime}
          onChange={(chime) => {
            update({ chime });
            if (chime) playChime("new");
          }}
        />
        <Choice
          id="alerts-notify"
          label="Show a notification when Keevah is in the background"
          help={
            blocked
              ? "Your browser is blocking notifications for Keevah. Allow them in its site settings."
              : supported
                ? "Shows who is calling and why. Clicking it opens the call."
                : "This browser can't show notifications."
          }
          checked={prefs.notify}
          onChange={(on) => void setNotify(on)}
        />
        <Choice
          id="alerts-title"
          label="Show the number of live calls in the tab"
          help="For example (2) Live calls · Keevah, with a dot on the tab's icon."
          checked={prefs.title}
          onChange={(title) => update({ title })}
        />
        <Choice
          id="alerts-quiet"
          label="No sound during quiet hours"
          help="On the organisation's clock. Notifications and the tab count still show."
          checked={prefs.quiet}
          onChange={(quiet) => update({ quiet })}
        />
        {prefs.quiet && (
          <div className="flex flex-wrap items-center gap-3 pl-7">
            <label htmlFor="alerts-from" className="text-sm">
              From
            </label>
            <Input id="alerts-from" type="time" className="w-32" value={prefs.quietFrom} onChange={(e) => update({ quietFrom: e.target.value || "18:00" })} />
            <label htmlFor="alerts-to" className="text-sm">
              until
            </label>
            <Input id="alerts-to" type="time" className="w-32" value={prefs.quietTo} onChange={(e) => update({ quietTo: e.target.value || "08:00" })} />
          </div>
        )}
      </div>
    </Section>
  );
}
