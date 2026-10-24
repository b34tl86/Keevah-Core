import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type Ref } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { ME_KEY } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { tenantApi, tenantKeys, tenantsQuery } from "@/features/tenants/api";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage } from "@/lib/errors";
import type { PbxTestDraft, Tenant, TenantUpdate } from "@/types/api";
import { DepartmentsSection } from "./DepartmentsSection";
import { HoursSection } from "./HoursSection";
import { OrganisationSection } from "./OrganisationSection";
import { NotificationsSection } from "./NotificationsSection";
import { PbxSection } from "./PbxSection";
import { ReceptionistSection } from "./ReceptionistSection";
import { RetentionSection } from "./RetentionSection";
import {
  buildPayload,
  makeSchema,
  resolveServerErrors,
  SECTIONS,
  valuesFrom,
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
    if (error instanceof ApiError && error.status === 409 && isSuper) {
      form.setError(
        "subdomain",
        { type: "server", message: "That subdomain is already in use." },
        { shouldFocus: true },
      );
      return;
    }
    setFormError(errorMessage(error));
  };

  const submit = async (values: SettingsValues) => {
    setFormError(null);
    try {
      const updated = await save.mutateAsync(buildPayload(values, isSuper));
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
        back={isSuper ? { to: "/tenants", label: "Organisations" } : undefined}
        actions={isSuper ? <OrganisationSwitcher currentTenantId={tenant.id} /> : undefined}
      />
      <div className="lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-8">
        <SectionNav />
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
          <PbxSection form={form} pbxTest={pbxTest} saving={save.isPending} />
          <ReceptionistSection form={form} />
          <NotificationsSection form={form} tenant={tenant} emailTest={emailTest} saving={save.isPending} />
          <DepartmentsSection form={form} savedNames={savedNames} />
          <HoursSection form={form} />
          <RetentionSection form={form} />
          {isDirty && <SaveBar ref={saveBarRef} saving={save.isPending} onDiscard={discard} />}
        </form>
      </div>
    </div>
  );
}

function SectionNav() {
  return (
    <nav aria-label="Settings sections" className="hidden lg:block">
      <ul className="sticky top-20 space-y-0.5">
        {SECTIONS.map((section) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              className="block rounded-md px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:bg-muted focus-visible:text-foreground"
            >
              {section.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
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

function OrganisationSwitcher({ currentTenantId }: { currentTenantId: number }) {
  const tenants = useQuery(tenantsQuery());
  const navigate = useNavigate();

  const list = tenants.data ?? [];
  if (list.length <= 1) return null;

  return (
    <div className="flex items-center gap-2">
      <span className="hidden text-xs text-muted-foreground sm:inline">Organisation:</span>
      <select
        aria-label="Switch organisation"
        value={currentTenantId}
        onChange={(e) => void navigate(`/settings?tenant_id=${e.target.value}`)}
        className="h-8 rounded-md border border-input bg-background px-2.5 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {list.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </select>
    </div>
  );
}
