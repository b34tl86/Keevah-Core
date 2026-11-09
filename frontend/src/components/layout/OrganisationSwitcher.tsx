// Which organisation you're looking at, in the header. Someone in several organisations switches here; everyone
// else sees the name. An operator sees the organisation in context (its dashboard, or settings scoped to it) and
// nothing on platform-wide pages, where the page title already says where they are.
import { Building2Icon, CheckIcon, ChevronsUpDownIcon } from "lucide-react";
import { useLocation } from "react-router";
import { useUser } from "@/auth/auth";
import { RoleBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Separator } from "@/components/ui/separator";
import { useTenantNames } from "@/features/tenants/api";
import { useSwitchOrganisation } from "./use-switch-organisation";

function Divider() {
  return <Separator orientation="vertical" className="mr-1 data-vertical:h-4 data-vertical:self-center" />;
}

function PlainName({ name }: { name: string }) {
  return (
    <>
      <Divider />
      <span className="flex min-w-0 items-center gap-2 text-sm text-muted-foreground">
        <Building2Icon className="size-4 shrink-0" aria-hidden="true" />
        <span className="truncate">{name}</span>
      </span>
    </>
  );
}

function OperatorContext() {
  const { pathname, search } = useLocation();
  const tenantNames = useTenantNames();
  const inContext =
    Number(/^\/organisations\/(\d+)/.exec(pathname)?.[1] ?? new URLSearchParams(search).get("tenant_id")) || null;
  const name = inContext ? tenantNames.get(inContext) : undefined;
  return name ? <PlainName name={name} /> : null;
}

export function OrganisationSwitcher() {
  const user = useUser();
  const switchTo = useSwitchOrganisation();
  if (user.is_super_admin) return <OperatorContext />;

  const active = user.active;
  const name = active?.tenant_name ?? "Your organisation";
  if (user.memberships.length < 2) return <PlainName name={name} />;

  return (
    <>
      <Divider />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="h-9 min-w-0 gap-2 px-2 text-sm font-medium">
            <Building2Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="truncate">{name}</span>
            <span className="sr-only">, switch organisation</span>
            <ChevronsUpDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-72 max-w-[calc(100vw-2rem)]">
          <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">Your organisations</DropdownMenuLabel>
          {user.memberships.map((m) => {
            const current = m.tenant_id === active?.tenant_id;
            return (
              <DropdownMenuItem
                key={m.tenant_id}
                aria-current={current ? "true" : undefined}
                onSelect={() => {
                  if (!current) void switchTo(m.tenant_id);
                }}
                className="gap-2"
              >
                <CheckIcon className={current ? "size-4" : "invisible size-4"} aria-hidden="true" />
                <span className="min-w-0 flex-1 truncate">{m.tenant_name}</span>
                <RoleBadge role={m.role} />
              </DropdownMenuItem>
            );
          })}
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}
