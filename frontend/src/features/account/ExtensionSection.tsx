// "My extension in <organisation>": the person's own phone in each organisation they use, which Take call rings on the
// dashboard. An extension belongs to one organisation's phone system, so each has its own. Members only.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ME_KEY, useUser } from "@/auth/auth";
import { Section } from "@/components/common/Section";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { EXTENSION_RE } from "@/features/members/api";
import { errorMessage } from "@/lib/errors";
import type { MembershipSummary } from "@/types/api";
import { accountApi } from "./api";

export function ExtensionSection() {
  const me = useUser();
  if (me.is_super_admin || me.memberships.length === 0) return null;
  return (
    <Section
      id="extension"
      title="Your extension"
      info="Your own phone on each organisation's phone system. When you press Take call on a call in progress, Keeva rings it."
    >
      <div className="grid gap-5">
        {me.memberships.map((m) => (
          <ExtensionField key={m.tenant_id} membership={m} />
        ))}
      </div>
    </Section>
  );
}

function ExtensionField({ membership }: { membership: MembershipSummary }) {
  const id = useId();
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  const queryClient = useQueryClient();
  const [value, setValue] = useState(membership.extension ?? "");
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (extension: string | null) => accountApi.updateExtension(membership.tenant_id, extension),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(ME_KEY, updated);
      void queryClient.invalidateQueries({ queryKey: ["live-call-options"] });
      toast.success(`Extension saved for ${membership.tenant_name}.`);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const extension = value.trim();
    if (extension && !EXTENSION_RE.test(extension)) {
      setError("Use digits only, like 204.");
      return;
    }
    setError(null);
    save.mutate(extension || null);
  };
  const changed = value.trim() !== (membership.extension ?? "");
  return (
    <form onSubmit={submit} noValidate>
      <Field data-invalid={!!error}>
        <FieldLabel htmlFor={id}>{`My extension in ${membership.tenant_name}`}</FieldLabel>
        <div className="flex flex-wrap items-start gap-2">
          <Input
            id={id}
            inputMode="numeric"
            autoComplete="off"
            className="max-w-40"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-invalid={!!error}
            aria-describedby={`${id}-hint${error ? ` ${id}-error` : ""}`}
          />
          <Button type="submit" variant="outline" className={phoneButton} disabled={!changed || save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Save
          </Button>
        </div>
        <FieldDescription id={`${id}-hint`}>Digits only. Leave it blank if you don't take calls there.</FieldDescription>
        <FieldError id={`${id}-error`}>{error}</FieldError>
      </Field>
    </form>
  );
}
