// What Settings → Webhooks and Settings → API tokens share: which organisation the page is about, and the dialog that
// shows a secret once.
import { useQuery } from "@tanstack/react-query";
import { CopyIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { parseTenantId } from "@/lib/params";

/** The organisation the page is about: an admin's own; the one a super admin picked (?tenant_id=), else the first. */
export function OrgGate({ path, children }: { path: string; children: (tenantId: number, organisation: string) => ReactNode }) {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  const tenant = useQuery({ ...tenantQuery(tenantId ?? 0), enabled: isSuper && tenantId !== null, staleTime: 60_000 });

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `${path}?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }
  const organisation = (isSuper ? tenant.data?.name : user.active?.tenant_name) ?? "this organisation";
  return <>{children(tenantId, organisation)}</>;
}

/** A secret or token, shown once: copy it now, it can't be shown again. Closes only once they say it's saved. */
export function ShownOnceDialog({
  value,
  title,
  description,
  onDone,
}: {
  value: string | null;
  title: string;
  description: ReactNode;
  onDone: () => void;
}) {
  const id = useId();
  const [saved, setSaved] = useState(false);
  const copy = async () => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      toast.success("Copied.");
    } catch {
      toast.error("Couldn't copy. Select it and copy it yourself.");
    }
  };
  const close = () => {
    setSaved(false);
    onDone();
  };
  return (
    <Dialog open={value !== null} onOpenChange={(open) => !open && saved && close()}>
      <DialogContent className="sm:max-w-lg" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <code
            aria-label="Shown once"
            className="block rounded-md border bg-muted px-3 py-2 font-mono text-sm break-all select-all"
          >
            {value}
          </code>
          <div>
            <Button type="button" variant="outline" size="sm" onClick={() => void copy()}>
              <CopyIcon data-icon="inline-start" aria-hidden="true" />
              Copy
            </Button>
          </div>
          <div className="flex items-start gap-2">
            <Checkbox id={id} checked={saved} onCheckedChange={(v) => setSaved(v === true)} />
            <Label htmlFor={id} className="text-sm font-normal">
              I&apos;ve saved it somewhere safe
            </Label>
          </div>
        </div>
        <DialogFooter>
          <Button type="button" disabled={!saved} onClick={close}>
            Done
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
