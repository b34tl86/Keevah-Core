// On the Departments page: each department can play its own waiting audio, or the organisation's (the default). It's
// what callers hear, so it needs "Edit reception settings", like the organisation's own waiting audio.
import { useQuery } from "@tanstack/react-query";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { Link } from "react-router";
import { Checkbox } from "@/components/ui/checkbox";
import { NativeSelect } from "@/components/ui/native-select";
import type { Tenant } from "@/types/api";
import { departmentChoices, WAITING_TRACKS, type DepartmentWaitingValue, type SettingsValues } from "../settings-form";
import { SettingsSection } from "../SettingsSection";
import { useSettingsHref } from "../use-settings-href";
import { waitingAudioQuery } from "./api";

const SAME: DepartmentWaitingValue = { audio: "", messages: true };

export function DepartmentWaitingSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const rows = useWatch({ control: form.control, name: "departments" }) ?? [];
  const own = useWatch({ control: form.control, name: "waiting_departments" }) ?? {};
  const audio = useQuery(waitingAudioQuery(tenant.id));
  const music = (audio.data?.files ?? []).filter((f) => f.kind === "music");
  const names = departmentChoices(rows);
  const href = useSettingsHref("/settings/waiting-audio");

  const change = (name: string, next: DepartmentWaitingValue) => {
    const all = { ...form.getValues("waiting_departments") };
    if (next.audio) all[name] = next;
    else delete all[name];
    form.setValue("waiting_departments", all, { shouldDirty: true });
  };

  return (
    <SettingsSection
      id="department-waiting"
      title="Waiting audio by department"
      description={
        <>
          What callers waiting for each department hear. Most use the organisation&apos;s, set in{" "}
          <Link to={href}>Waiting audio</Link>.
        </>
      }
    >
      {names.length === 0 ? (
        <p className="text-sm text-muted-foreground">Add a department above first.</p>
      ) : (
        <ul className="divide-y">
          {names.map((name) => {
            const value = own[name] ?? SAME;
            const id = `department-waiting-${name}`;
            const said = name.replace(/_/g, " ");
            return (
              <li key={name} className="grid gap-2 py-3 first:pt-0 last:pb-0 sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)] sm:items-start sm:gap-4">
                <label htmlFor={id} className="pt-1.5 text-sm font-medium break-words">
                  {said}
                </label>
                <div className="grid gap-2">
                  <NativeSelect id={id} value={value.audio} onChange={(event) => change(name, { ...value, audio: event.target.value })}>
                    <option value="">The organisation&apos;s waiting audio</option>
                    <option value="tone">Hold tone</option>
                    <optgroup label="Built-in music">
                      {WAITING_TRACKS.map((t) => (
                        <option key={t.id} value={`music:${t.id}`}>
                          {t.name}
                        </option>
                      ))}
                    </optgroup>
                    {music.length > 0 && (
                      <optgroup label="Your uploads">
                        {music.map((f) => (
                          <option key={f.id} value={`custom:${f.id}`}>
                            {f.name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                    {/* A saved upload that's no longer listed (still loading, say) keeps its place. */}
                    {value.audio.startsWith("custom:") && !music.some((f) => `custom:${f.id}` === value.audio) && (
                      <option value={value.audio}>An upload</option>
                    )}
                    <option value="silence">Silence (not recommended)</option>
                  </NativeSelect>
                  {value.audio && (
                    <div className="flex items-start gap-3">
                      <Checkbox
                        id={`${id}-messages`}
                        className="mt-0.5"
                        checked={value.messages}
                        onCheckedChange={(checked) => change(name, { ...value, messages: checked === true })}
                      />
                      <label htmlFor={`${id}-messages`} className="cursor-pointer text-sm">
                        Play the waiting messages between it
                      </label>
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </SettingsSection>
  );
}
