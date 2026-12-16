import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MonitorSmartphoneIcon } from "lucide-react";
import { toast } from "sonner";
import { ToneBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { formatDateTime, pluralize } from "@/lib/format";
import { accountApi, accountKeys, sessionsQuery, type DeviceSession } from "./api";

const deviceName = (s: DeviceSession) => s.device ?? "Unknown device";

export function DevicesSection() {
  const sessions = useQuery(sessionsQuery());
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const others = (sessions.data ?? []).filter((s) => !s.current).length;

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
    void queryClient.invalidateQueries({ queryKey: accountKeys.activity });
  };

  const signOutOthers = useMutation({
    mutationFn: accountApi.signOutOtherDevices,
    onSuccess: ({ ended }) => {
      toast.success(ended ? `Signed out ${pluralize(ended, "other device")}.` : "No other devices were signed in.");
      refresh();
    },
  });

  // Errors (a 404 when that device has already gone) fall through to the app-wide toast.
  const signOutOne = useMutation({
    mutationFn: (s: DeviceSession) => accountApi.signOutDevice(s.id),
    onSuccess: (_result, s) => toast.success(`Signed out ${deviceName(s)}.`),
    onSettled: refresh,
  });

  const onSignOutOthers = async () => {
    const ok = await confirm({
      title: "Sign out your other devices?",
      description: "Anyone using your account on another browser or phone will have to sign in again.",
      confirmLabel: "Sign out other devices",
      destructive: true,
    });
    if (ok) signOutOthers.mutate();
  };

  const onSignOutOne = async (s: DeviceSession) => {
    const ok = await confirm({
      title: `Sign out ${deviceName(s)}?`,
      description: "That device will need to sign in again.",
      confirmLabel: "Sign out",
      destructive: true,
    });
    if (ok) signOutOne.mutate(s);
  };

  return (
    <Section
      id="devices"
      title="Signed-in devices"
      info="Where your account is signed in. If you don't recognise a device, sign it out and change your password."
      action={
        <Button
          variant="outline"
          size="sm"
          disabled={others === 0 || signOutOthers.isPending}
          onClick={() => void onSignOutOthers()}
        >
          {signOutOthers.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Sign out other devices
        </Button>
      }
    >
      {sessions.isError ? (
        <ErrorState error={sessions.error} title="Couldn't load your devices" onRetry={() => void sessions.refetch()} />
      ) : sessions.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : (
        <ul aria-label="Signed-in devices" className="divide-y">
          {sessions.data.map((s) => {
            const name = deviceName(s);
            const pending = signOutOne.isPending && signOutOne.variables?.id === s.id;
            return (
              <li key={s.id} className="flex items-center gap-3.5 py-3 first:pt-0 last:pb-0">
                <div
                  aria-hidden="true"
                  className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"
                >
                  <MonitorSmartphoneIcon className="size-4" />
                </div>
                <div className="min-w-0 flex-1 text-sm">
                  <div className="font-medium break-words">
                    {name}
                    {s.current && (
                      <>
                        <span aria-hidden="true" className="font-normal text-muted-foreground">
                          {" · "}
                        </span>
                        <span className="font-normal text-muted-foreground">This browser</span>
                        <ToneBadge tone="success" className="ml-2 align-middle">
                          Current
                        </ToneBadge>
                      </>
                    )}
                  </div>
                  <div className="text-muted-foreground tabular-nums">
                    Signed in {formatDateTime(s.created_at)} · last active {formatDateTime(s.last_used_at)}
                    {s.ip && ` · ${s.ip}`}
                  </div>
                </div>
                {!s.current && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="shrink-0"
                    disabled={pending}
                    aria-label={`Sign out ${name}`}
                    onClick={() => void onSignOutOne(s)}
                  >
                    {pending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                    Sign out
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}
