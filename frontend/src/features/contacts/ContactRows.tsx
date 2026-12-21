import { CombineIcon, PencilIcon, PhoneIcon, Trash2Icon } from "lucide-react";
import { KeptPin } from "./KeptPin";
import { historyLine, SOURCE_LABELS } from "./labels";
import { RowBody } from "@/components/common/RowBody";
import { SwipeRow, type RowAction } from "@/components/common/SwipeRow";
import { Button } from "@/components/ui/button";
import { formatUaeNational } from "@/lib/phone";
import { cn } from "cn";
import type { Contact } from "@/types/api";

type Trigger = HTMLElement | null;

/** A later caller on this number gave a different name: never applied by itself. `touch` makes the answers 44 px tall. */
export function Suggestion({
  contact,
  busy,
  onAnswer,
  touch,
}: {
  contact: Contact;
  busy: boolean;
  onAnswer: (accept: boolean) => void;
  touch?: boolean;
}) {
  const button = cn("h-auto p-0 text-xs", touch && "min-h-11 px-1");
  return (
    <div className={cn("mt-1 flex flex-wrap items-center gap-x-2 text-xs", touch && "mt-0 ps-4 pe-4 pb-1")}>
      <span>
        A caller gave the name <span dir="auto">“{contact.suggested_name}”</span>.
      </span>
      <Button
        variant="link"
        size="sm"
        className={button}
        disabled={busy}
        aria-label={`Rename ${contact.name} to ${contact.suggested_name}`}
        onClick={() => onAnswer(true)}
      >
        Use it
      </Button>
      <Button
        variant="link"
        size="sm"
        className={button}
        disabled={busy}
        aria-label={`Keep the name ${contact.name}`}
        onClick={() => onAnswer(false)}
      >
        Keep {contact.name}
      </Button>
    </div>
  );
}

/** The contacts on a phone: name, number, source and history, with the actions in a menu. */
export function ContactRows({
  rows,
  canEdit,
  canMerge,
  canDelete,
  callsHref,
  onEdit,
  onMerge,
  onDelete,
  onOpen,
  suggestion,
}: {
  rows: Contact[];
  canEdit: boolean;
  canMerge: boolean;
  canDelete: boolean;
  callsHref: (contact: Contact) => string;
  onEdit: (contact: Contact, trigger: Trigger) => void;
  onMerge: (contact: Contact, trigger: Trigger) => void;
  onDelete: (contact: Contact, trigger: Trigger) => void;
  /** The name was pressed: show the contact's details. */
  onOpen: (contact: Contact, trigger: Trigger) => void;
  suggestion: { busy: boolean; answer: (contact: Contact, accept: boolean) => void };
}) {
  return (
    <ul className="divide-y divide-board-rule">
      {rows.map((contact) => {
        // The same conditions as the desktop row's menu.
        const actions: RowAction[] = [];
        if (canEdit) actions.push({ label: "Edit", icon: PencilIcon, dialog: true, onSelect: (t) => onEdit(contact, t) });
        if (canMerge) actions.push({ label: "Merge…", icon: CombineIcon, dialog: true, onSelect: (t) => onMerge(contact, t) });
        actions.push({ label: "See their calls", icon: PhoneIcon, to: callsHref(contact) });
        if (canDelete) {
          actions.push({ label: "Delete", icon: Trash2Icon, destructive: true, dialog: true, onSelect: (t) => onDelete(contact, t) });
        }
        return (
          <SwipeRow key={contact.id} name={contact.name} actions={actions} swipe={false}>
            <RowBody
              primary={
                <button
                  type="button"
                  className="flex min-h-11 w-full items-center gap-1.5 text-start outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  onClick={(event) => onOpen(contact, event.currentTarget)}
                >
                  <span className="truncate">{contact.name}</span>
                  {contact.kept && <KeptPin />}
                </button>
              }
              secondary={
                <>
                  {contact.company && <span dir="auto">{contact.company} · </span>}
                  <span dir="ltr">{formatUaeNational(contact.number)}</span> · {SOURCE_LABELS[contact.source] ?? contact.source}
                </>
              }
              tertiary={historyLine(contact)}
            />
            {contact.suggested_name && canEdit && (
              <Suggestion
                contact={contact}
                busy={suggestion.busy}
                touch
                onAnswer={(accept) => suggestion.answer(contact, accept)}
              />
            )}
          </SwipeRow>
        );
      })}
    </ul>
  );
}
