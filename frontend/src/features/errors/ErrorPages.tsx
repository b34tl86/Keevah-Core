import { CompassIcon, ShieldOffIcon } from "lucide-react";
import { Link } from "react-router";
import { EmptyState } from "@/components/common/states";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { Button } from "@/components/ui/button";

/** The in-shell 403 page. `appointmentsOff`: the organisation has Appointments switched off, which no role changes. */
export function ForbiddenPage({ appointmentsOff = false }: { appointmentsOff?: boolean }) {
  useDocumentTitle(appointmentsOff ? "Appointments is off" : "Access denied");
  return (
    <EmptyState
      icon={ShieldOffIcon}
      title={appointmentsOff ? "Appointments is off" : "You don't have permission to view this page"}
      description={
        appointmentsOff
          ? "Appointments isn't turned on for this organisation."
          : "Your role doesn't include access to this area. Ask an administrator in your organisation if you need it."
      }
      action={
        <Button asChild variant="outline">
          <Link to="/">Back to overview</Link>
        </Button>
      }
      className="min-h-[50vh]"
    />
  );
}

export function NotFoundPage() {
  useDocumentTitle("Page not found");
  return (
    <EmptyState
      icon={CompassIcon}
      title="Page not found"
      description="The link may be out of date, or the page has moved."
      action={
        <Button asChild variant="outline">
          <Link to="/">Back to overview</Link>
        </Button>
      }
      className="min-h-[50vh]"
    />
  );
}
