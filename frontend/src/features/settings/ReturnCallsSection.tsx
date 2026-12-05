import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { TriangleAlertIcon } from "lucide-react";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { InfoTip } from "@/components/common/InfoTip";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { returnCallsQuery, tenantApi, tenantKeys } from "@/features/tenants/api";
import { cn } from "@/lib/utils";
import { formatDateTime, parseUtc } from "@/lib/format";
import type { ReturnCallStatus, Tenant } from "@/types/api";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

/** "just now", "5 minutes ago", "2 hours ago"; the date once it is older than a day. */
function relativeTime(value: string | null): string {
  const at = parseUtc(value);
  if (!at) return "never";
  const minutes = Math.max(0, Math.round((Date.now() - at.getTime()) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} ${minutes === 1 ? "minute" : "minutes"} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} ${hours === 1 ? "hour" : "hours"} ago`;
  return formatDateTime(value);
}

/** The line under the switch: where the connection to the phone system's call records is. */
function stateLine(status: ReturnCallStatus): string | null {
  switch (status.state) {
    case "connected":
      return `Connected · last record ${relativeTime(status.last_event_at)}`;
    case "reconnecting":
      return "Reconnecting to the phone system…";
    case "connecting":
      return "Connecting…";
    case "stopped":
      return status.detail ?? "Stopped.";
    default:
      return null;
  }
}

/** Callers who ring back a colleague's missed call are put through to that colleague (#58). */
export function ReturnCallsSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const on = useWatch({ control: form.control, name: "return_calls_enabled" }) ?? false;
  const error = form.formState.errors.return_calls_enabled?.message;
  const queryClient = useQueryClient();
  // Only a saved "on" has a connection to report on.
  const saved = tenant.return_calls_enabled === true;
  const status = useQuery({ ...returnCallsQuery(tenant.id), enabled: saved });
  const focusStatus = useRef(false);
  const reconnect = useMutation({
    mutationFn: () => tenantApi.reconnectReturnCalls(tenant.id),
    onSuccess: (next) => queryClient.setQueryData(tenantKeys.returnCalls(tenant.id), next),
    onError: () => {
      focusStatus.current = false; // nothing is going to move focus: the button is still there
    },
  });
  const data = saved ? status.data : undefined;
  const line = data ? stateLine(data) : null;
  // Reconnect removes its own button once the state moves on: keep focus on the status line then, not the page.
  const statusRef = useRef<HTMLSpanElement>(null);
  const showReconnect = data?.state === "stopped";
  useEffect(() => {
    if (focusStatus.current && !showReconnect && !reconnect.isPending) {
      focusStatus.current = false;
      statusRef.current?.focus();
    }
  }, [showReconnect, reconnect.isPending, line]);

  return (
    <SettingsSection
      id="return-calls"
      title="Return calls"
      description="When a colleague rings someone and isn't answered, and that person rings back, Keeva offers to put them through to the colleague."
      info="Only missed outbound calls count, and Keevah keeps them for 72 hours."
    >
      <div className="grid gap-6">
        <Field orientation="horizontal" data-invalid={!!error} className="items-start gap-3">
          <Checkbox
            id="return-calls-enabled"
            className="mt-0.5"
            checked={on}
            aria-invalid={!!error}
            aria-describedby={describedBy("return-calls-enabled-description", error && "return-calls-enabled-error")}
            onCheckedChange={(checked) => form.setValue("return_calls_enabled", checked === true, { shouldDirty: true })}
          />
          <div className="grid gap-1">
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="return-calls-enabled" className="cursor-pointer">
                Put callers returning a missed call through to the colleague who rang them
              </FieldLabel>
              <InfoTip label="Return calls" id="return-calls-enabled-tip">
                Keeva asks the caller whether they are returning a call, then does a warm transfer to that colleague, or
                takes their message.
              </InfoTip>
            </div>
            <FieldDescription id="return-calls-enabled-description">
              On your Yeastar S-Series, the manager user Keevah uses needs read access to call records
            </FieldDescription>
            <FieldError id="return-calls-enabled-error">{error}</FieldError>
          </div>
        </Field>

        {saved && (
          <div className="grid gap-2" aria-live="polite">
            {line && (
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <span
                  ref={statusRef}
                  tabIndex={-1}
                  className={cn("outline-none", data?.state === "stopped" ? "text-tone-danger-fg" : "text-muted-foreground")}
                >
                  {line}
                </span>
                {data?.state === "stopped" && (
                  <Button type="button" variant="outline" size="sm" aria-disabled={reconnect.isPending || undefined}
                    onClick={() => {
                      if (reconnect.isPending) return;
                      focusStatus.current = true;
                      reconnect.mutate();
                    }}
                  >
                    {reconnect.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                    Reconnect
                  </Button>
                )}
              </div>
            )}
            {reconnect.isError && (
              <p role="alert" className="text-sm text-tone-danger-fg">
                Couldn&apos;t reconnect. Try again in a moment.
              </p>
            )}
            {data?.no_records_warning && (
              <div
                role="status"
                className="flex items-start gap-2 rounded-md border border-tone-warning-fg/30 bg-tone-warning-bg p-3 text-sm text-tone-warning-fg"
              >
                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <p>{data.no_records_warning}</p>
              </div>
            )}
          </div>
        )}

        {on && (
          <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
            <FieldLabel htmlFor="return-calls-window">Look back</FieldLabel>
            <NativeSelect
              id="return-calls-window"
              aria-describedby="return-calls-window-description"
              {...form.register("return_calls_window_hours")}
            >
              <option value="24">24 hours</option>
              <option value="48">48 hours</option>
              <option value="72">72 hours</option>
            </NativeSelect>
            <FieldDescription id="return-calls-window-description">
              How long after a missed call a caller ringing back still counts as returning it.
            </FieldDescription>
          </Field>
        )}
      </div>
    </SettingsSection>
  );
}
