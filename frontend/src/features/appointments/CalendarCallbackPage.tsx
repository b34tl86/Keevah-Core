// /calendar/callback: where Google or Microsoft send the browser back after someone connects a calendar. The code
// in the address is handed to the API once, and taken out of the address straight away so it isn't kept in the
// history or shared by accident.
import { useMutation } from "@tanstack/react-query";
import { CalendarCheckIcon, TriangleAlertIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { useUser } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { appointmentApi } from "./api";

const SETTINGS = "/settings/appointments";
/** Long enough to read the line, then on to the settings page. */
const MOVE_ON_MS = 2500;

export function CalendarCallbackPage() {
  const user = useUser();
  const isSuper = user.is_super_admin;
  const navigate = useNavigate();
  const { search, pathname } = useLocation();
  // What the provider sent back, read once, before the address is cleaned.
  const [sentBack] = useState(() => {
    const params = new URLSearchParams(search);
    return { state: params.get("state"), code: params.get("code"), error: params.get("error") };
  });
  const sent = useRef(false);
  const finish = useMutation({ mutationFn: appointmentApi.finish, meta: { handlesErrors: true } });
  const { mutate } = finish;

  // Once only: StrictMode runs effects twice in development, and a code works only once.
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    if (search) void navigate(pathname, { replace: true });
    if (sentBack.state) mutate({ state: sentBack.state, code: sentBack.code, error: sentBack.error });
  }, [mutate, navigate, pathname, search, sentBack]);

  const backTo = (tenantId: number | null) => (isSuper && tenantId !== null ? `${SETTINGS}?tenant_id=${tenantId}` : SETTINGS);

  const done = finish.data;
  useEffect(() => {
    if (!done) return;
    const to = isSuper ? `${SETTINGS}?tenant_id=${done.tenant_id}` : SETTINGS;
    const timer = setTimeout(() => void navigate(to, { replace: true }), MOVE_ON_MS);
    return () => clearTimeout(timer);
  }, [done, isSuper, navigate]);

  let body;
  if (!sentBack.state) {
    body = (
      <Outcome ok={false} title="Nothing to finish here">
        This page finishes connecting a calendar. Start from Settings → Appointments.
      </Outcome>
    );
  } else if (finish.isError) {
    body = (
      <Outcome ok={false} title="The calendar wasn't connected">
        {errorMessage(finish.error)}
      </Outcome>
    );
  } else if (done) {
    body = (
      <Outcome ok title={`Calendar connected: ${done.calendar.label}`}>
        Taking you back to the appointment settings…
      </Outcome>
    );
  } else {
    body = (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Spinner aria-hidden="true" />
        Finishing connecting your calendar…
      </p>
    );
  }

  return (
    <div className="max-w-xl space-y-6">
      <PageHeader title="Connect a calendar" />
      <Card>
        <CardContent className="space-y-4">
          <div role="status">{body}</div>
          {(!sentBack.state || finish.isError || done) && (
            <Button asChild variant={done ? "default" : "outline"}>
              <Link to={backTo(done?.tenant_id ?? null)}>Back to appointment settings</Link>
            </Button>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Outcome({ ok, title, children }: { ok: boolean; title: string; children: ReactNode }) {
  const Icon = ok ? CalendarCheckIcon : TriangleAlertIcon;
  return (
    <div className="flex items-start gap-3">
      <Icon aria-hidden="true" className={ok ? "mt-0.5 size-5 shrink-0 text-tone-success-fg" : "mt-0.5 size-5 shrink-0 text-destructive"} />
      <div className="space-y-1">
        <p className="font-semibold">{title}</p>
        <p className="text-sm text-muted-foreground">{children}</p>
      </div>
    </div>
  );
}
