import type { UseFormReturn } from "react-hook-form";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

/** Who may be sent a scheduled report as a file: members whose address is at one of these domains. */
export function ReportAttachmentsSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const error = form.formState.errors.report_attachment_domains?.message;
  return (
    <SettingsSection
      id="report-attachments"
      title="Report attachments"
      description="Choose who may be sent a scheduled report as a file rather than a link."
    >
      <FieldGroup>
        <Field data-invalid={!!error} className="[&>*:not([data-slot=field-description])]:max-w-md">
          <FieldLabel htmlFor="report-attachment-domains">Allowed email domains</FieldLabel>
          <Textarea
            id="report-attachment-domains"
            rows={4}
            autoComplete="off"
            spellCheck={false}
            placeholder={"example.com\nharbour.ae"}
            className="field-sizing-fixed min-h-0 resize-y font-mono text-sm"
            aria-invalid={!!error}
            aria-describedby={describedBy("report-attachment-domains-description", error && "report-attachment-domains-error")}
            {...form.register("report_attachment_domains")}
          />
          <FieldDescription id="report-attachment-domains-description">
            Scheduled reports go as a file only to members whose address is at one of these domains, one per line. Leave
            it empty to send links only.
          </FieldDescription>
          <FieldError id="report-attachment-domains-error">{error}</FieldError>
        </Field>
      </FieldGroup>
    </SettingsSection>
  );
}
