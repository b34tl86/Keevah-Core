import { useQuery } from "@tanstack/react-query";
import { PencilIcon, PinIcon, Trash2Icon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { tenantQuery } from "@/features/tenants/api";
import { useIsMobile } from "@/hooks/use-mobile";
import { formatDate, formatDateTime, parseUtc } from "@/lib/format";
import { formatUaeNational } from "@/lib/phone";
import type { Contact } from "@/types/api";
import { historyLine, NUMBER_LABELS, SOURCE_LABELS } from "./labels";

const DAY_MS = 86_400_000;

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm break-words" dir="auto">
        {children}
      </dd>
    </div>
  );
}

/** Every detail of one contact. A contact saved from a call that isn't kept says when the retention period would remove it. */
export function ContactDetails({
  contact,
  tenantId,
  onClose,
  canEdit,
  canDelete,
  onEdit,
  onDelete,
}: {
  contact: Contact | null;
  tenantId: number;
  onClose: () => void;
  canEdit: boolean;
  canDelete: boolean;
  onEdit: (contact: Contact) => void;
  onDelete: (contact: Contact) => void;
}) {
  const phone = useIsMobile();
  // Only people who can see the organisation's settings can read its retention period; for the rest there's no date.
  const tenant = useQuery({
    ...tenantQuery(tenantId),
    enabled: contact?.source === "call" && !contact.kept,
    staleTime: 60_000,
    retry: false,
    meta: { handlesErrors: true },
  });
  const days = tenant.data?.retention_days ?? null;
  const since = contact ? parseUtc(contact.last_called_at ?? contact.created_at) : null;
  const expires = since && days ? formatDate(new Date(since.getTime() + days * DAY_MS).toISOString()) : null;

  return (
    <Sheet open={contact !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side={phone ? "bottom" : "right"}
        className="w-full gap-0 overflow-y-auto data-[side=right]:sm:max-w-md data-[side=bottom]:max-h-dvh"
      >
        {contact && (
          <>
            <SheetHeader>
              <SheetTitle className="flex items-center gap-2 break-words" dir="auto">
                {contact.name}
                {contact.kept && <PinIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
              </SheetTitle>
              <SheetDescription>
                {contact.job_title || contact.company
                  ? [contact.job_title, contact.company].filter(Boolean).join(" at ")
                  : (SOURCE_LABELS[contact.source] ?? contact.source)}
              </SheetDescription>
            </SheetHeader>
            <dl className="space-y-4 px-4 pb-4">
              <Item label="Retention">
                {contact.kept
                  ? "Kept: the retention period never removes it"
                  : contact.source === "call" && tenant.isSuccess && days === null
                    ? "Never removed: this organisation keeps callers' contacts"
                  : contact.source === "call"
                    ? `Can expire${expires ? `: removed on ${expires} unless they call again or you keep it` : ""}`
                    : "Stays: the retention period only removes contacts saved from calls"}
              </Item>
              <Item label="Numbers">
                <ul className="space-y-1">
                  <li className="font-mono tabular-nums" dir="ltr">
                    {formatUaeNational(contact.number)}
                  </li>
                  {contact.other_numbers.map((n) => (
                    <li key={n.number} className="flex items-baseline gap-2">
                      <span className="font-mono tabular-nums" dir="ltr">
                        {formatUaeNational(n.number)}
                      </span>
                      <span className="text-xs text-muted-foreground">{NUMBER_LABELS[n.label] ?? n.label}</span>
                    </li>
                  ))}
                </ul>
              </Item>
              {contact.company && <Item label="Company">{contact.company}</Item>}
              {contact.job_title && <Item label="Job title">{contact.job_title}</Item>}
              {contact.email && <Item label="Email">{contact.email}</Item>}
              {contact.say_as && <Item label="Said as">{contact.say_as}</Item>}
              {contact.notes && <Item label="Notes (staff only, never said to callers)"><span className="whitespace-pre-wrap">{contact.notes}</span></Item>}
              <Item label="Source">{SOURCE_LABELS[contact.source] ?? contact.source}</Item>
              {historyLine(contact) && <Item label="History">{historyLine(contact)}</Item>}
              <Item label="Saved">
                {formatDateTime(contact.created_at)}
                {contact.created_by ? ` by ${contact.created_by}` : ""}
              </Item>
            </dl>
            {(canEdit || canDelete) && (
              <div className="mt-auto flex flex-wrap gap-2 border-t p-4">
                {canEdit && (
                  <Button variant="outline" className={phone ? "min-h-11" : undefined} onClick={() => onEdit(contact)}>
                    <PencilIcon data-icon="inline-start" aria-hidden="true" />
                    Edit
                  </Button>
                )}
                {canDelete && (
                  <Button variant="outline" className={phone ? "min-h-11" : undefined} onClick={() => onDelete(contact)}>
                    <Trash2Icon data-icon="inline-start" aria-hidden="true" />
                    Delete
                  </Button>
                )}
              </div>
            )}
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
