import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type Ref } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { ME_KEY } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { tenantApi, tenantKeys } from "@/features/tenants/api";
import { DangerZone } from "@/features/tenants/DangerZone";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage } from "@/lib/errors";
import type { PbxTestDraft, Tenant, TenantUpdate } from "@/types/api";
import { CallHandlingSection } from "./CallHandlingSection";
import { DepartmentsSection } from "./DepartmentsSection";
import { HoursSection } from "./HoursSection";
import { OrganisationSection } from "./OrganisationSection";
import { NotificationsSection } from "./NotificationsSection";
import { PbxSection } from "./PbxSection";
import { ReceptionistSection } from "./ReceptionistSection";
import { RetentionSection } from "./RetentionSection";
import { StaffSection } from "./StaffSection";
import {
  buildPayload,
  departmentProblemPath,
  staffProblemPath,
  isNoticeProblem,
  makeSchema,
  resolveServerErrors,
  valuesFrom,
  wiringClashField,
  type SettingsValues,
} from "./settings-form";

const SAVED_MESSAGE = "Settings saved. New calls use them immediately.";

export function SettingsForm({ tenant, isSuper }: { tenant: Tenant; isSuper: boolean }) {
  const queryClient = useQueryClient();
  const schema = useMemo(() => makeSchema(isSuper), [isSuper]);
  const form = useForm<SettingsValues>({
    resolver: zodResolver(schema),
    defaultValues: valuesFrom(tenant),
    mode: "onTouched",
  });
  const { isDirty } = form.formState;
  const [formError, setFormError] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const formErrorRef = useRef<HTMLDivElement>(null);
  const saveBarRef = useRef<HTMLDivElement>(null);
  const savedNames = useMemo(() => new Set(Object.keys(tenant.department_extensions ?? {})), [tenant]);

  useUnsavedChangesGuard(isDirty);
  // A link to one section ("#pbx", from the setup checklist) opens there.
  useScrollToHash();

  const pbxTest = useMutation({
    mutationFn: (draft?: PbxTestDraft) => tenantApi.testPbx(tenant.id, draft),
    meta: { handlesErrors: true },
  });

  const emailTest = useMutation({
    mutationFn: () => tenantApi.testSmtp(tenant.id),
    meta: { handlesErrors: true },
  });

  const save = useMutation({
    mutationFn: (body: TenantUpdate) => tenantApi.update(tenant.id, body),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(tenantKeys.detail(tenant.id), updated);
      void queryClient.invalidateQueries({ queryKey: tenantKeys.list() });
      // The words callers hear depend on the wording, the names and the voice.
      void queryClient.invalidateQueries({ queryKey: tenantKeys.notice(tenant.id) });
      // The dashboard shows times in the organisation's zone, which /auth/me reports.
      if (updated.time_zone !== tenant.time_zone) void queryClient.invalidateQueries({ queryKey: ME_KEY });
    },
  });

  useEffect(() => {
    if (formError) formErrorRef.current?.scrollIntoView({ block: "start" });
  }, [formError]);

  /** The save bar unmounts once the form is clean; don't leave keyboard focus on nothing. */
  const keepFocusOutOfSaveBar = () => {
    const active = document.activeElement;
    if (!active || active === document.body || saveBarRef.current?.contains(active)) {
      formRef.current?.focus({ preventScroll: true });
    }
  };

  const showSaveError = (error: unknown, values: SettingsValues) => {
    if (error instanceof ApiError && error.status === 422 && Object.keys(error.fieldErrors).length) {
      const { fields, other } = resolveServerErrors(error.fieldErrors, values, isSuper);
      fields.forEach(({ path, message }, i) =>
        form.setError(path, { type: "server", message }, { shouldFocus: i === 0 }),
      );
      if (other.length) setFormError(other.join(" "));
      return;
    }
    // The notice's rules need the organisation, so the API sends them as a plain message: put it on the field.
    if (error instanceof ApiError && error.status === 422 && isNoticeProblem(error.message)) {
      form.setError("ai_notice_template", { type: "server", message: error.message }, { shouldFocus: true });
      return;
    }
    // So are the department rules (a notes email for notes, no asking on a cold transfer): on the row they're about.
    const department = error instanceof ApiError && error.status === 422 ? departmentProblemPath(error.message, values) : null;
    if (department) {
      form.setError(department, { type: "server", message: errorMessage(error) }, { shouldFocus: true });
      return;
    }
    // And the staff rules (a name twice, a department that isn't there).
    const person = error instanceof ApiError && error.status === 422 ? staffProblemPath(error.message, values) : null;
    if (person) {
      form.setError(person, { type: "server", message: errorMessage(error) }, { shouldFocus: true });
      return;
    }
    // A clash on the wiring or the PBX address goes under that field (admins can meet the PBX one too); any other
    // conflict a super admin meets is the subdomain.
    const clash = error instanceof ApiError && error.status === 409 ? wiringClashField(error.message) : null;
    if (clash) {
      form.setError(clash, { type: "server", message: errorMessage(error) }, { shouldFocus: true });
      return;
    }
    if (error instanceof ApiError && error.status === 409 && isSuper) {
      form.setError("subdomain", { type: "server", message: "That subdomain is already in use." }, { shouldFocus: true });
      return;
    }
    setFormError(errorMessage(error));
  };

  const submit = async (values: SettingsValues) => {
    setFormError(null);
    try {
      const updated = await save.mutateAsync(buildPayload(values, isSuper, tenant));
      keepFocusOutOfSaveBar();
      form.reset(valuesFrom(updated)); // also clears the password field
      pbxTest.reset(); // an earlier result described the old settings
      emailTest.reset();
      toast.success(SAVED_MESSAGE);
    } catch (error) {
      showSaveError(error, values);
    }
  };

  const discard = () => {
    keepFocusOutOfSaveBar();
    form.reset();
    setFormError(null);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={tenant.name}
        description={`How the AI receptionist answers calls for ${tenant.name}.`}
      />
      <div className="space-y-6">
        <form
          ref={formRef}
          onSubmit={(event) => void form.handleSubmit(submit)(event)}
          noValidate
          tabIndex={-1}
          aria-label="Reception settings"
          // Fields scrolled into view on focus clear the sticky header and the save bar (WCAG 2.4.11).
          className="max-w-3xl min-w-0 space-y-6 focus-visible:outline-none [&_button]:scroll-my-24 [&_input]:scroll-my-24 [&_textarea]:scroll-my-24"
        >
          <div ref={formErrorRef} className="scroll-mt-20 empty:hidden">
            <FormError title="Your changes weren't saved" message={formError} />
          </div>
          <OrganisationSection form={form} tenant={tenant} isSuper={isSuper} />
          <PbxSection form={form} tenant={tenant} isSuper={isSuper} pbxTest={pbxTest} saving={save.isPending} />
          <ReceptionistSection form={form} tenant={tenant} />
          <CallHandlingSection form={form} />
          <NotificationsSection form={form} tenant={tenant} emailTest={emailTest} saving={save.isPending} />
          <DepartmentsSection form={form} savedNames={savedNames} />
          <StaffSection form={form} />
          <HoursSection form={form} />
          <RetentionSection form={form} />
          {isDirty && <SaveBar ref={saveBarRef} saving={save.isPending} onDiscard={discard} />}
        </form>
        {/* Outside the form: these act at once, on the saved organisation, and are never part of a save. */}
        {isSuper && <DangerZone tenant={tenant} />}
      </div>
    </div>
  );
}

function SaveBar({
  ref,
  saving,
  onDiscard,
}: {
  ref: Ref<HTMLDivElement>;
  saving: boolean;
  onDiscard: () => void;
}) {
  return (
    // The opaque strip hides content scrolling underneath; the card floats on it.
    <div ref={ref} className="sticky bottom-0 z-10 bg-background pt-2 pb-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 rounded-xl border bg-card px-4 py-3 shadow-[0_-6px_16px_-8px_color-mix(in_oklab,var(--foreground)_22%,transparent)]">
        <p className="text-sm font-medium">You have unsaved changes</p>
        <div className="ml-auto flex items-center gap-2">
          <Button type="button" variant="outline" disabled={saving} onClick={onDiscard}>
            Discard
          </Button>
          <Button type="submit" disabled={saving}>
            {saving && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Save changes
          </Button>
        </div>
      </div>
    </div>
  );
}

