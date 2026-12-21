import { HistoryIcon, MailIcon, PencilIcon, Trash2Icon, UserCheckIcon, UserXIcon } from "lucide-react";
import { useNavigate } from "react-router";
import { useUser } from "@/auth/auth";
import { RoleBadge, StateWord } from "@/components/common/badges";
import { RowBody } from "@/components/common/RowBody";
import { SwipeRow, type RowAction } from "@/components/common/SwipeRow";
import { can } from "@/lib/capabilities";
import type { Member } from "@/types/api";
import { accessSummary, memberStatus, STATUS_TONE } from "./api";

type Trigger = HTMLElement | null;

/** The members on a phone: name, email and access on the left, role and status at the end, and the actions in a menu. */
export function MemberRows({
  rows,
  meId,
  onEdit,
  onResend,
  onSwitchOff,
  onSwitchOn,
  onRemove,
}: {
  rows: Member[];
  meId: number;
  onEdit: (member: Member, trigger: Trigger) => void;
  onResend: (member: Member, trigger: Trigger) => void;
  onSwitchOff: (member: Member, trigger: Trigger) => void;
  onSwitchOn: (member: Member, trigger: Trigger) => void;
  onRemove: (member: Member, trigger: Trigger) => void;
}) {
  const me = useUser();
  const navigate = useNavigate();
  return (
    <ul className="divide-y divide-board-rule">
      {rows.map((member) => {
        const actions: RowAction[] = [];
        // The same conditions as the desktop row's Edit button and menu.
        if (member.can_manage) {
          actions.push({ label: "Edit", icon: PencilIcon, dialog: true, onSelect: (t) => onEdit(member, t) });
        }
        if (member.invite_status && member.is_active && member.can_resend) {
          actions.push({ label: "Resend invite", icon: MailIcon, onSelect: (t) => onResend(member, t) });
        }
        if (can(me, "audit.view")) {
          actions.push({ label: "View activity", icon: HistoryIcon, onSelect: () => void navigate(`/audit/people/${member.user_id}`) });
        }
        if (member.can_manage) {
          actions.push(
            member.is_active
              ? { label: "Switch off", icon: UserXIcon, dialog: true, onSelect: (t) => onSwitchOff(member, t) }
              : { label: "Switch on", icon: UserCheckIcon, onSelect: (t) => onSwitchOn(member, t) },
          );
        }
        if (member.can_manage || (member.invite_status && member.can_resend)) {
          actions.push({ label: "Remove", icon: Trash2Icon, destructive: true, dialog: true, onSelect: (t) => onRemove(member, t) });
        }
        const status = memberStatus(member);
        return (
          <SwipeRow key={member.user_id} name={member.full_name} actions={actions} swipe={false}>
            <RowBody
              primary={
                <>
                  {member.full_name}
                  {member.user_id === meId && <span className="ms-1.5 font-normal text-muted-foreground">(you)</span>}
                </>
              }
              secondary={member.email}
              tertiary={accessSummary(member)}
              end={
                <>
                  <RoleBadge role={member.role} label={member.role_name} />
                  <StateWord tone={STATUS_TONE[status]} className="font-medium">
                    {status}
                  </StateWord>
                </>
              }
            />
          </SwipeRow>
        );
      })}
    </ul>
  );
}
