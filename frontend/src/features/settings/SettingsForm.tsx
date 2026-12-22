import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useMemo, useRef, useState, type Ref } from "react";
import { useForm, useWatch, type Control, type FieldErrors, type Resolver, type ResolverResult } from "react-hook-form";
import { Link } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { ME_KEY, useUser } from "@/auth/auth";
import { can } from "@/lib/capabilities";
import { PageHeader } from "@/components/common/PageHeader";
import { PAGE_COLUMN } from "@/components/common/layout";
import { FormError } from "@/components/common/states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { tenantApi, tenantKeys, tenantQuery } from "@/features/tenants/api";
import { DangerZone } from "@/features/tenants/DangerZone";
import { useIsMobile } from "@/hooks/use-mobile";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage } from "@/lib/errors";
import type { PbxTestDraft, Tenant, TenantUpdate } from "@/types/api";
import { CallHandlingSection, DialOutSection } from "./CallHandlingSection";
import { DepartmentsSection } from "./DepartmentsSection";
import { HoursSection } from "./HoursSection";
import { OrganisationSection } from "./OrganisationSection";
import { ReportAttachmentsSection } from "./ReportAttachmentsSection";
import { NotificationsSection } from "./NotificationsSection";
import { PbxSection } from "./PbxSection";
import { MeetingsSection } from "./MeetingsSection";
import { CallRecordingSection } from "./CallRecordingSection";
import { charCount, formatCount } from "./settings-form";
import { DEFAULT_VOICE } from "./voices";
import { ReturnCallsSection } from "./ReturnCallsSection";
import { FallbackSection, NoticeSection, ReceptionistSection } from "./ReceptionistSection";
import { RetentionSection } from "./RetentionSection";
import { StaffRecognitionSection } from "./StaffRecognitionSection";
import { StaffSection } from "./StaffSection";
import { StaffSharingSection } from "./StaffSharingSection";
import { PageLabel } from "./page-label";
import { canOpenFormPage, FORM_PAGES, sectionsOf, type FormPage } from "./pages";
import { SoleSection } from "./sole-section";
import { useSettingsHref } from "./use-settings-href";
import { DepartmentWaitingSection } from "./waiting-audio/DepartmentWaitingSection";
import { WaitingAudioSection } from "./waiting-audio/WaitingAudioSection";
import { WaitingAudioTools } from "./waiting-audio/WaitingAudioTools";
import { waitingKeys } from "./waiting-audio/api";
import {
  buildPayload,
  canEditField,
  canUseSection,
  departmentProblemPath,
  staffProblemPath,
  isNoticeProblem,
  isRecordingProblem,
  makeSchema,
  pageOfField,
  resolveServerErrors,
  valuesFrom,
  wiringClashField,
  type SectionId,
  type SettingsValues,
} from "./settings-form";

const SAVED_MESSAGE = "Settings saved. New calls use them immediately.";

/** The schema, but only what is wrong on the Staff page's cards counts: the other cards are blank for this person. */
function staffOnlyResolver(schema: Parameters<typeof zodResolver>[0]): Resolver<SettingsValues> {
  const full = zodResolver(schema) as unknown as Resolver<SettingsValues>;
  return async (values, context, options) => {
    const result = await full(values, context, options);
    const { staff, staff_share_mode } = result.errors ?? {};
    const errors = { ...(staff && { staff }), ...(staff_share_mode && { staff_share_mode }) };
    return (Object.keys(errors).length ? { values: {}, errors } : { values, errors: {} }) as ResolverResult<SettingsValues>;
  };
}

export function SettingsForm({ tenant, page }: { tenant: Tenant; page: FormPage }) {
  const me = useUser();
  const isSuper = me.is_super_admin;
  const queryClient = useQueryClient();
  const schema = useMemo(() => makeSchema(isSuper), [isSuper]);
  // Only the Staff page (settings.staff or settings.sharing, no settings.view): the rest of the organisation comes
  // back blank, so only its cards are checked here. The API checks the rest.
  const staffOnly = !isSuper && !can(me, "settings.view");
  const form = useForm<SettingsValues>({
    resolver: staffOnly ? staffOnlyResolver(schema) : zodResolver(schema),
    defaultValues: valuesFrom(tenant),
    mode: "onTouched",
  });
  const { isDirty } = form.formState;
  const [formError, setFormError] = useState<string | null>(null);
  // A field that needs fixing on another settings page: say which, with a link, since it isn't on screen.
  const [elsewhere, setElsewhere] = useState<FormPage[]>([]);
  // What a refusal about a setting on another page says, shown in the same alert as the link to that page.
  const [elsewhereNote, setElsewhereNote] = useState<string | null>(null);
  // Only the cards this person can change: the rest of the organisation's settings stay as they are.
  // The recording card also shows, read-only, to anyone who can see the settings.
  const sections = sectionsOf(page.id).filter((id) => canUseSection(me, id) || (id === "call-recording" && can(me, "settings.view")));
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
      // The words callers hear depend on the wording, the names and the voice.
      void queryClient.invalidateQueries({ queryKey: tenantKeys.notice(tenant.id) });
      // Which uploads are in use, and which typed messages are being recorded.
      void queryClient.invalidateQueries({ queryKey: waitingKeys.all(tenant.id) });
      // The dashboard shows times in the organisation's zone, which /auth/me reports.
      // It also lists the organisations a member can use, which switching one off changes.
      if (updated.time_zone !== tenant.time_zone || updated.is_active !== tenant.is_active || updated.name !== tenant.name) {
        void queryClient.invalidateQueries({ queryKey: ME_KEY });
      }
    },
  });

  useEffect(() => {
    if (formError || elsewhere.length) formErrorRef.current?.scrollIntoView({ block: "start" });
  }, [formError, elsewhere]);

  /** The other pages these fields are on. */
  const otherPages = (paths: string[]) => {
    const ids = new Set(paths.map(pageOfField).filter((id) => id !== null && id !== page.id));
    return [...ids].map((id) => FORM_PAGES[id!]);
  };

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
      setElsewhere(otherPages(fields.map((f) => f.path)));
      if (other.length) setFormError(other.join(" "));
      return;
    }
    // The notice's rules need the organisation, so the API sends them as a plain message: put it on the field.
    if (error instanceof ApiError && error.status === 422 && isNoticeProblem(error.message)) {
      form.setError("ai_notice_template", { type: "server", message: error.message }, { shouldFocus: true });
      return;
    }
    // Recording needs the AI notice to say so (and ffmpeg): the message goes by the switch, which goes back to off.
    if (error instanceof ApiError && error.status === 422 && isRecordingProblem(error.message)) {
      if (sections.includes("call-recording")) {
        form.setValue("call_recording_enabled", tenant.call_recording_enabled ?? false);
        form.setError("call_recording_enabled", { type: "server", message: error.message });
        // The checkbox was set from code, so there is nothing for the form to focus: do it here, in view of the message.
        const box = document.getElementById("call-recording-enabled");
        box?.focus();
        box?.scrollIntoView({ block: "center" });
      } else if (canOpenFormPage(me, "receptionist")) {
        // The notice was reworded while recording is on: the switch is on another page, so say so, with a link.
        setElsewhereNote(error.message);
        setElsewhere([FORM_PAGES.receptionist]);
      } else {
        setFormError(error.message);
      }
      return;
    }
    // So are the department and staff rules (a fallback to ring, an email for call notes): on the row they're about.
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
    setElsewhere([]);
    setElsewhereNote(null);
    try {
      const updated = await save.mutateAsync(buildPayload(values, me, tenant));
      keepFocusOutOfSaveBar();
      form.reset(valuesFrom(updated)); // also clears the password field
      pbxTest.reset(); // an earlier result described the old settings
      emailTest.reset();
      toast.success(SAVED_MESSAGE);
    } catch (error) {
      showSaveError(error, values);
    }
  };

  // An upload saves on the server at once. Once the saved organisation is back, the form takes it, as after a save,
  // so the new rows show and the form isn't left stale or dirty.
  const refreshAfterImport = () => {
    void queryClient
      .fetchQuery({ ...tenantQuery(tenant.id), staleTime: 0 })
      .then((updated) => form.reset(valuesFrom(updated)))
      .catch(() => undefined);
  };

  const discard = () => {
    keepFocusOutOfSaveBar();
    form.reset();
    setFormError(null);
    setElsewhere([]);
    setElsewhereNote(null);
  };

  /** Invalid on the client: a field on this page is focused as usual; one on another page is named, with a link. */
  const invalid = (errors: FieldErrors<SettingsValues>) => {
    setFormError(null);
    setElsewhereNote(null); // an earlier refusal's message isn't why this save was blocked
    setElsewhere(otherPages(Object.keys(errors)));
  };

  // A function, not a component: a component declared here would remount every card on each render.
  const renderSection = (id: SectionId) => {
    switch (id) {
      case "organisation":
        return <OrganisationSection form={form} tenant={tenant} isSuper={isSuper} />;
      case "pbx":
        return <PbxSection form={form} tenant={tenant} isSuper={isSuper} pbxTest={pbxTest} saving={save.isPending} />;
      case "receptionist":
        return <ReceptionistSection form={form} bento />;
      case "notice":
        return <NoticeSection form={form} tenant={tenant} />;
      case "call-handling":
        return <CallHandlingSection form={form} />;
      case "meetings":
        return <MeetingsSection form={form} />;
      case "call-recording":
        return <CallRecordingSection form={form} tenant={tenant} />;
      case "return-calls":
        return <ReturnCallsSection form={form} tenant={tenant} />;
      case "dial-out":
        return <DialOutSection form={form} />;
      case "notifications":
        return <NotificationsSection form={form} tenant={tenant} emailTest={emailTest} saving={save.isPending} />;
      case "report-attachments":
        return <ReportAttachmentsSection form={form} />;
      case "departments":
        return <DepartmentsSection form={form} tenantId={tenant.id} savedNames={savedNames} dirty={isDirty} onImported={refreshAfterImport} notesToSort={tenant.notes_to_sort} />;
      case "fallback":
        return <FallbackSection form={form} />;
      case "staff":
        return <StaffSection form={form} tenant={tenant} dirty={isDirty} onImported={refreshAfterImport} />;
      case "staff-sharing":
        return <StaffSharingSection form={form} />;
      case "staff-recognition":
        return <StaffRecognitionSection form={form} tenantId={tenant.id} />;
      case "hours":
        return <HoursSection form={form} canChangeZone={canEditField(me, "time_zone")} />;
      case "retention":
        return <RetentionSection form={form} />;
      case "waiting-audio":
        return <WaitingAudioSection form={form} tenant={tenant} />;
      case "department-waiting":
        return <DepartmentWaitingSection form={form} tenant={tenant} />;
    }
  };

  const isReceptionistPage = page.id === "receptionist";

  return (
    <div className="space-y-6">
      <PageHeader
        title={page.label}
        // A page with one card lets the card say what it's for (it's more specific, and may link on).
        description={sections.length > 1 ? page.describe(tenant.name) : undefined}
      />
      <div className="space-y-6">
        <form
          ref={formRef}
          onSubmit={(event) => void form.handleSubmit(submit, invalid)(event)}
          noValidate
          tabIndex={-1}
          aria-label={page.label}
          // Fields scrolled into view on focus clear the sticky header and the save bar (WCAG 2.4.11).
          className={cn(
            isReceptionistPage ? "max-w-6xl" : PAGE_COLUMN,
            "space-y-6 focus-visible:outline-none [&_button]:scroll-my-24 [&_input]:scroll-my-24 [&_textarea]:scroll-my-24",
          )}
        >
          <div ref={formErrorRef} className="scroll-mt-20 empty:hidden">
            <FormError title="Your changes weren't saved" message={formError} />
            {elsewhere.length > 0 && <ElsewhereError pages={elsewhere} note={elsewhereNote} />}
          </div>
          <PageLabel.Provider value={page.label}>
            <SoleSection value={sections.length === 1}>
              {isReceptionistPage ? (
                <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[14rem_minmax(0,1fr)]">
                  <ReceptionistRail control={form.control} sections={sections} />
                  <div className="grid grid-cols-1 items-stretch gap-6 xl:grid-cols-2">
                    {sections.map((id) => (
                      <Fragment key={id}>{renderSection(id)}</Fragment>
                    ))}
                  </div>
                </div>
              ) : (
                sections.map((id) => <Fragment key={id}>{renderSection(id)}</Fragment>)
              )}
            </SoleSection>
          </PageLabel.Provider>
          {isDirty && <SaveBar ref={saveBarRef} saving={save.isPending} onDiscard={discard} />}
        </form>
        {/* Outside the form: these act at once, on the saved organisation, and are never part of a save. */}
        {isSuper && page.id === "retention" && <DangerZone tenant={tenant} />}
        {page.id === "waiting-audio" && sections.includes("waiting-audio") && (
          <WaitingAudioTools tenant={tenant} form={form} dirty={isDirty} />
        )}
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
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  return (
    // The opaque strip hides content scrolling underneath; the card floats on it.
    <div ref={ref} className="sticky bottom-[var(--phone-bottom,0px)] z-10 bg-background pt-2 pb-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 rounded-xl border bg-card px-4 py-3 shadow-[0_-6px_16px_-8px_color-mix(in_oklab,var(--foreground)_22%,transparent)]">
        <p className="text-sm font-medium">You have unsaved changes</p>
        <div className="ml-auto flex items-center gap-2">
          <Button type="button" variant="outline" className={phoneButton} disabled={saving} onClick={onDiscard}>
            Discard
          </Button>
          <Button type="submit" className={phoneButton} disabled={saving}>
            {saving && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Save changes
          </Button>
        </div>
      </div>
    </div>
  );
}


/** Something to fix on another page: the save sends every page's settings, so that page needs fixing first. */
function ElsewhereError({ pages, note }: { pages: FormPage[]; note?: string | null }) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertTitle>Your changes weren't saved</AlertTitle>
      <AlertDescription>
        {note && <p>{note}</p>}
        <p>
          {pages.length === 1 ? "A setting on another page needs fixing first: " : "Settings on other pages need fixing first: "}
          {pages.map((p, i) => (
            <span key={p.id}>
              {i > 0 && ", "}
              <PageLink page={p} />
            </span>
          ))}
          .
        </p>
      </AlertDescription>
    </Alert>
  );
}

function PageLink({ page }: { page: FormPage }) {
  return <Link to={useSettingsHref(page.path)}>{page.label}</Link>;
}

/** Sticky section index and live status summary for the Receptionist Bento layout. */
function ReceptionistRail({ control, sections }: { control: Control<SettingsValues>; sections: SectionId[] }) {
  const prompt = useWatch({ control, name: "ai_persona_prompt" }) ?? "";
  const voice = (useWatch({ control, name: "ai_voice" }) ?? DEFAULT_VOICE).trim();
  const english = useWatch({ control, name: "english_summaries" }) ?? true;
  const escalation = useWatch({ control, name: "frustration_detection" }) ?? true;
  const meetings = useWatch({ control, name: "meetings_enabled" }) ?? false;
  const recording = useWatch({ control, name: "call_recording_enabled" }) ?? false;

  const hasReceptionist = sections.includes("receptionist");
  const hasMeetings = sections.includes("meetings");
  const hasRecording = sections.includes("call-recording");

  const links = [
    ...(hasReceptionist
      ? [
          { href: "#receptionist", label: "Instructions", meta: `${formatCount(charCount(prompt))} ch` },
          { href: "#voice-identity", label: "Identity & Voice", meta: voice },
          { href: "#summaries-escalation", label: "Escalation", meta: escalation ? "On" : "Off" },
        ]
      : []),
    ...(hasMeetings ? [{ href: "#meetings", label: "Meetings", meta: meetings ? "On" : "Off" }] : []),
    ...(hasRecording ? [{ href: "#call-recording", label: "Call recording", meta: recording ? "On" : "Off" }] : []),
  ];

  return (
    <aside aria-label="On this page" className="hidden rounded-xl border bg-card p-3 lg:sticky lg:top-20 lg:block">
      <p className="px-2 pb-2 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">On this page</p>
      <nav aria-label="Section index" className="space-y-0.5">
        {links.map((item) => (
          <a
            key={item.href}
            href={item.href}
            className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            <span className="truncate font-medium">{item.label}</span>
            <span className="shrink-0 text-xs tabular-nums opacity-80">{item.meta}</span>
          </a>
        ))}
      </nav>
      <dl className="mt-3 space-y-1.5 border-t px-2 pt-3 text-xs">
        {hasReceptionist && (
          <>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-muted-foreground">Voice</dt>
              <dd className="font-medium text-foreground">{voice}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-muted-foreground">Summaries</dt>
              <dd className="font-medium text-foreground">{english ? "English" : "Spoken"}</dd>
            </div>
          </>
        )}
        {hasRecording && (
          <div className="flex items-center justify-between gap-2">
            <dt className="text-muted-foreground">Recording</dt>
            <dd className="font-medium text-foreground">{recording ? "Enabled" : "Disabled"}</dd>
          </div>
        )}
      </dl>
    </aside>
  );
}
