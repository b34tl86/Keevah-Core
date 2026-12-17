// A Manager's or Staff member's switches: transcripts, export, and which departments' calls they see.
import { useId } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { FieldDescription, FieldError, FieldLegend, FieldSet } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { useCan, type Capability } from "@/lib/capabilities";
import { humanize } from "@/lib/format";
import { EXTRA_ACCESS, NO_DEPARTMENTS, withImpliedView } from "./api";

export interface Access {
  can_read_transcripts: boolean;
  can_export: boolean;
  /** null: every department. */
  departments: string[] | null;
  /** Given to this person on top of their role. Sorted; contacts edit or delete always bring view. */
  extra_caps: Capability[];
}

function Switch({ id, label, hint, checked, onChange }: { id: string; label: string; hint: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="flex items-start gap-3">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={checked}
        onCheckedChange={(value) => onChange(value === true)}
        aria-describedby={`${id}-hint`}
      />
      <div className="grid gap-0.5">
        <Label htmlFor={id} className="font-medium">
          {label}
        </Label>
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          {hint}
        </p>
      </div>
    </div>
  );
}

/**
 * `organisationDepartments`: the departments the organisation has now. A saved name it no longer has stays ticked,
 * flagged, until someone unticks it: rewriting it could show them calls they weren't meant to see.
 */
export function AccessFields({
  value,
  onChange,
  organisationDepartments,
  showEmptyError,
}: {
  value: Access;
  onChange: (next: Access) => void;
  organisationDepartments: string[];
  /** After a save attempt: an empty choice is refused. */
  showEmptyError: boolean;
}) {
  const id = useId();
  const can = useCan();
  // Only what the person making the change holds themselves: nobody can hand out access they lack. And only people who
  // can change access give it at all; the API refuses an invite with extras from anyone else.
  const grantable = can("members.change_role") ? EXTRA_ACCESS.filter((e) => can(e.cap)) : [];
  const chosen = value.departments;
  const stale = (chosen ?? []).filter((d) => !organisationDepartments.includes(d));
  const listed = [...organisationDepartments, ...stale];
  const empty = chosen !== null && chosen.length === 0;

  const extras = value.extra_caps;
  const toggleExtra = (cap: Capability, on: boolean) => {
    const next = on ? withImpliedView([...extras, cap]) : extras.filter((c) => c !== cap);
    onChange({ ...value, extra_caps: next });
  };
  // View can't be taken away while adding, editing, deleting or managing still needs it.
  const needsView = extras.includes("contacts.edit") || extras.includes("contacts.delete");
  const needsBookings = extras.includes("appointments.manage");

  const toggle = (name: string, on: boolean) => {
    const current = chosen ?? [];
    onChange({ ...value, departments: on ? [...current, name] : current.filter((d) => d !== name) });
  };

  return (
    <div className="grid gap-4">
      <Switch
        id={`${id}-transcripts`}
        label="Can read transcripts"
        hint="Without it, they see each call's summary but not what was said."
        checked={value.can_read_transcripts}
        onChange={(on) => onChange({ ...value, can_read_transcripts: on })}
      />
      <Switch
        id={`${id}-export`}
        label="Can export call logs"
        hint="Download calls as a spreadsheet (CSV), and reports."
        checked={value.can_export}
        onChange={(on) => onChange({ ...value, can_export: on })}
      />
      <FieldSet className="gap-2" data-invalid={showEmptyError && empty}>
        <FieldLegend variant="label">Departments</FieldLegend>
        <FieldDescription id={`${id}-departments-hint`}>
          Which calls they see. Calls that went to no department show only to people who see all of them.
        </FieldDescription>
        <div className="flex items-center gap-3">
          <Checkbox
            id={`${id}-all`}
            checked={chosen === null}
            onCheckedChange={(on) => onChange({ ...value, departments: on === true ? null : [] })}
            aria-describedby={`${id}-departments-hint`}
          />
          <Label htmlFor={`${id}-all`}>All departments</Label>
        </div>
        {chosen !== null && (
          <ul className="grid gap-2 pl-7" aria-label="Departments they see">
            {listed.map((name) => {
              const gone = !organisationDepartments.includes(name);
              const boxId = `${id}-dept-${name}`;
              return (
                <li key={name} className="flex items-center gap-3">
                  <Checkbox id={boxId} checked={chosen.includes(name)} onCheckedChange={(on) => toggle(name, on === true)} />
                  <Label htmlFor={boxId} className={gone ? "text-tone-warning-fg" : undefined}>
                    {gone ? `No longer a department: ${humanize(name)}` : humanize(name)}
                  </Label>
                </li>
              );
            })}
            {listed.length === 0 && <li className="text-sm text-muted-foreground">This organisation has no departments yet.</li>}
          </ul>
        )}
        {showEmptyError && empty && <FieldError>{NO_DEPARTMENTS}</FieldError>}
      </FieldSet>
      {grantable.length > 0 && (
        <FieldSet className="gap-2">
          <FieldLegend variant="label">Extra access</FieldLegend>
          <FieldDescription id={`${id}-extra-hint`}>
            On top of their role, for this person only. Contacts and Appointments aren&apos;t part of this role.
          </FieldDescription>
          <div className="grid gap-3">
            {grantable.map((e) => {
              const boxId = `${id}-extra-${e.cap}`;
              const locked = (e.cap === "contacts.view" && needsView) || (e.cap === "appointments.view" && needsBookings);
              return (
                <div key={e.cap} className="flex items-start gap-3">
                  <Checkbox
                    id={boxId}
                    className="mt-0.5"
                    checked={extras.includes(e.cap)}
                    disabled={locked}
                    onCheckedChange={(on) => toggleExtra(e.cap, on === true)}
                    aria-describedby={`${boxId}-hint`}
                  />
                  <div className="grid gap-0.5">
                    <Label htmlFor={boxId} className="font-medium">
                      {e.label}
                    </Label>
                    <p id={`${boxId}-hint`} className="text-xs text-muted-foreground">
                      {locked
                        ? e.cap === "appointments.view"
                          ? "Needed for managing appointments."
                          : "Needed for adding, editing, merging and deleting."
                        : e.hint}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        </FieldSet>
      )}
    </div>
  );
}
