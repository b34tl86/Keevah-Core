import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { reportEmailsQuery, scheduleKeys, stopReportEmail } from "@/features/reports/schedules/api";
import type { ReportEmail } from "@/features/reports/schedules/types";
import { cadenceText } from "@/features/reports/schedules/words";
import { ApiError, errorMessage } from "@/lib/errors";

/** The scheduled reports someone set up to email the signed-in person, in any organisation, and where they stop one. */
export function ReportEmailsSection() {
  const emails = useQuery(reportEmailsQuery());
  const queryClient = useQueryClient();
  const [stopping, setStopping] = useState<ReportEmail | null>(null);

  const stop = useMutation({
    // A 404 means it is already gone (someone changed the schedule): that is what was asked for.
    mutationFn: (row: ReportEmail) =>
      stopReportEmail(row.id).catch((error: unknown) => {
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }),
    onSuccess: () => setStopping(null),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.emails });
    },
  });

  const onOpenChange = (open: boolean) => {
    if (open || stop.isPending) return;
    setStopping(null);
    stop.reset();
  };

  return (
    <Section
      id="report-emails"
      title="Reports emailed to me"
      description="Reports someone set up to email you. Stop any you don't want."
    >
      {emails.isError ? (
        <ErrorState error={emails.error} title="Couldn't load your reports" onRetry={() => void emails.refetch()} />
      ) : emails.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          <Skeleton className="h-10" />
        </div>
      ) : emails.data.length === 0 ? (
        <p className="text-sm text-muted-foreground">No reports are emailed to you.</p>
      ) : (
        <ul aria-label="Reports emailed to me" className="divide-y">
          {emails.data.map((row) => (
            <li
              key={row.id}
              className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:gap-3"
            >
              <div className="min-w-0 flex-1 text-sm break-words">
                {row.template_name} · {cadenceText(row)} · from {row.owner_name} · {row.organisation}
              </div>
              <Button
                variant="outline"
                size="sm"
                className="shrink-0 self-start sm:self-auto"
                aria-label={`Stop getting ${row.template_name}`}
                onClick={() => {
                  stop.reset();
                  setStopping(row);
                }}
              >
                Stop
              </Button>
            </li>
          ))}
        </ul>
      )}

      <AlertDialog open={stopping !== null} onOpenChange={onOpenChange}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Stop getting {stopping?.template_name}</AlertDialogTitle>
            <AlertDialogDescription>{stopping?.owner_name} can add you again.</AlertDialogDescription>
          </AlertDialogHeader>
          {stop.isError && <FormError message={errorMessage(stop.error)} />}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={stop.isPending}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={stop.isPending}
              onClick={(e) => {
                e.preventDefault(); // stay open until it worked, so an error shows here
                if (stopping) stop.mutate(stopping);
              }}
            >
              {stop.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              Stop getting it
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  );
}
