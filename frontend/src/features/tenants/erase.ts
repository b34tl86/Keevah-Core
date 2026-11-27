// What the page holds about an organisation once its history is cleared, or it is removed.
import type { QueryClient } from "@tanstack/react-query";
import { auditKeys } from "@/features/audit/api";
import { boardKey, type Board } from "@/features/board/api";
import { callLogKeys } from "@/features/call-logs/api";
import { dashboardKeys, type DashboardData } from "@/features/dashboard/api";
import { knowledgeKeys } from "@/features/knowledge/api";
import { reportKeys } from "@/features/reports/api";
import { scheduleKeys } from "@/features/reports/schedules/api";
import { templateKeys } from "@/features/reports/templates";
import { setupKeys } from "@/features/setup/api";
import { usageKeys } from "@/features/usage/api";
import { userKeys } from "@/features/users/api";
import type { ErasedCounts, Tenant } from "@/types/api";
import { tenantKeys } from "./api";

const figure = (n: number, one: string, many: string) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

/** "a, b and c" */
const listed = (parts: string[]) => (parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`);

/** "Cleared: 1,204 calls, 3 questions, 48 hours of usage and 1 test call." Unsaved call records only when there were some. */
export function clearedMessage(erased: ErasedCounts): string {
  const parts = [
    figure(erased.calls, "call", "calls"),
    figure(erased.questions, "question", "questions"),
    figure(erased.usage_hours, "hour of usage", "hours of usage"),
    figure(erased.test_calls, "test call", "test calls"),
  ];
  if (erased.dead_letters > 0) parts.push(figure(erased.dead_letters, "unsaved call record", "unsaved call records"));
  if (erased.report_templates > 0) parts.push(figure(erased.report_templates, "report template", "report templates"));
  if (erased.report_downloads > 0) parts.push(figure(erased.report_downloads, "report download", "report downloads"));
  return `Cleared: ${listed(parts)}.`;
}

/**
 * After Clear history: everything that counted the organisation's calls is asked again (what is on screen at once,
 * the rest when it next opens). Its setup checklist too, whose "Test call completed" comes from its test calls.
 */
export function refreshAfterClear(queryClient: QueryClient, tenantId: number) {
  forgetCalls(queryClient, tenantId);
  for (const queryKey of [
    tenantKeys.detail(tenantId),
    boardKey,
    dashboardKeys.all,
    callLogKeys.all,
    usageKeys.all,
    setupKeys.all,
    knowledgeKeys.all, // its Couldn't answer questions
    templateKeys.all, // the templates that saved a caller number
    reportKeys.exportsAll, // its report downloads, all deleted
    scheduleKeys.all, // its schedules, deleted with its templates
    auditKeys.all,
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

/**
 * After Remove, at once: off every list and picker (Organisations, the settings picker, call-log and user filters,
 * the board, the group dashboard's By organisation table), before anything is asked again.
 */
export function dropFromLists(queryClient: QueryClient, tenantId: number) {
  queryClient.setQueryData<Tenant[]>(tenantKeys.list(), (list) => list?.filter((t) => t.id !== tenantId));
  queryClient.setQueryData<Board>(
    boardKey,
    (board) => board && { ...board, organisations: board.organisations.filter((r) => r.id !== tenantId) },
  );
  queryClient.setQueriesData<DashboardData>(
    { queryKey: [...dashboardKeys.all, "data"] },
    (data) =>
      data && {
        ...data,
        board: data.board.filter((r) => r.id !== tenantId),
        stats: { ...data.stats, organisations: data.stats.organisations.filter((o) => o.tenant_id !== tenantId) },
      },
  );
}

/**
 * After Remove, once its pages have closed (forgetting a query that is still on screen would ask for it again):
 * drop what was only about it, so going back to one of its pages finds "not found" rather than its old settings, and
 * ask again for everything that counted it.
 */
export function forgetOrganisation(queryClient: QueryClient, tenantId: number) {
  forgetCalls(queryClient, tenantId);
  for (const queryKey of [
    tenantKeys.detail(tenantId),
    tenantKeys.notice(tenantId),
    setupKeys.checklist(tenantId),
    setupKeys.testCalls(tenantId),
    setupKeys.testCallPrefix(tenantId),
    usageKeys.organisation(tenantId),
    knowledgeKeys.overview({ tenant_id: tenantId }),
    knowledgeKeys.pagesPrefix({ tenant_id: tenantId }),
  ]) {
    queryClient.removeQueries({ queryKey });
  }
  queryClient.removeQueries({
    queryKey: [...dashboardKeys.all, "data"],
    predicate: (query) => query.queryKey[3] === tenantId, // its own dashboard, for any dates
  });
  for (const queryKey of [
    tenantKeys.all,
    boardKey,
    dashboardKeys.all,
    callLogKeys.all,
    usageKeys.all,
    userKeys.all, // its people are gone too
    templateKeys.all, // and its templates
    reportKeys.exportsAll, // and its report downloads
    scheduleKeys.all, // and its schedules
    auditKeys.all,
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

/** Its calls, opened earlier, are gone: never show one again from memory. */
function forgetCalls(queryClient: QueryClient, tenantId: number) {
  queryClient.removeQueries({
    queryKey: [...callLogKeys.all, "detail"],
    predicate: (query) => (query.state.data as { tenant_id?: number } | undefined)?.tenant_id === tenantId,
  });
}
