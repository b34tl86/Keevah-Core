// Who a template is shared with: a checkbox for each role and each department the sharer may name.
import { useId } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import type { ShareOptions, Shares } from "./templates";

const toggle = <T,>(list: T[], item: T, on: boolean): T[] => (on ? [...list.filter((x) => x !== item), item] : list.filter((x) => x !== item));

function Choice({ id, label, checked, disabled, onChange }: {
  id: string; label: string; checked: boolean; disabled: boolean; onChange: (on: boolean) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <Checkbox id={id} checked={checked} disabled={disabled} onCheckedChange={(on) => onChange(on === true)} />
      <FieldLabel htmlFor={id} className="font-normal wrap-anywhere">{label}</FieldLabel>
    </div>
  );
}

export function ShareFields({ options, value, onChange, disabled = false, hasOthers = false }: {
  options: ShareOptions;
  value: Shares;
  onChange: (next: Shares) => void;
  disabled?: boolean;
  /** Shares exist that this person has no option to change; the server keeps them. */
  hasOthers?: boolean;
}) {
  const id = useId();
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">Everyone it&apos;s shared with sees only the calls their own access allows.</p>
      {options.roles.length > 0 && (
        <FieldSet>
          <FieldLegend variant="label">Roles</FieldLegend>
          {options.roles.map((role) => (
            <Choice key={role.id} id={`${id}-role-${role.id}`} label={role.name} disabled={disabled}
              checked={value.roles.includes(role.id)}
              onChange={(on) => onChange({ ...value, roles: toggle(value.roles, role.id, on) })} />
          ))}
        </FieldSet>
      )}
      {options.departments.length > 0 && (
        <FieldSet>
          <FieldLegend variant="label">Departments</FieldLegend>
          {options.departments.map((department) => (
            <Choice key={department.key} id={`${id}-dept-${department.key}`} label={department.label} disabled={disabled}
              checked={value.departments.includes(department.key)}
              onChange={(on) => onChange({ ...value, departments: toggle(value.departments, department.key, on) })} />
          ))}
        </FieldSet>
      )}
      {hasOthers && <p className="text-sm text-muted-foreground">Also shared with others you can&apos;t change.</p>}
    </div>
  );
}
