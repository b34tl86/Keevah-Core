import { InfoIcon } from "lucide-react";
import { ActiveBadge, ToneBadge } from "@/components/common/badges";
import { RowBody } from "@/components/common/RowBody";
import { SwipeRow } from "@/components/common/SwipeRow";
import type { Tenant } from "@/types/api";

/** The organisations on a phone: a row opens the organisation's settings, and "Show details" fills the inspector. */
export function TenantRows({ rows, activeId, onShow }: { rows: Tenant[]; activeId: number | null; onShow: (id: number) => void }) {
  return (
    <ul aria-label="Organisations" className="divide-y divide-board-rule">
      {rows.map((tenant) => (
        <SwipeRow
          key={tenant.id}
          name={tenant.name}
          swipe={false}
          actions={[{ label: "Show details", icon: InfoIcon, dialog: true, onSelect: () => onShow(tenant.id) }]}
        >
          <RowBody
            to={`/settings/receptionist?tenant_id=${tenant.id}`}
            current={tenant.id === activeId}
            primary={tenant.name}
            secondary={<span className="font-mono">{tenant.subdomain}</span>}
            end={
              <>
                <ActiveBadge active={tenant.is_active} />
                {tenant.needs_owner && <ToneBadge tone="warning">Needs an owner</ToneBadge>}
              </>
            }
          />
        </SwipeRow>
      ))}
    </ul>
  );
}
