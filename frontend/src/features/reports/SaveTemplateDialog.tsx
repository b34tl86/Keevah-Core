// One dialog for the three ways a template is made or changed: save the report on screen, clone a colleague's, or
// change who one is shared with. It stays open, and takes no second press, until the server has answered.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { ApiError, errorMessage } from "@/lib/errors";
import { ShareFields } from "./ShareFields";
import {
  cloneTemplate, saveTemplate, shareTemplate, templateHref, templateKeys, type ReportTemplate, type ShareOptions, type Shares,
  type TemplateCreate, type TemplateSummary,
} from "./templates";

const NAME_MAX = 80;
const nameSchema = z.object({
  name: z.string().trim().min(1, "Give the template a name.").max(NAME_MAX, `Use ${NAME_MAX} characters or fewer.`),
});
const noFields = z.object({ name: z.string().optional() });
type Values = { name?: string };
const PRIVATE: Shares = { roles: [], departments: [] };

type Mode =
  | {
      mode: "save";
      /** The report as shown: its key, filters (without the organisation) and order. */
      draft: Omit<TemplateCreate, "name" | "shares">;
      /** Null when this person can't share here. */
      options: ShareOptions | null;
      /** An operator who isn't working in one organisation: what they save is private. */
      acrossOrganisations: boolean;
    }
  | { mode: "clone"; template: TemplateSummary }
  | { mode: "share"; template: ReportTemplate; options: ShareOptions; onShared: () => void };

export type SaveTemplateDialogProps = Mode & {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The organisation an operator named; null otherwise, and the request names the tab's own. */
  tenantId: number | null;
};

const TITLES = { save: "Save as template", clone: "Clone template" } as const;

/** Ruling 1: the server never saves these (templates.NOT_SAVED), so a template would run without them. */
const unsavedSearches = (f: TemplateCreate["filters"]) =>
  ((f.number_list as string[] | undefined) ?? []).length > 0 || !!f.caller_name || !!f.caller_company || !!f.caller_reference;
const PRIMARY = { save: "Save template", clone: "Clone", share: "Save sharing" } as const;

export function SaveTemplateDialog(props: SaveTemplateDialogProps) {
  const { open, onOpenChange } = props;
  const [pending, setPending] = useState(false);
  return (
    <Dialog open={open} onOpenChange={(next) => (next || !pending) && onOpenChange(next)}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <TemplateForm {...props} onPending={setPending} />
      </DialogContent>
    </Dialog>
  );
}

function TemplateForm(props: SaveTemplateDialogProps & { onPending: (pending: boolean) => void }) {
  const { tenantId, onOpenChange, onPending } = props;
  const id = useId();
  const nameId = `${id}-name`;
  const user = useUser();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const [shares, setShares] = useState<Shares>(props.mode === "share" ? (props.template.shares ?? PRIVATE) : PRIVATE);
  const inFlight = useRef(false); // a second press can arrive before the first one's render disables the button
  const hasName = props.mode !== "share";
  const form = useForm<Values>({
    resolver: zodResolver(hasName ? nameSchema : noFields),
    mode: "onTouched",
    defaultValues: { name: props.mode === "clone" ? Array.from(`Copy of ${props.template.name}`).slice(0, NAME_MAX).join("") : "" },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (name: string): Promise<ReportTemplate> => {
      if (props.mode === "save") return saveTemplate({ ...props.draft, name, shares: props.options ? shares : PRIVATE }, tenantId);
      if (props.mode === "clone") return cloneTemplate(props.template.id, name, tenantId);
      return shareTemplate(props.template.id, shares, tenantId);
    },
    meta: { handlesErrors: true },
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      if (props.mode === "share") {
        queryClient.setQueryData(templateKeys.one(result.id, tenantId), result);
        props.onShared();
        onOpenChange(false);
      } else {
        void navigate(templateHref(result, user.is_super_admin));
      }
    },
    onError: (error) => {
      inFlight.current = false;
      onPending(false);
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, ["name"]));
      } else {
        setFormError(errorMessage(error)); // 403, 409 and a 422 about the shares
      }
    },
  });

  const send = (values: Values) => {
    if (inFlight.current) return;
    inFlight.current = true;
    onPending(true);
    setFormError(null);
    mutation.mutate(values.name ?? "");
  };

  const busy = mutation.isPending;
  const title = props.mode === "share" ? `Share ${props.template.name}` : TITLES[props.mode];
  const options = props.mode === "save" || props.mode === "share" ? props.options : null;

  return (
    <form onSubmit={(event) => void form.handleSubmit(send)(event)} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle className="wrap-anywhere">{title}</DialogTitle>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        {hasName && (
          <Field data-invalid={!!errors.name}>
            <FieldLabel htmlFor={nameId}>Name</FieldLabel>
            <Input
              id={nameId}
              autoComplete="off"
              autoFocus
              aria-invalid={!!errors.name}
              aria-describedby={errors.name ? `${nameId}-error` : undefined}
              {...form.register("name")}
            />
            <FieldError id={`${nameId}-error`}>{errors.name?.message}</FieldError>
          </Field>
        )}
        {props.mode === "save" && options && (
          <div className="space-y-2">
            <p className="text-sm font-medium">Share with (optional)</p>
            <ShareFields options={options} value={shares} onChange={setShares} disabled={busy} />
          </div>
        )}
        {props.mode === "save" && unsavedSearches(props.draft.filters) && (
          <p className="text-sm text-muted-foreground">
            Caller number lists and caller name, company and reference searches aren't saved with a template.
          </p>
        )}
        {props.mode === "save" && !options && props.acrossOrganisations && (
          <p className="text-sm text-muted-foreground">Templates saved across all organisations are private.</p>
        )}
        {props.mode === "share" && (
          <ShareFields options={props.options} value={shares} onChange={setShares} disabled={busy}
            hasOthers={props.template.has_other_shares === true} />
        )}
      </FieldGroup>

      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          {busy && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {busy ? "Saving…" : PRIMARY[props.mode]}
        </Button>
      </DialogFooter>
    </form>
  );
}
