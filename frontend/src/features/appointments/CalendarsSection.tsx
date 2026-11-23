// The organisation's connected calendars: connect one (the browser goes to Google or Microsoft and comes back to
// /calendar/callback), reconnect one that stopped working, or disconnect one.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PlusIcon, TriangleAlertIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { StateWord } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { Section } from "@/components/common/Section";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import {
  appointmentApi,
  appointmentKeys,
  ownerLine,
  PROVIDER_LABELS,
  type Calendar,
  type CalendarOwnerKind,
  type CalendarProvider,
  type Calendars,
} from "./api";
import { leaveFor } from "./redirect";

const PROVIDERS: CalendarProvider[] = ["google", "microsoft"];

export function CalendarsSection({ tenantId, data }: { tenantId: number; data: Calendars }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [connecting, setConnecting] = useState(false);
  const available = PROVIDERS.filter((p) => data.providers[p]);

  const reconnect = useMutation({
    mutationFn: (calendar: Calendar) =>
      appointmentApi.connect(tenantId, {
        provider: calendar.provider,
        owner_kind: calendar.owner_kind,
        owner_name: calendar.owner_name,
        reconnect_id: calendar.id,
      }),
    meta: { handlesErrors: true },
    onSuccess: ({ authorize_url }) => leaveFor(authorize_url),
    onError: (error) => toast.error(errorMessage(error)),
  });

  const disconnect = useMutation({
    mutationFn: (calendar: Calendar) => appointmentApi.disconnect(tenantId, calendar.id),
    meta: { handlesErrors: true },
    onSuccess: (_data, calendar) => toast.success(`${calendar.label} disconnected`),
    onError: (error) => {
      if (!isStatus(error, 404)) toast.error(errorMessage(error));
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: appointmentKeys.calendars(tenantId) });
      void queryClient.invalidateQueries({ queryKey: appointmentKeys.settings(tenantId) });
    },
  });

  const onDisconnect = async (calendar: Calendar) => {
    const ok = await confirm({
      title: `Disconnect ${calendar.label}?`,
      description:
        "Keevah stops booking into this calendar. Appointments already in it stay there. Appointment types that book into it need another calendar.",
      confirmLabel: "Disconnect",
      destructive: true,
    });
    if (ok) disconnect.mutate(calendar);
  };

  const notSetUp = (
    <p className="max-w-prose text-sm text-muted-foreground">
      Calendar connections aren&apos;t set up on this server yet. A super admin sets them up in{" "}
      {user.is_super_admin ? <Link to="/settings/calendar-apps">Settings → Calendar apps</Link> : "Settings → Calendar apps"}.
    </p>
  );

  return (
    <Section
      id="calendars"
      title="Calendars"
      info="The calendars Keevah checks for free time and books appointments into."
      action={
        available.length > 0 && (
          <Button type="button" variant="outline" size="sm" onClick={() => setConnecting(true)}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Connect a calendar
          </Button>
        )
      }
    >
      <div className="space-y-4">
        {available.length === 0 && notSetUp}
        {data.calendars.length === 0 ? (
          <p className="text-sm text-muted-foreground">No calendars connected yet.</p>
        ) : (
          <ul aria-label="Connected calendars" className="divide-y rounded-lg border">
            {data.calendars.map((calendar) => (
              <li key={calendar.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 p-3">
                {/* The name and account keep at least 16rem; in a narrow column the status and buttons move under them. */}
                <div className="min-w-0 flex-[1_1_16rem] space-y-0.5">
                  <p className="font-medium wrap-break-word">{calendar.label}</p>
                  <p className="text-sm wrap-break-word text-muted-foreground">
                    {PROVIDER_LABELS[calendar.provider] ?? calendar.provider}
                    {calendar.account && <> · {calendar.account}</>} · {ownerLine(calendar)}
                  </p>
                  {calendar.status === "reconnect" && (
                    <p className="flex items-start gap-1.5 text-sm text-tone-warning-fg">
                      <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                      This calendar stopped working. Reconnect it so Keevah can book into it again.
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <StateWord tone={calendar.status === "connected" ? "success" : "warning"} className="text-sm">
                    {calendar.status === "connected" ? "Connected" : "Needs reconnecting"}
                  </StateWord>
                  <div className="flex gap-2">
                    {calendar.status === "reconnect" && (
                      <Button
                        type="button"
                        size="sm"
                        disabled={reconnect.isPending}
                        onClick={() => reconnect.mutate(calendar)}
                        aria-label={`Reconnect ${calendar.label}`}
                      >
                        {reconnect.isPending && reconnect.variables?.id === calendar.id && (
                          <Spinner data-icon="inline-start" aria-hidden="true" />
                        )}
                        Reconnect
                      </Button>
                    )}
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={disconnect.isPending}
                      onClick={() => void onDisconnect(calendar)}
                      aria-label={`Disconnect ${calendar.label}`}
                    >
                      Disconnect
                    </Button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <Dialog open={connecting} onOpenChange={setConnecting}>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
          {connecting && <ConnectForm tenantId={tenantId} data={data} available={available} />}
        </DialogContent>
      </Dialog>
    </Section>
  );
}

function ConnectForm({
  tenantId,
  data,
  available,
}: {
  tenantId: number;
  data: Calendars;
  available: CalendarProvider[];
}) {
  const id = useId();
  const [provider, setProvider] = useState<CalendarProvider>(available[0] ?? "google");
  const [ownerKind, setOwnerKind] = useState<CalendarOwnerKind>("organisation");
  const [ownerName, setOwnerName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const names = ownerKind === "department" ? data.owners.departments : ownerKind === "person" ? data.owners.people : [];
  const chosenName = names.includes(ownerName) ? ownerName : (names[0] ?? "");

  const connect = useMutation({
    mutationFn: () =>
      appointmentApi.connect(tenantId, {
        provider,
        owner_kind: ownerKind,
        owner_name: ownerKind === "organisation" ? null : chosenName,
      }),
    meta: { handlesErrors: true },
    // Off to Google or Microsoft; the button keeps spinning until the page goes.
    onSuccess: ({ authorize_url }) => leaveFor(authorize_url),
    onError: (e) => setError(errorMessage(e)),
  });

  const missing = ownerKind !== "organisation" && names.length === 0;
  const busy = connect.isPending || connect.isSuccess;
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        // The dialog sits inside the settings form in React's tree: don't let this submit save that too.
        event.stopPropagation();
        if (missing) return;
        setError(null);
        connect.mutate();
      }}
    >
      <DialogHeader>
        <DialogTitle>Connect a calendar</DialogTitle>
        <DialogDescription>
          You&apos;ll sign in to {available.length === 1 ? PROVIDER_LABELS[available[0]!] : "Google or Microsoft"} and
          allow Keevah to see free time and add events, then come back here.
        </DialogDescription>
      </DialogHeader>

      <FormError message={error} />

      <FieldGroup>
        {available.length > 1 && (
          <Field>
            <FieldLabel htmlFor={`${id}-provider`}>Calendar service</FieldLabel>
            <NativeSelect
              id={`${id}-provider`}
              value={provider}
              onChange={(e) => setProvider(e.target.value as CalendarProvider)}
            >
              {available.map((p) => (
                <option key={p} value={p}>
                  {PROVIDER_LABELS[p]}
                </option>
              ))}
            </NativeSelect>
          </Field>
        )}
        <Field>
          <FieldLabel htmlFor={`${id}-owner`}>Whose calendar</FieldLabel>
          <NativeSelect
            id={`${id}-owner`}
            value={ownerKind}
            onChange={(e) => setOwnerKind(e.target.value as CalendarOwnerKind)}
          >
            <option value="organisation">The organisation&apos;s</option>
            <option value="department">A department&apos;s</option>
            <option value="person">A person&apos;s</option>
          </NativeSelect>
        </Field>
        {ownerKind !== "organisation" && (
          <Field>
            <FieldLabel htmlFor={`${id}-name`}>{ownerKind === "department" ? "Department" : "Person"}</FieldLabel>
            {missing ? (
              <FieldDescription id={`${id}-name`}>
                {ownerKind === "department"
                  ? "No departments yet. Add them in Settings → Departments."
                  : "No staff yet. Add them in Settings → Staff directory."}
              </FieldDescription>
            ) : (
              <NativeSelect id={`${id}-name`} value={chosenName} onChange={(e) => setOwnerName(e.target.value)}>
                {names.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </NativeSelect>
            )}
          </Field>
        )}
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={busy || missing}>
          {busy && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {busy ? `Opening ${PROVIDER_LABELS[provider]}…` : `Continue to ${PROVIDER_LABELS[provider]}`}
        </Button>
      </DialogFooter>
    </form>
  );
}
