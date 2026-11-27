// Settings → Privacy → Caller data requests (issue #37): find everything Keevah holds about one caller, download it
// as a file, erase it, and stop recording or transcribing their calls. callers.data_requests: Owners and Admins.
// Each place a caller's data can be comes from the API as a "source", so a new one (calendar bookings, recordings)
// shows here without a change.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon, SearchIcon, Trash2Icon, UserSearchIcon } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { ToneBadge } from "@/components/common/badges";
import { InfoTip } from "@/components/common/InfoTip";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { OrgGate } from "@/features/integrations/parts";
import { reportKeys } from "@/features/reports/api";
import { templateKeys } from "@/features/reports/templates";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatDateTime, pluralize } from "@/lib/format";
import {
  callerDataApi,
  looksLikeNumber,
  type CallerFound,
  type CallerSearch,
  type FoundSource,
  type NameMatch,
} from "./api";

export function CallerDataPage() {
  return (
    <OrgGate path="/settings/caller-data">
      {(tenantId) => <CallerData key={tenantId} tenantId={tenantId} />}
    </OrgGate>
  );
}

function CallerData({ tenantId }: { tenantId: number }) {
  const id = useId();
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  // The number the caller on screen was found by: export, erase and opt-out name them by it.
  const [number, setNumber] = useState<string | null>(null);
  const [result, setResult] = useState<CallerSearch | null>(null);

  const search = useMutation({
    mutationFn: (query: { number: string } | { name: string }) => callerDataApi.search(tenantId, query),
    meta: { handlesErrors: true },
    onSuccess: (found, query) => {
      setResult(found);
      setNumber("number" in query ? query.number : null);
      setProblem(null);
    },
    onError: (error) => {
      const field = error instanceof ApiError ? (error.fieldErrors.number ?? error.fieldErrors.name) : undefined;
      setProblem(field ?? errorMessage(error));
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const typed = text.trim();
    if (!typed) {
      setProblem("Enter a phone number or a name.");
      return;
    }
    search.mutate(looksLikeNumber(typed) ? { number: typed } : { name: typed });
  };
  const open = (picked: string) => {
    setText(picked);
    search.mutate({ number: picked });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Caller data requests"
        // The disclaimer has legal weight, so it stays in view with the page's description.
        description={
          <>
            When a caller asks what Keevah holds about them, or asks for it to be deleted: find everything about one
            caller, download it as a file, or erase it. Not legal advice: check how you handle these requests with your
            own adviser.
          </>
        }
        info="Every request is in the audit log, without the caller's number or name."
      />
      <Section id="find-caller" title="Find a caller">
        <form onSubmit={submit} noValidate className="flex flex-col gap-3 sm:flex-row sm:items-start">
          <Field data-invalid={problem ? true : undefined} className="sm:[&>*:not([data-slot=field-description])]:max-w-sm">
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor={`${id}-query`}>Phone number or name</FieldLabel>
              <InfoTip label="Phone number or name" id={`${id}-help`}>
                A number finds that caller, and any number merged into their contact. A name lists the numbers that gave it.
              </InfoTip>
            </div>
            <Input
              id={`${id}-query`}
              autoComplete="off"
              maxLength={80}
              placeholder="050 123 4567"
              value={text}
              aria-invalid={problem ? true : undefined}
              aria-describedby={problem ? `${id}-problem ${id}-help` : `${id}-help`}
              onChange={(e) => setText(e.target.value)}
            />
            {problem && <FieldError id={`${id}-problem`}>{problem}</FieldError>}
          </Field>
          {/* Level with the box: the label line (about 19px, the "?" doesn't make it taller), then the field's 8px gap. */}
          <Button type="submit" className="sm:mt-7" disabled={search.isPending}>
            <SearchIcon data-icon="inline-start" aria-hidden="true" />
            Search
          </Button>
        </form>
      </Section>

      {result?.matches && <NameMatches matches={result.matches} onOpen={open} />}
      {result?.caller && number && (
        <CallerFoundView
          tenantId={tenantId}
          number={number}
          caller={result.caller}
          onChanged={(caller) => setResult({ ...result, caller })}
          onErased={() => search.mutate({ number })}
        />
      )}
      {result && result.opt_outs > 0 && (
        <p className="text-xs text-muted-foreground">
          {`${pluralize(result.opt_outs, "number")} ${result.opt_outs === 1 ? "isn't" : "aren't"} recorded or transcribed here.`}
        </p>
      )}
    </div>
  );
}

function NameMatches({ matches, onOpen }: { matches: NameMatch[]; onOpen: (number: string) => void }) {
  return (
    <Section id="name-matches" title="Numbers that gave this name">
      {matches.length === 0 ? (
        <EmptyState icon={UserSearchIcon} title="No one found" description="No call or contact has that name. Try their phone number." />
      ) : (
        <Table aria-label="Numbers that gave this name">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead scope="col">Number</TableHead>
              <TableHead scope="col">Names given</TableHead>
              <TableHead scope="col" className="hidden sm:table-cell">
                Calls
              </TableHead>
              <TableHead scope="col" className="w-24">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {matches.map((m) => (
              <TableRow key={m.number}>
                <TableCell className="font-mono tabular-nums">{m.number}</TableCell>
                <TableCell className="whitespace-normal">{m.names.join(", ")}</TableCell>
                <TableCell className="hidden tabular-nums sm:table-cell">
                  {m.calls}
                  {m.last_call && <div className="text-xs text-muted-foreground">Last {formatDateTime(m.last_call)}</div>}
                </TableCell>
                <TableCell className="text-right">
                  <Button variant="outline" size="sm" onClick={() => onOpen(m.number)} aria-label={`Open ${m.number}`}>
                    Open
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Section>
  );
}

function CallerFoundView({
  tenantId,
  number,
  caller,
  onChanged,
  onErased,
}: {
  tenantId: number;
  number: string;
  caller: CallerFound;
  onChanged: (caller: CallerFound) => void;
  onErased: () => void;
}) {
  const id = useId();
  const total = caller.sources.reduce((sum, s) => sum + s.count, 0);
  const download = useMutation({
    mutationFn: () => callerDataApi.export(tenantId, number),
    meta: { handlesErrors: true },
    onSuccess: (data) => {
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const href = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = href;
      link.download = `caller-data-${data.request_id}.json`;
      link.click();
      URL.revokeObjectURL(href);
      toast.success("Downloaded");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const optOut = useMutation({
    mutationFn: (on: boolean) => callerDataApi.optOut(tenantId, number, on),
    meta: { handlesErrors: true },
    onSuccess: (found) => {
      onChanged(found);
      toast.success(found.opted_out ? "Their calls won't be recorded or transcribed" : "Their calls are transcribed again");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <>
      <Section
        id="caller"
        title={caller.numbers.join(", ")}
        description={total === 0 ? "Keevah holds nothing about this number." : undefined}
        action={
          <Button variant="outline" onClick={() => download.mutate()} disabled={download.isPending || total === 0}>
            <DownloadIcon data-icon="inline-start" aria-hidden="true" />
            Download (JSON)
          </Button>
        }
      >
        <div className="space-y-5">
          {(caller.on_call_now || caller.opted_out) && (
            <div className="flex flex-wrap gap-2">
              {caller.on_call_now && <ToneBadge tone="warning">On a call now</ToneBadge>}
              {caller.opted_out && <ToneBadge tone="info">Not recorded or transcribed</ToneBadge>}
            </div>
          )}
          {caller.sources.map((source) => (
            <SourceList key={source.key} source={source} />
          ))}
          <div className="flex flex-wrap items-center gap-3 border-t pt-4">
            <div className="flex flex-wrap items-center gap-1">
              <Button
                variant="outline"
                disabled={optOut.isPending}
                aria-describedby={`${id}-opt-out-help`}
                onClick={() => optOut.mutate(!caller.opted_out)}
              >
                {caller.opted_out ? "Record and transcribe this number again" : "Don't record or transcribe this number"}
              </Button>
              <InfoTip label="recording and transcribing this number" id={`${id}-opt-out-help`}>
                {caller.opted_out
                  ? "Calls from it keep only when they were and how they ended."
                  : "Calls from it would keep only when they were and how they ended, and it's never saved as a contact."}
              </InfoTip>
            </div>
          </div>
        </div>
      </Section>
      {total > 0 && <EraseCaller tenantId={tenantId} number={number} caller={caller} onErased={onErased} />}
    </>
  );
}

function SourceList({ source }: { source: FoundSource }) {
  const headingId = useId();
  const more = source.count - source.items.length;
  return (
    <section aria-labelledby={headingId} className="space-y-2">
      <h3 id={headingId} className="flex items-baseline gap-2 text-sm font-medium">
        {source.label}
        <span className="text-muted-foreground tabular-nums">{source.count === 0 ? "None" : source.count.toLocaleString()}</span>
      </h3>
      {source.summary && <p className="text-xs text-muted-foreground">{source.summary}</p>}
      {source.items.length > 0 && (
        <ul className="divide-y rounded-md border text-sm">
          {source.items.map((item, i) => (
            <li key={i} className="flex flex-col gap-1 px-3 py-2 sm:flex-row sm:items-center sm:gap-3">
              {item.when && <span className="w-40 shrink-0 text-muted-foreground tabular-nums">{formatDateTime(item.when)}</span>}
              <span className="min-w-0 break-words">
                {item.link ? (
                  <Link to={item.link} className="font-medium underline-offset-4 hover:underline">
                    {item.title}
                  </Link>
                ) : (
                  <span className="font-medium">{item.title}</span>
                )}
                {item.detail && <span className="text-muted-foreground"> · {item.detail}</span>}
                {item.kept && <span className="block text-xs text-muted-foreground">Kept: {item.kept}</span>}
              </span>
              {item.tags.length > 0 && (
                <span className="flex flex-wrap gap-1 sm:ml-auto">
                  {item.tags.map((tag) => (
                    <ToneBadge key={tag} tone="neutral">
                      {tag}
                    </ToneBadge>
                  ))}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {more > 0 && <p className="text-xs text-muted-foreground">And {more.toLocaleString()} more, all included in the download and the erase.</p>}
    </section>
  );
}

function EraseCaller({
  tenantId,
  number,
  caller,
  onErased,
}: {
  tenantId: number;
  number: string;
  caller: CallerFound;
  onErased: () => void;
}) {
  const id = useId();
  const [confirm, setConfirm] = useState("");
  const [optOut, setOptOut] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const kept = caller.sources.reduce((sum, s) => sum + s.kept, 0);
  const appointments = caller.sources.find((s) => s.key === "appointments")?.count ?? 0;
  const queryClient = useQueryClient();
  const erase = useMutation({
    mutationFn: () => callerDataApi.erase(tenantId, { number, confirm: confirm.trim(), opt_out: optOut }),
    meta: { handlesErrors: true },
    onSuccess: (done) => {
      const calls = done.erased.calls ?? 0;
      toast.success(`Erased ${pluralize(calls, "call")} and everything with them`);
      void queryClient.invalidateQueries({ queryKey: templateKeys.all }); // templates that saved this number went too
      void queryClient.invalidateQueries({ queryKey: reportKeys.exportsAll }); // and downloads (every ready one expired)
      setConfirm("");
      setProblem(null);
      onErased();
    },
    onError: (error) => {
      if (isStatus(error, 409)) setProblem(errorMessage(error));
      else setProblem(error instanceof ApiError ? (error.fieldErrors.confirm ?? error.message) : errorMessage(error));
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!confirm.trim()) {
      setProblem("Type the number to confirm.");
      return;
    }
    erase.mutate();
  };
  return (
    <Section
      id="erase-caller"
      title="Erase this caller's data"
      info="Dashboard and usage numbers don't change: they only count calls."
      description={
        <>
          Deletes their calls with the transcripts, summaries and messages, Keevah&apos;s record of their appointments,
          contacts saved from their calls, webhook deliveries about them and calls not saved yet. Audit lines that named
          them keep what happened, with the number and name blanked.
          {kept > 0 && ` ${pluralize(kept, "thing")} your staff added (marked Kept above) ${kept === 1 ? "stays" : "stay"}: remove ${kept === 1 ? "it" : "them"} by hand if needed.`}
          {appointments > 0 && " Their appointments stay in your organisation's calendar (Google or Outlook): delete them there too."}{" "}
          Copies already emailed, sent to other systems or in earlier backups aren&apos;t reachable from here. This
          can&apos;t be undone.
        </>
      }
    >
      <form onSubmit={submit} noValidate className="space-y-4">
        <Field data-invalid={problem ? true : undefined} className="sm:[&>*:not([data-slot=field-description])]:max-w-sm">
          <FieldLabel htmlFor={`${id}-confirm`}>Type the number to confirm</FieldLabel>
          <Input
            id={`${id}-confirm`}
            inputMode="tel"
            autoComplete="off"
            maxLength={40}
            placeholder={caller.numbers[0]}
            value={confirm}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `${id}-problem` : undefined}
            onChange={(e) => setConfirm(e.target.value)}
          />
          {problem && <FieldError id={`${id}-problem`}>{problem}</FieldError>}
        </Field>
        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id={`${id}-opt-out`}
            className="mt-0.5"
            checked={optOut || caller.opted_out}
            disabled={caller.opted_out}
            onCheckedChange={(checked) => setOptOut(checked === true)}
          />
          <FieldLabel htmlFor={`${id}-opt-out`} className="cursor-pointer">
            Don&apos;t record or transcribe this number from now on
          </FieldLabel>
        </Field>
        <Button type="submit" variant="destructive" disabled={erase.isPending}>
          <Trash2Icon data-icon="inline-start" aria-hidden="true" />
          Erase this caller&apos;s data
        </Button>
      </form>
    </Section>
  );
}
