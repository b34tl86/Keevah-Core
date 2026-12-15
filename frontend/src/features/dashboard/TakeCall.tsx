// "Take call" on a call in progress (issue #17): Keeva tells the caller she's putting them through, the person's own
// extension rings while the caller holds, and they're connected once it's answered. Nobody answers: Keeva takes a
// message. Someone without an extension here is asked for one first, then the call is taken.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PhoneIncomingIcon } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ME_KEY } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { accountApi } from "@/features/account/api";
import { EXTENSION_RE } from "@/features/members/api";
import { request } from "@/lib/api";
import { ApiError, errorMessage } from "@/lib/errors";
import type { LiveCall, LiveCallOptions } from "@/types/api";
import { liveCallOptionsQuery } from "./api";

/** The ring time plus Keeva's handover line and the bridge: the backend answers once it knows. */
const TAKE_TIMEOUT_MS = 180_000;

interface TakeResult {
  result: "put_through" | "no_answer";
  extension: string;
}

const takeCall = (call: LiveCall) =>
  request<TakeResult>(`/api/live-calls/${encodeURIComponent(call.call_uuid)}/take`, {
    method: "POST",
    query: { tenant_id: call.tenant_id },
    timeoutMs: TAKE_TIMEOUT_MS,
  });

/** Shown when the organisation allows live transfers and this person may take calls there (calls.take). `compact` is
 * the phone strip: one 44px "Take" button, and nothing at all when an extension would have to be asked for first. */
export function TakeCall({ call, compact = false }: { call: LiveCall; compact?: boolean }) {
  const id = useId();
  const queryClient = useQueryClient();
  const optionsQuery = liveCallOptionsQuery(call.tenant_id);
  const options = useQuery(optionsQuery);
  const [asking, setAsking] = useState(false);
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const take = useMutation({
    mutationFn: () => takeCall(call),
    meta: { handlesErrors: true },
    onSuccess: ({ result, extension }) => {
      if (result === "put_through") toast.success(`The caller is through to you on extension ${extension}`);
      else toast.info(`Your phone (ext ${extension}) wasn't answered. Keeva is back with the caller and will take a message.`);
    },
    onError: (e) => {
      // The compact button has no form to ask in: say so, and leave the button usable.
      if (!compact && e instanceof ApiError && e.code === "no_extension") {
        setAsking(true);
        return;
      }
      toast.error(errorMessage(e));
    },
  });

  const saveAndTake = useMutation({
    mutationFn: (extension: string) => accountApi.updateExtension(call.tenant_id, extension),
    meta: { handlesErrors: true },
    onSuccess: (me, extension) => {
      queryClient.setQueryData(ME_KEY, me);
      queryClient.setQueryData<LiveCallOptions>(optionsQuery.queryKey, (old) => (old ? { ...old, extension } : old));
      setAsking(false);
      take.mutate();
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const opts = options.data;
  if (!opts?.can_take) return null;
  const extension = opts.extension;
  const someoneElse = Boolean(call.taken_by) && !take.isPending;
  if (compact && !extension) return null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const wanted = value.trim();
    if (!EXTENSION_RE.test(wanted)) {
      setError(wanted ? "Use digits only, like 204." : "Enter your extension.");
      return;
    }
    setError(null);
    saveAndTake.mutate(wanted);
  };

  if (asking && !compact) {
    return (
      <form onSubmit={submit} noValidate className="grid gap-3 rounded-lg border p-3">
        <Field data-invalid={!!error}>
          <FieldLabel htmlFor={`${id}-extension`}>Your extension</FieldLabel>
          <Input
            id={`${id}-extension`}
            inputMode="numeric"
            autoComplete="off"
            autoFocus
            className="max-w-40"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-invalid={!!error}
            aria-describedby={`${id}-hint${error ? ` ${id}-error` : ""}`}
          />
          <FieldDescription id={`${id}-hint`}>
            Keeva rings it to put the caller through to you. It's saved on My account for next time.
          </FieldDescription>
          <FieldError id={`${id}-error`}>{error}</FieldError>
        </Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={saveAndTake.isPending}>
            {saveAndTake.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Save and take call
          </Button>
          <Button type="button" variant="outline" onClick={() => setAsking(false)}>
            Cancel
          </Button>
        </div>
      </form>
    );
  }

  if (compact) {
    return (
      <Button type="button" variant="secondary" className="min-h-11 shrink-0 px-4" disabled={take.isPending || someoneElse || call.status === "transferring"} onClick={() => take.mutate()}>
        {take.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : null}
        Take
      </Button>
    );
  }

  return (
    <div className="space-y-2">
      <Button
        type="button"
        data-action="take"
        title={extension ? `Rings your phone, ext ${extension}` : undefined}
        className="w-full sm:w-auto"
        disabled={take.isPending || someoneElse || call.status === "transferring"}
        onClick={() => (extension ? take.mutate() : setAsking(true))}
      >
        {take.isPending ? (
          <Spinner data-icon="inline-start" aria-hidden="true" />
        ) : (
          <PhoneIncomingIcon data-icon="inline-start" aria-hidden="true" />
        )}
        {take.isPending ? `Ringing your phone (ext ${extension})…` : "Take call"}
      </Button>
      <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
        {take.isPending ? "Keeva has told the caller she's putting them through. Answer your phone to take the call." : null}
      </p>
    </div>
  );
}
