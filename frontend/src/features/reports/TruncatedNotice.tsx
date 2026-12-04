import { InfoIcon } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";

/** The one place the download limits are worded; the backend's caps are exporters.EXPORT_ROW_LIMIT and PDF_ROW_LIMIT. */
const TRUNCATED_TEXT =
  "Excel and CSV downloads stop at 100,000 rows and a PDF at 5,000. Narrow the dates or filters to get every row.";

/** A custom report with summaries or action items stops sooner (fields.ENCRYPTED_ROW_LIMIT, result.download_limit). */
const limitedText = (limit: number) =>
  `Downloads of this report stop at ${limit.toLocaleString("en-GB")} rows because it includes summaries. Narrow the dates or filters to get every row.`;

export function TruncatedNotice({ downloadLimit = null }: { downloadLimit?: number | null }) {
  return (
    <Alert>
      <InfoIcon aria-hidden="true" />
      <AlertDescription>{downloadLimit === null ? TRUNCATED_TEXT : limitedText(downloadLimit)}</AlertDescription>
    </Alert>
  );
}
