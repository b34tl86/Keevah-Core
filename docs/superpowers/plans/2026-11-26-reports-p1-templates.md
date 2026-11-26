# Reports, project 1: saved templates and sharing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** People with **Build and save reports** save a ready-made report with its filters, sort and order as a named template. They can keep it private or share it with roles and departments, and colleagues run it in their own access, clone it, or delete it through a Danger zone. Holders of **Share report templates** who see every department can change any shared template.

**Architecture:** Two new tables, `report_templates` and `report_template_shares`, created by `create_all`, with foreign keys that cascade from the organisation, the owner's account and membership, and the shared role. A service, `backend/services/reports/templates.py`, holds the single visibility rule (`visible_template`), the manage rule (`can_manage`), and `template_request`, which turns a saved template into a fresh `ReportRequest` in the viewer's scope. It re-validates the saved filters every time and fails closed (S10). A new router, `backend/routers/report_templates.py`, is mounted before the ready-made router. It runs and downloads through the same builders, context and exporters as phase 1. On the screen, the Reports page gets three sections, there is a template page at `/reports/t/:id`, a Save as template dialog with sharing, Clone, and a Danger zone.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic v2, slowapi; React 19, TanStack Query, react-router, Radix dialogs, msw and vitest.

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md), section "Project 1" and the Security model S1–S10 (binding). Phase 1: [2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md).

**Precondition:** Project 0 (security groundwork) is merged. This plan uses its `audit_filters(filters)` from `backend/services/reports/audit.py`, its people-narrowing `scoped_filters(filters, scope, people_departments)` and `filters.NOBODY`, its `ReportContext.people_departments`, its `call_detail.MASKED_UNSORTABLE` fallback, and its per-person limits: `limit_per_user(item, name, user_id)` in `backend/middleware/rate_limit.py`, with `_RUN` and `_EXPORT` (parsed `RUN_LIMIT`, `EXPORT_LIMIT`) in `backend/routers/reports.py`, under the names `"report-run"` and `"report-export"`. Branch `feat/reports-templates` from `master` after that merge. Line numbers below are from `master` at `dcfa9fc`. Project 0 edits `backend/routers/reports.py` and `backend/services/reports/filters.py`, so find the named function there rather than trusting the number.

## Global Constraints

- SQLite only, no Alembic. New tables come from models and `Base.metadata.create_all` (`backend/main.py:65`). A column on an existing table would go through `_ensure_column` in `backend/database.py` `run_migrations`, and an index through `CREATE INDEX IF NOT EXISTS`; this plan needs neither. Large backfills run as batched scheduler jobs, never in the lifespan (S9); this plan has none.
- Every new table carries `tenant_id` with `ON DELETE CASCADE` (S7). `tests/test_org_erasure.py` finds tenant tables from the models, so `populate()` must give `report_templates` a row. SQLite cascades run only with `PRAGMA foreign_keys=ON` (`backend/database.py:37`).
- **Names fixed by the design** (Shared names, Project 1), used exactly: `ReportTemplate`, `ReportTemplateShare` in `backend/models/report_template.py`; `visible_template(db, scope, template_id)`, `can_manage(scope, template)`, `template_request(db, scope, template, page, sort, desc)` raising `MissingDepartment` (here a subclass of `TemplateRefused`; see Ruling 10), and `prune_department_shares(db, tenant_id, kept)` in `backend/services/reports/templates.py`; `Cap.REPORTS_BUILD = "reports.build"` and `Cap.REPORTS_SHARE = "reports.share"`.
- A template is a ready-made report key, its filters, sort and desc, under a name of 1–80 characters with no control characters (Unicode Cc or Cf). `tenant_id` is never stored. Filters are re-checked through `ReportFilters` at every load.
- Limits: 100 templates per person per organisation, 500 per organisation, 20 shares per template, filters of 16 KB or less (`len(json.dumps(saved))` ≤ 16384).
- Permissions: **Build and save reports** (`reports.build`) goes to Owner, Admin and Manager. **Share report templates** (`reports.share`) goes to Owner and Admin. Custom roles can be given either. The "can export" switch doesn't touch either one; Project 3 adds `reports.schedule` to that switch.
- Every new `/api` route gets a `Row` in `tests/test_permission_matrix.py`. The matrix gains two people: `manager_no_export` (a Manager with "can export" off) and `manager_limited` (a Manager limited to `billing`).
- Every new audit action gets a label in `frontend/src/features/audit/describe.ts`. Audit details hold ids, report keys, department keys and `audit_filters(...)` output only, never a template name or anything else typed (S6).
- Status codes: 404 for a template that isn't visible (S3), 403 for a template that is visible but not the person's to change, 409 for a template that refuses to run (S10), 422 for a bad body.
- Copy: plain words, sentence case, as in DESIGN.md (Components; Danger zone; Overlays; Do's and Don'ts). Errors sit inline under the control that caused them, except a download error, which stays a toast as phase 1's DownloadMenu shows it.
- Tests:
  - Backend runs in Docker: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <tests>"`.
  - That rsync leaves out `frontend`, so `tests/test_frontend_role_caps.py` would read a stale `frontend/src/lib/role-caps.json` in `/app`. Whenever that test runs, put `mkdir -p /app/frontend/src/lib && rsync -a /src/frontend/src/lib/role-caps.json /app/frontend/src/lib/ &&` before `cd /app`.
  - Frontend runs with Node 24 at `/c/Users/nrivera/tools/node`: `cd frontend && npx vitest run <file>`, then `npx tsc -b --noEmit`, then `npm run lint`.
  - Two failures are known and unrelated: 2 agent-office permission-matrix cases on the backend, and the WaitingAudio test "uploads only with the rights confirmation" on Node 24.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only, never `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

## Review Focus

1. **Saved filters that no longer validate** (a range value or outcome later removed, or a hand-edited row). Opening the template must say "This template's filters can't be used any more…" and still offer Delete; it must never 500 (Tasks 3, 5, 8).
2. **Two people changing one shared template at once.** The second save gets 409 "Someone changed this template meanwhile…", never a silent overwrite. The version goes up on every change, which Project 3 relies on to pause schedules (Task 4).
3. **Names at the edges.** An all-space name is refused. 80 Arabic characters are accepted (characters, not bytes). `Weekly\r\nBcc:` and an invisible U+202E are refused (Task 4).
4. **A shared template that disappears while open.** Its owner was removed, or the share was pruned. The page says "This template isn't here any more", never a generic error or another template's numbers (Task 8).
5. **Pressing Save twice** in the Save as template dialog makes one template, not two (Task 9).

Each has its test in the owning task.

## Security coverage

| Id | What it guards | Task | Proving test |
|---|---|---|---|
| S1, AZ-5 | A shared template runs in the viewer's own departments, and fields that need `calls.view` are dropped | 5 | `test_shared_template_runs_in_viewer_scope` |
| AZ-5 (people) | A limited viewer's chips never name another department's people | 5 (needs Project 0's `scoped_filters`) | `test_shared_template_chip_hides_out_of_scope_people` |
| AZ-5 (people, open and clone) | A non-owner's `GET` and clone carry only the saved filters in their own access | 4, 5 | `test_get_and_clone_of_shared_template_hide_out_of_scope_people` |
| AZ-5, INJ-8 | A saved `tenant_id` is ignored; filters are re-validated at every load | 3, 5 | `test_saved_tenant_id_ignored`, `test_unreadable_saved_filters_refuse_and_can_be_deleted` |
| Design "What others see" | Non-owners get the saved caller number masked and can't overwrite it | 3, 5 | `test_others_get_the_saved_caller_number_masked`, `test_others_cannot_change_the_saved_caller_number`, `test_non_owner_rows_chips_and_download_hide_the_saved_number` |
| S3, AZ-2 | Another organisation's template id is 404 on every route | 5 | `test_template_of_another_organisation_is_404_everywhere` |
| S3, AZ-13 | A colleague's private template is 404 and never listed | 3, 5 | `test_a_private_template_is_its_owners_alone`, `test_private_template_of_colleague_is_404_on_get_run_clone`, `test_private_template_is_404_to_full_sharers`, `test_list_excludes_unshared_private_templates` |
| S3 (user id as well as membership) | One operator never sees another operator's template | 3 | `test_operator_platform_template_not_listed_for_members` |
| S4, AZ-3, EX-14 (share part) | The all-organisations view saves private templates only | 3, 4 | `test_operator_platform_template_not_listed_for_members`, `test_share_refused_in_all_organisations_view` |
| S4, PDI-2 (all organisations) | An all-organisations template never holds a caller number, which no organisation's erase could reach (Ruling 11) | 4 | `test_all_organisations_view_saves_no_caller_number` |
| AZ-6 | A role share cascades with its role and stays inside the template's organisation | 3 | `test_recycled_role_id_does_not_inherit_share`, `test_builtin_role_share_does_not_cross_orgs` |
| AZ-7, S10 (prune) | Removing a department removes its shares, and re-creating it brings none back | 6 | `test_department_share_dropped_on_department_removal`, `test_recreated_department_revives_no_share` |
| AZ-8 | Recipients only run and clone; a limited sharer shares only to their own departments | 3, 4 | `test_who_may_manage_a_template`, `test_share_recipient_cannot_edit_delete_or_reshare`, `test_limited_sharer_cannot_share_outside_departments` |
| AZ-9 | New caps are explained, granted as designed, and on every route's matrix row with the two new people | 1, 4, 5 | `test_new_report_permissions_are_explained`, `test_matrix` rows |
| S6, INJ-9, PDI-2 (audit) | Template audit lines hold no name or number, and every template action (saved, changed, shared, cloned, deleted) is audited | 4 | `test_template_audit_lines_hold_no_name_or_number` |
| PDI-2 (erase), anti-goal | A saved caller-number filter doesn't survive a caller erase or clear history | 6 | `test_caller_erase_removes_templates_naming_the_number`, `test_clear_history_deletes_templates_that_name_a_caller_number` |
| S7, PDI-7 | Templates go with their member, account and organisation | 2, 6 | `test_templates_go_with_their_owner_and_organisation`, `test_removed_member_templates_deleted_and_audited`, `test_remove_erases_every_row_with_the_tenant_id` |
| S10, PDI-8 | A missing department refuses the run and is never widened | 3, 5 | `test_template_with_missing_department_refuses_not_widens`, `test_missing_department_answers_409` |
| S10 (out of scope, ruling) | Saved departments the viewer can't see refuse the run, never widening to all of theirs | 3 | `test_a_template_about_departments_the_viewer_cant_see_refuses` |
| S5, INJ-6 | Template names carry no control characters, and file names never use them | 4, 5 | `test_template_name_rules`, `test_template_download_file_name_is_report_key_and_time` |
| AV-9 | Template quotas and the size cap; template runs share the 30-a-minute per-person bucket | 4, 5 | `test_template_quota_and_size_cap`, `test_template_runs_share_the_per_person_run_limit` |
| EX-13, S10 (schedule pause) | Every change bumps `version`, so Project 3 can pause schedules | 4 | `test_edit_bumps_version_and_refuses_a_stale_one` |
| S2 | Access is checked again on every request | all routes | Covered by `org_scope` → `resolve_scope` on each route; the matrix proves it per person |

Deliberately not here:
- **AZ-7, membership part.** `memberships.departments` keeps deleted names on purpose (`backend/services/memberships.py:237-242`). The design assigns this to no project, so it is flagged for the owner and not changed here.
- **EX-5 and the schedule parts of AZ-13, EX-13 and EX-14** (pausing, "can't be scheduled"): Project 3.
- **EX-18** (number lists in templates): Project 4. The design says number lists are never saved.
- **INJ-1, INJ-2, N1, INJ-3, PDI-5b, and the `audit_filters` allowlist itself:** Project 0.
- **AZ-1, AZ-4, AZ-10, AZ-11, AZ-12, AZ-14, every other EX-, AV- and PDI- item:** Projects 2–5; none touches Project 1.

## Rulings (decided here, not in the design)

1. **A limited sharer can't share with roles.** A role reaches members outside their departments. They can share only with their own departments.
2. **Saved departments the viewer can't see refuse the run** with 409 "This template covers only departments you can't see". Today `scoped_filters` would widen an emptied list to all of the viewer's departments. That fails closed, as S10 asks for missing ones.
3. **When a non-owner runs a template with a saved caller number, `mask_numbers` is forced on.** Masking only the chip would be undone by the rows and downloads.
4. **A caller erase deletes templates that name the caller's number, and clear history deletes every template that has a caller-number filter.** The anti-goal says no saved filter outlives either.
5. **Operators.**
   - On one organisation, an operator sees that organisation's shared templates, since they hold Share and see every department. They never see a member's private template.
   - A template saved in the all-organisations view is seen only by the operator who saved it.
6. **"Shared with me" names the owner by full name, or "A colleague"**, never by email address.
7. **Template runs share one 30-a-minute per-person bucket with ready-made runs, and template downloads share the download bucket.** A template must not be a way around either limit. Both use Project 0's `limit_per_user` under its names `"report-run"` and `"report-export"`.
8. **Share holders who see every department may change a shared template's filters; the saved caller number and match stay the owner's.** The design says people other than the owner "can't change a shared template's filters in place; they clone it". It also says share holders can change and delete any shared template. This plan reads the first as meant for recipients. A sharer's `PATCH` and edited run keep the saved `caller_number` and `caller_match`, whatever they send.
9. **A non-owner's open and clone carry the saved filters in their own access.** `GET` gives them `scoped_filters(...)` with the caller number masked, and a clone saves those scoped filters without `caller_number` or `caller_match`. When none of the saved people are in their access, `scoped_filters` gives `[NOBODY]`. `GET` then shows `people: []`; the chips come from the run, which says "Person: none in your departments". A clone is refused with 409 `NO_PEOPLE_LEFT` ("This template names only people you can't see."), because saving `[]` would widen it to everyone.
10. **Refusals share one base class.** `MissingDepartment`, `OutsideDepartments` and `Unreadable` subclass `TemplateRefused(Exception)`, and each carries its copy as `.detail`. Project 3's scheduler catches `TemplateRefused` (not only `MissingDepartment`) to pause a schedule.
11. **The all-organisations view can't save a caller-number filter.** `POST` and `PATCH` there answer 422 `CALLER_ALL_ORGS` ("Choose one organisation to save a caller-number filter.") when the filters hold a `caller_number`. A caller erase, clear history and organisation removal all work within one organisation, so none of them could reach that number. This keeps S4's "where erasure can reach it" without making each erase also search `tenant_id IS NULL`.

## Known limits (accepted)

- A switched-off member's shared templates stay listed to others until the member is removed.
- Two templates can share a name.
- Shares are by department key. A department deleted and re-created starts with no shares.
- A template's custom date range stays fixed; relative ranges move on each day.
- Staff names in a template's `people` filter stay when that person leaves. Only removing the template's owner removes the template. An operator's all-organisations template can name people and departments of an organisation that is later removed; it holds no caller number (Ruling 11).

---

### Task 1: The two permissions

**Files:**
- Modify: `backend/permissions.py:38-39`. Add both caps after `REPORTS_EXPORT`, `:101-103` (add `CAP_INFO`), `:157-159` (Manager gets `REPORTS_BUILD`).
- Modify: `frontend/src/lib/capabilities.ts:28-29`. Add to the union.
- Modify: `frontend/src/lib/role-caps.json`. Regenerate it: owner, admin and manager change.
- Modify: `frontend/src/lib/capabilities.test.ts:26`. The owner count goes from 29 to 31.
- Modify: `frontend/src/test/roles.ts:93-100`. Add to the mocked "Reports" group.
- Test: `tests/test_permissions.py`. Update `MANAGER` at `:17-22` and add a test.

**Interfaces:**
- Produces:
  - `Cap.REPORTS_BUILD = "reports.build"`
  - `Cap.REPORTS_SHARE = "reports.share"`
  - `CAP_INFO[Cap.REPORTS_BUILD] = CapInfo("Reports", "Build and save reports", "Save a report and its filters as a template, and copy templates shared with them.")`
  - `CAP_INFO[Cap.REPORTS_SHARE] = CapInfo("Reports", "Share report templates", "Share templates with roles and departments, and change or delete any shared template.")`
  - On the frontend, `Capability` also includes `"reports.build" | "reports.share"`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_permissions.py`, add `Cap.REPORTS_BUILD` to `MANAGER`, then:
  ```python
  def test_new_report_permissions_are_explained():
      assert (CAP_INFO[Cap.REPORTS_BUILD].group, CAP_INFO[Cap.REPORTS_BUILD].label) == ("Reports", "Build and save reports")
      assert (CAP_INFO[Cap.REPORTS_SHARE].group, CAP_INFO[Cap.REPORTS_SHARE].label) == ("Reports", "Share report templates")
      assert Cap.REPORTS_SHARE not in ROLE_CAPS["manager"]
      quiet = effective_caps(builtin("manager"), Access(True, False, None))  # "can export" off
      assert Cap.REPORTS_BUILD in quiet and Cap.REPORTS_EXPORT not in quiet
  ```
  In `capabilities.test.ts`, change `toHaveLength(29)` to `toHaveLength(31)` and add `expect(can(makeMe("manager"), "reports.build")).toBe(true); expect(can(makeMe("manager"), "reports.share")).toBe(false);`.
- [ ] **Step 2: Run the tests.** Backend: `... tests/test_permissions.py tests/test_frontend_role_caps.py`, with the `role-caps.json` copy from Global Constraints, so the test sees the live file. Expected: FAIL with `AttributeError: REPORTS_BUILD`. Frontend: `npx vitest run src/lib/capabilities.test.ts`. Expected: FAIL (29 ≠ 31).
- [ ] **Step 3: Implement** the interface.
  - Write `role-caps.json` as `{key: sorted(c.value for c in caps)}` for each role, the shape `tests/test_frontend_role_caps.py` compares.
  - In `test/roles.ts`, add `P("reports.build", "Build and save reports"), P("reports.share", "Share report templates")` after `reports.export`.
- [ ] **Step 4: Run the tests again.** Backend: `... tests/test_permissions.py tests/test_frontend_role_caps.py tests/test_roles.py`, again with the `role-caps.json` copy. Frontend: `npx vitest run src/lib src/features/roles`, then `npx tsc -b --noEmit`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/permissions.py tests/test_permissions.py frontend/src/lib/capabilities.ts frontend/src/lib/role-caps.json frontend/src/lib/capabilities.test.ts frontend/src/test/roles.ts
  git commit -m "feat(reports): Build and save reports and Share report templates permissions

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: The template tables

**Files:**
- Create: `backend/models/report_template.py`
- Modify: `backend/models/__init__.py:31-33`. Append an import block and `__all__ +=` in the file's style.
- Modify: `tests/test_org_erasure.py:118-210`. `populate()` adds two templates and a share per organisation.
- Modify: `tests/report_helpers.py`. Add `make_template` and `manager_role`.
- Modify: `tests/conftest.py`. Add the fixtures `lead` and `billing_lead`, shared by Tasks 3–6.
- Test: `tests/test_report_templates.py` (new)

**Interfaces:**
- Produces:
  ```python
  class ReportTemplate(Base):
      __tablename__ = "report_templates"
      id: Mapped[int] = mapped_column(primary_key=True)
      # None only for an operator's all-organisations template (private by rule, S4).
      tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
      owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
      owner_membership_id: Mapped[int | None] = mapped_column(ForeignKey("memberships.id", ondelete="CASCADE"), index=True)  # None: an operator
      name: Mapped[str] = mapped_column(String(80))
      report_key: Mapped[str] = mapped_column(String(40))
      filters: Mapped[dict] = mapped_column(JSON, default=dict)  # ReportFilters JSON, defaults and tenant_id left out
      sort: Mapped[str | None] = mapped_column(String(40))
      desc: Mapped[bool] = mapped_column(default=True)
      version: Mapped[int] = mapped_column(default=1)  # +1 on every change; Project 3 pauses schedules on it
      created_at: Mapped[datetime] = mapped_column(default=utcnow)
      updated_at: Mapped[datetime] = mapped_column(default=utcnow)
      shares: Mapped[list["ReportTemplateShare"]] = relationship(cascade="all, delete-orphan", passive_deletes=True, lazy="selectin")
      owner: Mapped[User] = relationship()

  class ReportTemplateShare(Base):
      __tablename__ = "report_template_shares"
      __table_args__ = (
          CheckConstraint("(role_id IS NULL) <> (department IS NULL)", name="ck_report_template_shares_one_kind"),
          UniqueConstraint("template_id", "role_id", name="uq_report_template_shares_role"),
          UniqueConstraint("template_id", "department", name="uq_report_template_shares_department"),
      )
      id: Mapped[int] = mapped_column(primary_key=True)
      template_id: Mapped[int] = mapped_column(ForeignKey("report_templates.id", ondelete="CASCADE"), index=True)
      role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
      department: Mapped[str | None] = mapped_column(String(64))  # a key of Tenant.department_extensions
  ```
  - `tests/report_helpers.make_template(db, user, tenant, *, report_key="call_detail", filters=None, role_ids=(), departments=(), name="Weekly calls") -> ReportTemplate`. With `tenant=None` it makes an operator's all-organisations template. `owner_membership_id` is the user's membership in `tenant`, or None for an operator.
  - `tests/report_helpers.manager_role(db) -> int`: `roles.builtin(db, "manager").id`.
  - In `tests/conftest.py`:
    ```python
    @pytest.fixture
    def lead(db, tenant):
        """A Manager who sees only support."""
        return make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])

    @pytest.fixture
    def billing_lead(db, tenant):
        """A Manager who sees only billing."""
        return make_member(db, tenant, "billing@test.com", MemberRole.manager, departments=["billing"])
    ```
    `conftest.py` imports models inside its helpers, so these import `MemberRole` inside the function as well. `tests/test_reports_router.py` keeps its own `lead`, which is the same and overrides this one there. `report_helpers.py` gains `from backend.services import roles` and `from backend.models import ReportTemplate, ReportTemplateShare`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_templates.py`:
  ```python
  import pytest
  from sqlalchemy import delete, func, select
  from sqlalchemy.exc import IntegrityError

  from backend.models import Membership, ReportTemplate, ReportTemplateShare, Tenant, User
  from backend.services import roles
  from tests.report_helpers import make_template

  def test_a_share_names_a_role_or_a_department_never_both(db, tenant, owner):
      t = make_template(db, owner, tenant)
      for bad in (ReportTemplateShare(template_id=t.id), ReportTemplateShare(
              template_id=t.id, role_id=roles.builtin(db, "manager").id, department="billing")):
          db.add(bad)
          with pytest.raises(IntegrityError):
              db.commit()
          db.rollback()

  def test_templates_go_with_their_owner_and_organisation(db, tenant, owner, manager, super_admin):
      by_membership = make_template(db, manager, tenant, departments=["billing"])
      by_owner = make_template(db, owner, tenant)
      by_operator = make_template(db, super_admin, None)
      db.execute(delete(Membership).where(Membership.id == manager.memberships[0].id))
      db.execute(delete(User).where(User.id == super_admin.id))
      db.commit(); db.expire_all()
      assert db.get(ReportTemplate, by_membership.id) is None and db.get(ReportTemplate, by_operator.id) is None
      assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 0
      db.execute(delete(Tenant).where(Tenant.id == tenant.id)); db.commit(); db.expire_all()  # Core, as org_erasure
      assert db.get(ReportTemplate, by_owner.id) is None
  ```
  In `populate()`, after the role block (`:154-158`):
  ```python
  db.add_all([ReportTemplate(tenant_id=tenant.id, owner_user_id=staff.id, owner_membership_id=staff.memberships[0].id,
                             name="Weekly", report_key="call_detail", filters={"caller_number": "+15550001111"},
                             shares=[ReportTemplateShare(department="billing")]),
              ReportTemplate(tenant_id=tenant.id, owner_user_id=staff.id, owner_membership_id=staff.memberships[0].id,
                             name="Monthly", report_key="department_summary", filters={"range": "last_month"})])
  ```
- [ ] **Step 2: Run the tests.** `... tests/test_report_templates.py tests/test_org_erasure.py`. Expected: FAIL with `ImportError: cannot import name 'ReportTemplate'`.
- [ ] **Step 3: Implement** the models as in the interface. The share table has no `tenant_id`; it goes with its template.
- [ ] **Step 4: Run the tests again.** `... tests/test_report_templates.py tests/test_org_erasure.py tests/test_models.py`. Expected: all pass. `test_remove_erases_every_row_with_the_tenant_id` now covers `report_templates`, and its `PRAGMA foreign_key_check` covers the shares.
- [ ] **Step 5: Commit.**
  ```
  git add backend/models/report_template.py backend/models/__init__.py tests/report_helpers.py tests/conftest.py tests/test_report_templates.py tests/test_org_erasure.py
  git commit -m "feat(reports): report template and share tables, cascading from organisation, member, account and role

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: Who sees, who changes, and what a template runs as

**Files:**
- Create: `backend/services/reports/templates.py`
- Test: `tests/test_report_templates.py`

**Interfaces:**
- Consumes:
  - `ReportTemplate` and `ReportTemplateShare` (Task 2).
  - `OrgScope` (`backend/services/scope.py:22-55`). Its `role.id` is the role row's id.
  - `ReportFilters` and `ReportRequest` (`backend/schemas/reports.py:23,157`).
  - `NO_DEPARTMENT` (`filters.py:24`).
- Produces (all in `templates.py`):
  - Copy constants:
    - `TEMPLATE_NOT_FOUND = "Template not found"`
    - `MISSING_DEPARTMENT = "This template names a department that no longer exists"`
    - `OUTSIDE_DEPARTMENTS = "This template covers only departments you can't see"`
    - `UNREADABLE = "This template's filters can't be used any more. Change them and save it again."`
  - Exceptions (Ruling 10): `class TemplateRefused(Exception)` with `detail: str`, and its subclasses `MissingDepartment` (`detail = MISSING_DEPARTMENT`), `OutsideDepartments` (`detail = OUTSIDE_DEPARTMENTS`) and `Unreadable` (`detail = UNREADABLE`).
  - `is_owner(scope: OrgScope, template: ReportTemplate) -> bool`. It is true when `owner_user_id == scope.user.id` and `owner_membership_id == scope.membership_id`. Both are None for operators.
  - `is_visible(scope: OrgScope, template: ReportTemplate) -> bool`. It is pure and uses no database. The template's organisation must be the scope's (`template.tenant_id == scope.tenant_id`). Then, in order:
    1. The owner sees it.
    2. Otherwise a template with no organisation is never visible, and neither is one with no shares.
    3. Otherwise a scope with `departments is None` that holds `REPORTS_SHARE` sees it.
    4. Otherwise a role share whose `role_id == scope.role.id` makes it visible.
    5. Otherwise a department share makes it visible when `scope.departments is None` or the department is in `scope.departments`.
  - `visible_template(db: Session, scope: OrgScope, template_id: int) -> ReportTemplate`. It raises `HTTPException(404, TEMPLATE_NOT_FOUND)` when the template is missing or not visible.
  - `visible_templates(db: Session, scope: OrgScope) -> list[ReportTemplate]`. It returns the organisation's templates that pass `is_visible`, sorted by `name.casefold()` and then id. It reads at most the 500 the organisation can have.
  - `can_manage(scope: OrgScope, template: ReportTemplate) -> bool`. It is `is_owner(...)`, or a template with shares viewed by a scope with `departments is None` that holds `REPORTS_SHARE`.
  - `template_request(db, scope, template, page: int, sort: str | None, desc: bool, *, edited: ReportFilters | None = None, page_size: int = 50) -> ReportRequest`. It raises `Unreadable`, `MissingDepartment` or `OutsideDepartments`. `edited` is a manager's unsaved change. For a non-owner, `edited` keeps the saved `caller_number` and `caller_match` (Ruling 8). The keyword-only `page_size` keeps the design's positional signature.
  - `load_filters(template) -> ReportFilters`. It raises `Unreadable` and is shared with the routes.

- [ ] **Step 1: Write the failing tests**, appended to `tests/test_report_templates.py`. The fixtures `owner`, `manager`, `staff`, `super_admin`, `admin`, `lead` and `billing_lead` come from `tests/conftest.py`; the tenant has `billing` and `support`. The file's imports become:
  ```python
  import pytest
  from fastapi import HTTPException
  from sqlalchemy import delete, func, select
  from sqlalchemy.exc import IntegrityError

  from backend.models import Membership, MemberRole, ReportTemplate, ReportTemplateShare, Role, Tenant, User, UserRole
  from backend.schemas.reports import ReportFilters
  from backend.services import roles
  from backend.services.reports.templates import (
      MissingDepartment, OutsideDepartments, Unreadable, can_manage, template_request, visible_template,
      visible_templates)
  from tests.conftest import make_member, make_tenant, make_user
  from tests.report_helpers import make_template, manager_role, scope_for
  ```
  Add:
  ```python
  def scope(db, user, tenant=None): return scope_for(db, user, tenant)
  def hidden(db, user, tenant, template):
      with pytest.raises(HTTPException) as e:
          visible_template(db, scope(db, user, tenant), template.id)
      return e.value.status_code == 404

  def test_a_private_template_is_its_owners_alone(db, tenant, owner, manager, super_admin):
      mine = make_template(db, manager, tenant)
      assert visible_template(db, scope(db, manager, tenant), mine.id) is mine
      assert hidden(db, owner, tenant, mine) and hidden(db, super_admin, tenant, mine)  # not even full access

  def test_builtin_role_share_does_not_cross_orgs(db, tenant, owner, manager, staff):
      other = make_tenant(db, "Other Ltd", "other")
      elsewhere = make_member(db, other, "manager@other.test", MemberRole.manager)
      shared = make_template(db, owner, tenant, role_ids=[manager_role(db)])
      assert visible_template(db, scope(db, manager, tenant), shared.id) is shared
      assert hidden(db, staff, tenant, shared) and hidden(db, elsewhere, other, shared)

  def test_recycled_role_id_does_not_inherit_share(db, tenant, owner):
      desk = Role(tenant_id=tenant.id, name="Desk", caps=["reports.view"]); db.add(desk); db.commit()
      shared, old_id = make_template(db, owner, tenant, role_ids=[desk.id]), desk.id
      db.delete(desk); db.commit(); db.expire_all()
      assert db.scalars(select(ReportTemplateShare)).all() == []
      again = Role(tenant_id=tenant.id, name="Desk 2", caps=["reports.view"]); db.add(again); db.commit()
      assert again.id == old_id  # SQLite hands the id out again
      assert hidden(db, make_member(db, tenant, "desk@test.com", again), tenant, shared)

  def test_a_department_share_reaches_that_department_and_everyone_who_sees_all(db, tenant, owner, manager, lead, billing_lead):
      shared = make_template(db, owner, tenant, departments=["support"])
      assert visible_template(db, scope(db, lead, tenant), shared.id) is shared
      assert visible_template(db, scope(db, manager, tenant), shared.id) is shared
      assert hidden(db, billing_lead, tenant, shared)

  def test_operator_platform_template_not_listed_for_members(db, tenant, super_admin, owner):
      platform = make_template(db, super_admin, None)
      other_operator = make_user(db, "op2@keevah.test", UserRole.super_admin)
      assert visible_template(db, scope(db, super_admin), platform.id) is platform
      assert hidden(db, other_operator, None, platform)  # S3: by user id, not by the missing membership
      assert hidden(db, owner, tenant, platform) and hidden(db, super_admin, tenant, platform)
      assert platform not in visible_templates(db, scope(db, owner, tenant))

  def test_who_may_manage_a_template(db, tenant, owner, manager):
      private = make_template(db, manager, tenant)
      shared = make_template(db, manager, tenant, role_ids=[manager_role(db)])
      colleague = make_member(db, tenant, "m2@test.com", MemberRole.manager)
      sharer = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
      db.add(sharer); db.commit()
      limited_sharer = make_member(db, tenant, "sl@test.com", sharer, departments=["support"])
      assert can_manage(scope(db, manager, tenant), private) and can_manage(scope(db, manager, tenant), shared)
      assert can_manage(scope(db, owner, tenant), shared) and not can_manage(scope(db, owner, tenant), private)
      assert not can_manage(scope(db, colleague, tenant), shared)        # a recipient runs and clones only
      assert not can_manage(scope(db, limited_sharer, tenant), shared)   # shares, but doesn't see every department

  def test_template_with_missing_department_refuses_not_widens(db, tenant, owner):
      t = make_template(db, owner, tenant, filters={"departments": ["sales"]})
      with pytest.raises(MissingDepartment):
          template_request(db, scope(db, owner, tenant), t, 1, None, True)
      t.filters = {"departments": ["support", "none"]}; db.commit()
      assert template_request(db, scope(db, owner, tenant), t, 1, None, True).filters.departments == ["support", "none"]

  def test_a_template_about_departments_the_viewer_cant_see_refuses(db, tenant, owner, lead):
      t = make_template(db, owner, tenant, filters={"departments": ["billing"]}, role_ids=[manager_role(db)])
      with pytest.raises(OutsideDepartments):
          template_request(db, scope(db, lead, tenant), t, 1, None, True)
      t.filters = {"departments": ["billing", "support"]}; db.commit()
      template_request(db, scope(db, lead, tenant), t, 1, None, True)  # one of theirs: the builder narrows it

  def test_saved_tenant_id_ignored(db, tenant, owner):
      other = make_tenant(db, "Other Ltd", "other")
      t = make_template(db, owner, tenant, filters={"tenant_id": other.id, "range": "today"})
      req = template_request(db, scope(db, owner, tenant), t, 2, "duration_seconds", False, page_size=100)
      assert (req.filters.tenant_id, req.filters.range, req.page, req.page_size, req.sort, req.desc) == \
          (tenant.id, "today", 2, 100, "duration_seconds", False)

  def test_others_get_the_saved_caller_number_masked(db, tenant, owner, manager):
      t = make_template(db, owner, tenant, filters={"caller_number": "+971501234567"}, role_ids=[manager_role(db)])
      assert template_request(db, scope(db, owner, tenant), t, 1, None, True).filters.mask_numbers is False
      assert template_request(db, scope(db, manager, tenant), t, 1, None, True).filters.mask_numbers is True
      # Ruling 8: a non-owner's edited filters keep the saved number and match, whatever they hold
      edited = ReportFilters(range="today", caller_number="+9715", caller_match="starts_with")
      req = template_request(db, scope(db, manager, tenant), t, 1, None, True, edited=edited)
      assert (req.filters.caller_number, req.filters.caller_match, req.filters.range) == ("+971501234567", "exact", "today")

  def test_unreadable_filters_raise_unreadable(db, tenant, owner):
      t = make_template(db, owner, tenant, filters={"range": "fortnight"})
      with pytest.raises(Unreadable):
          template_request(db, scope(db, owner, tenant), t, 1, None, True)
  ```
- [ ] **Step 2: Run the tests.** `... tests/test_report_templates.py`. Expected: FAIL with `ModuleNotFoundError: backend.services.reports.templates`.
- [ ] **Step 3: Implement** the interface.
  - `visible_template` reads `db.get(ReportTemplate, template_id)`; shares load by `selectin`. It never filters by id alone: `is_visible` checks the organisation first.
  - `load_filters`: `ReportFilters.model_validate({k: v for k, v in (template.filters or {}).items() if k != "tenant_id"})`. On `ValidationError` it raises `Unreadable`.
  - `template_request` works in this order:
    ```python
    filters = load_filters(template)
    if edited is not None:
        keep = {} if is_owner(scope, template) else {
            "caller_number": filters.caller_number, "caller_match": filters.caller_match}  # Ruling 8
        filters = edited.model_copy(update=keep)
    known = _department_keys(db, scope)   # scope.tenant's keys; for tenant None, every organisation's
    if any(d != NO_DEPARTMENT and d not in known for d in filters.departments):
        raise MissingDepartment
    if scope.departments is not None and filters.departments and not set(filters.departments) & scope.departments:
        raise OutsideDepartments
    update = {"tenant_id": scope.tenant_id}
    if filters.caller_number and not is_owner(scope, template):
        update["mask_numbers"] = True
    return ReportRequest(filters=filters.model_copy(update=update), page=page, page_size=page_size, sort=sort, desc=desc)
    ```
    The saved filters are always loaded first, so an unreadable template raises `Unreadable` even with `edited`. A manager fixes it with `PATCH`, which saves without running.
  - A non-owner's masked run also needs Project 0's caller-sort fallback: `sort="caller_id"` with `mask_numbers` gives newest first. Task 5's router test proves both on the template path.
- [ ] **Step 4: Run the tests again.** `... tests/test_report_templates.py`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/templates.py tests/test_report_templates.py
  git commit -m "feat(reports): one rule for who sees and changes a template, and running it in the viewer's access

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: Saving, changing, sharing, cloning and deleting templates (API)

**Files:**
- Create: `backend/schemas/report_templates.py`
- Create: `backend/routers/report_templates.py`
- Modify: `backend/services/reports/templates.py`. Add the save helpers below.
- Modify: `backend/routers/reports.py`. Rename `_context` (`:104`) to `report_context`; Project 2 moves it to `render.py` under that name. `GET` and clone need it for `people_departments` (Ruling 9).
- Modify: `backend/main.py:34,144`. Import `report_templates` and include `report_templates.router` **before** `reports.router`: `POST /api/reports/templates` must not reach `POST /api/reports/{key}`.
- Modify: `tests/conftest.py:647-656`. Add two people to the matrix world.
- Modify: `tests/test_permission_matrix.py:22,34-43,69,81,123,270`. Add the people to the base dicts, edit those rows, add an autouse `_a_shared_template` fixture and the new rows.
- Test: `tests/test_report_templates_router.py` (new)

**Interfaces:**
- Consumes: Task 3's functions; `audit_filters(filters)`, `scoped_filters(filters, scope, people_departments)` and `NOBODY` (Project 0); `report_context(db, scope, *, for_export)`; `REPORTS` (`registry.py:41`); `roles.find(db, tenant_id, role_id)` (`services/roles.py:126`); `memberships.UNKNOWN_DEPARTMENT` (`services/memberships.py:177`).
- Produces in `templates.py`:
  - Limits: `PERSON_LIMIT = 100`, `ORGANISATION_LIMIT = 500`, `SHARE_LIMIT = 20`, `FILTERS_LIMIT = 16 * 1024`.
  - Copy constants:
    - `NOT_YOURS = "Clone this template to make a copy you can change."`
    - `STALE = "Someone changed this template meanwhile. Reload it to see their changes."`
    - `PERSON_FULL = "You have {limit} templates here. Delete one to save another."`
    - `ORGANISATION_FULL = "This organisation has {limit} templates. Delete one to save another."`
    - `TOO_MANY_SHARES = "Share with at most {limit} roles and departments."`
    - `FILTERS_TOO_LONG = "These filters are too long to save."`
    - `SHARE_ALL_ORGS = "Choose one organisation to share a template."`
    - `OWN_DEPARTMENTS_ONLY = "You can share only with your own departments."`
    - `CALLER_ALL_ORGS = "Choose one organisation to save a caller-number filter."` (Ruling 11)
    - `NO_PEOPLE_LEFT = "This template names only people you can't see."` (Ruling 9)
  - `filters_for(scope, template, people_departments: dict[str, str | None]) -> ReportFilters`. It raises `Unreadable`. It is `load_filters(template)` for the owner. For anyone else it is `scoped_filters(load_filters(template), scope, people_departments)`, with `caller_number` masked by `mask_number(...)`. The routes pass `report_context(db, scope, for_export=False).people_departments`, so the service never imports the router. `GET` shows it, with `[NOBODY]` shown as `[]`. Clone saves it without `caller_number` or `caller_match` (Ruling 9).
  - `saved_filters(filters: ReportFilters) -> dict`. It returns `model_dump(mode="json", exclude_defaults=True, exclude={"tenant_id"})` and raises `HTTPException(422, FILTERS_TOO_LONG)` over `FILTERS_LIMIT`.
  - `check_room(db, scope) -> None`. It raises 409 `PERSON_FULL` when the person has `PERSON_LIMIT` templates with this `tenant_id`, and 409 `ORGANISATION_FULL` when the organisation (or the `tenant_id IS NULL` set) has `ORGANISATION_LIMIT`.
  - `set_shares(db, scope, template, role_ids: list[int], departments: list[str]) -> None`. It replaces the template's shares. It refuses, in this order:
    1. In the all-organisations view, 422 `SHARE_ALL_ORGS`.
    2. More than 20 shares in all, 422.
    3. A limited scope naming any role, or a department outside its own, 403 `OWN_DEPARTMENTS_ONLY`.
    4. A role that isn't the organisation's, 404 through `roles.find`.
    5. A department that isn't a key of `department_extensions` (`none` included), 422 `UNKNOWN_DEPARTMENT`.
- Produces in `backend/schemas/report_templates.py`:
  - `TemplateName`: `str` with an `AfterValidator`. It strips the value, then raises `"Give the template a name."` when empty, `"Use 80 characters or fewer."` over 80 characters, and `"Take the control characters out of the name."` when any character's `unicodedata.category` is `Cc` or `Cf`.
  - `SharesIn(BaseModel, extra="forbid")`: `roles: list[int] = []`, `departments: list[DepartmentFilter] = []`.
  - `TemplateCreate(extra="forbid")`: `name: TemplateName`, `report_key: str` (max 40, must be in `REPORTS`, else 422 "Report not found"), `filters: ReportFilters = ReportFilters()`, `sort: str | None` (max 40), `desc: bool = True`, `shares: SharesIn = SharesIn()`.
  - `TemplateChange(extra="forbid")`: `version: int` (≥ 1), `name: TemplateName | None`, `filters: ReportFilters | None`, `sort: str | None`, `desc: bool | None`. Only fields in `model_fields_set` change.
  - `TemplateClone(extra="forbid")`: `name: TemplateName`.
  - `ShareOption(id: int, name: str)`.
  - `ShareOptions(roles: list[ShareOption], departments: list[DepartmentOption])`.
  - `SharesOut(roles: list[int], departments: list[str])`.
  - `TemplateSummary`: `id`, `name`, `report_key`, `report_title`, `owner_name`, `is_owner`, `can_manage`, `shared_with: list[str]` (role names and department labels, sorted; `[]` is private), `tenant_id: int | None`, `updated_at`.
  - `TemplateOut(TemplateSummary)`: adds the following.
    - `version`, `filters: ReportFilters | None` (`filters_for(...)`; None when `Unreadable`), `sort`, `desc`.
    - `problem: str | None`: `UNREADABLE`, `MISSING_DEPARTMENT` or `OUTSIDE_DEPARTMENTS`, found by calling `template_request` and catching.
    - `shares: SharesOut | None`: only when `can_manage`.
- Routes in `report_templates.py`, prefix `/api/reports/templates`:
  - Guards: `VIEW = org_scope(REPORTS_VIEW, allow_platform=True)`, `BUILD = org_scope(REPORTS_VIEW, REPORTS_BUILD, allow_platform=True)`, `SHARE = org_scope(REPORTS_VIEW, REPORTS_SHARE, allow_platform=True)`.
  - `POST ""` → 201 `TemplateOut`. Guard `BUILD`; shares that aren't empty also `scope.require(REPORTS_SHARE)`; in the all-organisations view a `caller_number` gets 422 `CALLER_ALL_ORGS`; then `check_room` and `saved_filters`.
    - It calls `set_shares` only when `shares.roles or shares.departments`, so a private save in the all-organisations view isn't refused by `set_shares` rule 1.
    - It writes only `reports.template_saved`, never `reports.template_shared`; the saved line counts the shares.
  - `PATCH "/{template_id}"` → `TemplateOut`. Guard `BUILD`, then `visible_template`, then `can_manage` (else 403 `NOT_YOURS`).
    - A version that isn't current gets 409 `STALE`.
    - For a non-owner, keep the saved values: any sent `caller_number` or `caller_match` from a non-owner is ignored (Ruling 8). This reads the stored dict, so it works even when the saved filters are unreadable.
    - In the all-organisations view, filters with a `caller_number` get 422 `CALLER_ALL_ORGS`.
    - The change bumps `version` and `updated_at`.
  - `PUT "/{template_id}/shares"` (body `SharesIn`) → `TemplateOut`. Guard `SHARE`, then visible, then `can_manage` (else 403), then `set_shares`; it bumps `version`.
  - `POST "/{template_id}/clone"` → 201 `TemplateOut`. Guard `BUILD`, then visible, then `check_room`. The copy is private and owned by the scope. Its filters are `filters_for(...)` without `caller_number` and `caller_match`. An unreadable source gets 409 `UNREADABLE`, and `people == [NOBODY]` gets 409 `NO_PEOPLE_LEFT` (Ruling 9).
  - `DELETE "/{template_id}"` → 204. Guard `VIEW`, then visible, then `can_manage` (else 403).
- Audit actions, through `record_in(db, scope, ...)`, with `target_type="report_template"` and `target_id=id`:
  - `reports.template_saved` `{report, filters: audit_filters(f), shares: {roles: n, departments: n}}`
  - `reports.template_changed` `{report, changed: [field names], filters: audit_filters(f)}`
  - `reports.template_shared` `{roles: [ids], departments: [keys]}`
  - `reports.template_cloned` `{report, from_template: id}`
  - `reports.template_deleted` `{report, shares: n}`

- [ ] **Step 1: Write the failing tests** in `tests/test_report_templates_router.py`. The fixtures `lead` and `billing_lead` come from conftest (Task 2). The file's imports (Task 5 uses them too):
  ```python
  import csv
  import io
  import json
  import re
  from datetime import datetime

  import pytest
  from fastapi.testclient import TestClient
  from sqlalchemy import select

  from backend.models import AuditEvent, Disposition, MemberRole, ReportTemplate, Role
  from backend.services import roles
  from backend.services.reports import templates
  from tests.conftest import authenticate, make_call_log, make_member
  from tests.report_helpers import make_template, manager_role
  from tests.test_reports_router import CSRF, DAY, put_through
  ```
  Then:
  ```python
  def save(client, query="", **body):
      return client.post(f"/api/reports/templates{query}", headers=CSRF,
                         json={"name": "Weekly calls", "report_key": "call_detail", "filters": DAY, **body})

  def test_templates_path_is_not_a_report_key(owner_client, db, tenant, owner):
      resp = save(owner_client, filters={**DAY, "tenant_id": 999})
      assert resp.status_code == 201 and resp.json()["report_key"] == "call_detail"
      row = db.get(ReportTemplate, resp.json()["id"])
      assert (row.tenant_id, row.owner_user_id, row.owner_membership_id) == (tenant.id, owner.id, owner.memberships[0].id)
      assert "tenant_id" not in row.filters and resp.json()["shared_with"] == []

  def test_template_name_rules(owner_client):
      for bad in ("", "   ", "x" * 81, "Weekly\r\nBcc: x", "Weekly\u202e"):
          assert save(owner_client, name=bad).status_code == 422, bad
      assert save(owner_client, name="  " + "ع" * 80 + " ").json()["name"] == "ع" * 80

  def test_template_quota_and_size_cap(owner_client, manager_client, monkeypatch):
      monkeypatch.setattr(templates, "FILTERS_LIMIT", 200)  # today's ReportFilters can't reach 16 KB
      too_long = save(owner_client, filters={**DAY, "people": ["x" * 120] * 3})
      assert too_long.status_code == 422 and too_long.json()["detail"] == templates.FILTERS_TOO_LONG
      monkeypatch.setattr(templates, "FILTERS_LIMIT", 16 * 1024)
      monkeypatch.setattr(templates, "PERSON_LIMIT", 2); monkeypatch.setattr(templates, "ORGANISATION_LIMIT", 3)
      assert [save(owner_client).status_code for _ in range(3)] == [201, 201, 409]
      assert save(manager_client).status_code == 201
      full = save(manager_client)
      assert full.status_code == 409 and full.json()["detail"] == "This organisation has 3 templates. Delete one to save another."

  def test_shares_need_share_report_templates(owner_client, manager_client, db):
      shares = {"roles": [roles.builtin(db, "manager").id], "departments": ["billing"]}
      assert save(manager_client, shares=shares).status_code == 403
      body = save(owner_client, shares=shares).json()
      assert body["shared_with"] == ["Billing", "Manager"] and body["shares"]["departments"] == ["billing"]

  def test_share_refused_in_all_organisations_view(super_admin_client, db):
      refused = save(super_admin_client, shares={"departments": ["billing"]})
      assert refused.status_code == 422 and refused.json()["detail"] == templates.SHARE_ALL_ORGS
      saved = save(super_admin_client)
      assert saved.status_code == 201 and db.get(ReportTemplate, saved.json()["id"]).tenant_id is None
      put = super_admin_client.put(f"/api/reports/templates/{saved.json()['id']}/shares",
                                   json={"roles": [], "departments": []}, headers=CSRF)
      assert put.status_code == 422

  def test_all_organisations_view_saves_no_caller_number(super_admin_client, db):
      # Ruling 11: no organisation's erase could reach a number saved here
      refused = save(super_admin_client, filters={**DAY, "caller_number": "+971501234567"})
      assert refused.status_code == 422 and refused.json()["detail"] == templates.CALLER_ALL_ORGS
      url = f"/api/reports/templates/{save(super_admin_client).json()['id']}"
      patched = super_admin_client.patch(url, headers=CSRF, json={"version": 1, "filters": {
          **DAY, "caller_number": "+971501234567"}})
      assert patched.status_code == 422 and patched.json()["detail"] == templates.CALLER_ALL_ORGS
      assert db.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id.is_(None))).one().filters.get(
          "caller_number") is None

  def test_limited_sharer_cannot_share_outside_departments(app, db, tenant):
      sharer = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
      db.add(sharer); db.commit()
      client = authenticate(TestClient(app), make_member(db, tenant, "sl@test.com", sharer, departments=["support"]))
      for shares in ({"departments": ["billing"]}, {"roles": [roles.builtin(db, "manager").id]}):
          resp = save(client, shares=shares)
          assert resp.status_code == 403 and resp.json()["detail"] == templates.OWN_DEPARTMENTS_ONLY
      assert save(client, shares={"departments": ["support"]}).status_code == 201

  def test_share_recipient_cannot_edit_delete_or_reshare(admin_client, owner_client, manager_client, db):
      body = save(admin_client, filters={**DAY, "caller_number": "+15550001111"},
                  shares={"roles": [roles.builtin(db, "manager").id]}).json()
      url = f"/api/reports/templates/{body['id']}"
      assert manager_client.patch(url, json={"version": 1, "name": "Mine"}, headers=CSRF).status_code == 403
      assert manager_client.put(f"{url}/shares", json={"roles": []}, headers=CSRF).status_code == 403
      assert manager_client.delete(url, headers=CSRF).status_code == 403
      clone = manager_client.post(f"{url}/clone", json={"name": "My copy"}, headers=CSRF).json()
      assert clone["is_owner"] and clone["shared_with"] == [] and clone["filters"].get("caller_number") is None
      # Share report templates and every department: another full-access person may change and delete it
      assert owner_client.patch(url, json={"version": 1, "name": "Renamed"}, headers=CSRF).status_code == 200
      assert owner_client.delete(url, headers=CSRF).status_code == 204

  def test_edit_bumps_version_and_refuses_a_stale_one(owner_client):
      url = f"/api/reports/templates/{save(owner_client).json()['id']}"
      assert owner_client.patch(url, json={"version": 1, "desc": False}, headers=CSRF).json()["version"] == 2
      stale = owner_client.patch(url, json={"version": 1, "name": "Late"}, headers=CSRF)
      assert stale.status_code == 409 and stale.json()["detail"] == templates.STALE

  def test_template_audit_lines_hold_no_name_or_number(owner_client, admin_client, db):
      body = save(owner_client, name="Calls from John Smith +971501234567",
                  filters={**DAY, "caller_number": "+971501234567"}, shares={"departments": ["billing"]}).json()
      url = f"/api/reports/templates/{body['id']}"
      assert owner_client.patch(url, json={"version": 1, "name": "John again"}, headers=CSRF).status_code == 200
      assert owner_client.put(f"{url}/shares", json={"roles": [], "departments": ["billing", "support"]},
                              headers=CSRF).status_code == 200
      assert owner_client.post(f"{url}/clone", json={"name": "John copy"}, headers=CSRF).status_code == 201
      assert admin_client.post(f"{url}/clone", json={"name": "John copy too"}, headers=CSRF).status_code == 201  # non-owner
      assert owner_client.delete(url, headers=CSRF).status_code == 204
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.template_%"))).all()
      assert {l.action for l in lines} == {"reports.template_saved", "reports.template_changed",
                                          "reports.template_shared", "reports.template_cloned",
                                          "reports.template_deleted"}
      assert sum(l.action == "reports.template_cloned" for l in lines) == 2
      text = json.dumps([l.details for l in lines])
      assert "John" not in text and "+971501234567" not in text and "501234567" not in text
  ```
  Matrix changes in this step:
  - `conftest.py` world `people`: `"manager_no_export": make_member(db, a, "quiet@harbourline.test", MemberRole.manager, can_export=False)` and `"manager_limited": make_member(db, a, "lead@harbourline.test", MemberRole.manager, departments=["billing"])`.
  - `PEOPLE` gets both names.
  - `EVERYONE` gets both as `ALLOW`; `ADMINS` and `SUPER` get both as `DENY`.
  - `MANAGERS = {**ADMINS, "manager": ALLOW, "manager_no_export": ALLOW, "manager_limited": ALLOW}`.
  - Rows that change, each with a comment saying why:
    - `:69` call-logs export gets `"manager_limited": ALLOW` (export on).
    - `:81` dashboard status gets `"manager_limited": DENY` (never for limited people).
    - `:123` staff-recognition test gets `"manager_limited": DENY` (a department limit removes `settings.departments`).
    - `:270` report export gets `"manager_no_export": DENY`.
  - Any other row whose new-person answer differs: read the route. If the difference is its existing department or export rule, set it with a comment naming that rule. Otherwise stop and report it, since it would be an access change.
  - An autouse fixture: `_a_shared_template(world, db)` makes a template owned by `world.people["admin"]` in Harbourline, shared with the built-in Manager role, and sets `world.ids["template_id"]`.
  - New rows:
    ```python
    # --- report templates (#49 project 1): reports.build saves; changing needs the owner, or reports.share with every
    # department; a role share lets every Manager see Harbourline's admin's template.
    Row("POST", "/api/reports/templates", outsider(MANAGERS, HIDDEN)),  # past the guard: 422, no body
    Row("PATCH", "/api/reports/templates/{template_id}", outsider(ADMINS, HIDDEN), body={"version": 1, "name": "Renamed"}),
    Row("PUT", "/api/reports/templates/{template_id}/shares", outsider(ADMINS, HIDDEN), body={"roles": [], "departments": []}),
    Row("POST", "/api/reports/templates/{template_id}/clone", outsider(MANAGERS, HIDDEN), body={"name": "Copy"}),
    Row("DELETE", "/api/reports/templates/{template_id}", outsider(ADMINS, HIDDEN)),
    ```
- [ ] **Step 2: Run the tests.** `... tests/test_report_templates_router.py tests/test_permission_matrix.py`. Expected: FAIL. `POST /api/reports/templates` falls through to `POST /api/reports/{key}` and answers 422 (`ReportRequest` forbids the extra fields), and the matrix fails with unknown routes.
- [ ] **Step 3: Implement** the interfaces.
  - `owner_name` is `user.full_name or "A colleague"`.
  - `report_title` is `REPORTS[key].title`, falling back to the key.
  - Each write commits once, with its audit line.
- [ ] **Step 4: Run the tests again.** `... tests/test_report_templates_router.py tests/test_report_templates.py tests/test_permission_matrix.py tests/test_reports_router.py`. Expected: all pass except the two known agent-office matrix cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/report_templates.py backend/routers/report_templates.py backend/routers/reports.py backend/services/reports/templates.py backend/main.py tests/conftest.py tests/test_permission_matrix.py tests/test_report_templates_router.py
  git commit -m "feat(reports): save, change, share, clone and delete report templates

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: Listing, opening, running and downloading templates (API)

**Files:**
- Modify: `backend/routers/reports.py`.
  - Extract the body of `export_report` (`:146-167`) into `export_response(db, scope, request, key, report_request, fmt, *, audit_extra: dict | None = None) -> Response`. Leave Project 0's `limit_per_user(_EXPORT, ...)` call in `export_report` itself, not in `export_response`, so each route counts one hit.
- Modify: `backend/routers/report_templates.py`. Add four routes.
- Modify: `backend/schemas/report_templates.py`. Add `TemplateList`, `TemplateRun` and `TemplateExport`.
- Modify: `tests/test_permission_matrix.py`. Add four rows.
- Test: `tests/test_report_templates_router.py`

**Interfaces:**
- Consumes: `report_context(db, scope, *, for_export)` (Task 4), `export_response(...)`, `REPORTS[key].build`, `EXPORT` (`reports.py:38`), Project 0's `limit_per_user(item, name, user_id)` and `_RUN` and `_EXPORT` from `backend/routers/reports.py`, and Tasks 3 and 4.
- Produces:
  - `TemplateList`: `mine: list[TemplateSummary]`, `shared: list[TemplateSummary]`, `share_options: ShareOptions | None`, `can_build: bool`. `share_options` is set only when the scope holds `REPORTS_SHARE` and has an organisation.
    - Roles are `roles.visible(db, tenant_id)` for full sharers and `[]` for limited ones.
    - Departments are the organisation's keys (a limited sharer's own only), labelled by `department_label` and sorted by label.
  - `TemplateRun(extra="forbid")`: `filters: ReportFilters | None = None`, `page`, `page_size`, `sort` and `desc`, with `ReportRequest`'s bounds.
  - `TemplateExport(extra="forbid")`: `format: Literal["pdf", "xlsx", "csv"]`, `sort`, `desc`.
  - `GET ""` → `TemplateList`. `mine` holds the visible templates where `is_owner`; `shared` holds the rest.
  - `GET "/{template_id}"` → `TemplateOut`.
  - `POST "/{template_id}/run"` → `ReportResult`. Guard `VIEW`. After `visible_template`, it calls `limit_per_user(_RUN, "report-run", scope.user.id)`, the same bucket as ready-made runs (Ruling 7).
    - Filters sent by anyone for whom `can_manage` is false get 403 `NOT_YOURS`, whatever their capabilities.
    - For a non-owner, `template_request` keeps the saved `caller_number` and `caller_match` in sent filters (Ruling 8).
    - It passes `page`, `page_size`, `sort` and `desc` through to `template_request`.
    - Any `TemplateRefused` (`Unreadable`, `MissingDepartment`, `OutsideDepartments`) becomes 409 with its `.detail`. A `report_key` that isn't in `REPORTS` is 409 `UNREADABLE`.
  - `POST "/{template_id}/export"` → the file. Guard `EXPORT`. After `visible_template`, it calls `limit_per_user(_EXPORT, "report-export", scope.user.id)`. Then `template_request` with the saved filters, then `export_response(..., audit_extra={"template": template.id})`. Refusals map exactly as for the run: any `TemplateRefused` is 409 with its `.detail`, and a `report_key` not in `REPORTS` is 409 `UNREADABLE`.

- [ ] **Step 1: Write the failing tests**, appended to `tests/test_report_templates_router.py`. The fixtures `calls` and `directory` are as in `tests/test_reports_router.py:24-49`; copy them.
  ```python
  def test_others_cannot_change_the_saved_caller_number(owner_client, admin_client, db):
      body = save(owner_client, filters={**DAY, "caller_number": "+971501234567"},
                  shares={"roles": [roles.builtin(db, "admin").id]}).json()
      url = f"/api/reports/templates/{body['id']}"
      seen = admin_client.get(url).json()
      assert seen["filters"]["caller_number"] == "•••567" and seen["can_manage"] and not seen["is_owner"]
      assert admin_client.patch(url, headers=CSRF, json={"version": 1, "filters": {
          **seen["filters"], "range": "today"}}).status_code == 200
      db.expire_all()
      row = db.get(ReportTemplate, body["id"])
      assert (row.filters["caller_number"], row.filters["range"]) == ("+971501234567", "today")
      # Anything a non-owner sends for the number or the match is ignored, not taken
      for version, sent in ((2, {"caller_number": None}), (3, {"caller_number": "+9715", "caller_match": "starts_with"})):
          assert admin_client.patch(url, headers=CSRF, json={"version": version, "filters": {
              **DAY, "range": "today", **sent}}).status_code == 200
          db.expire_all()
          row = db.get(ReportTemplate, body["id"])
          assert row.filters["caller_number"] == "+971501234567" and row.filters.get("caller_match", "exact") == "exact"

  def test_non_owner_rows_chips_and_download_hide_the_saved_number(owner_client, manager_client, db, tenant):
      for hour in (9, 11):
          make_call_log(db, tenant, caller_id="+971501234567", started_at=datetime(2026, 10, 20, hour, 0))
      tid = save(owner_client, filters={**DAY, "caller_number": "+971501234567"},
                 shares={"roles": [manager_role(db)]}).json()["id"]
      url = f"/api/reports/templates/{tid}"
      run = manager_client.post(f"{url}/run", json={"sort": "caller_id", "desc": False}, headers=CSRF)
      assert run.status_code == 200
      text = json.dumps(run.json())
      assert "+971501234567" not in text and "501234567" not in text
      started = [r["started_at"] for r in run.json()["tables"][0]["rows"]]
      assert started == sorted(started, reverse=True) and len(started) == 2  # Project 0: a masked caller sort is newest first
      csv_text = manager_client.post(f"{url}/export", json={"format": "csv", "sort": "caller_id"}, headers=CSRF).text
      assert "+971501234567" not in csv_text and "501234567" not in csv_text
      assert "+971501234567" in json.dumps(owner_client.post(f"{url}/run", json={}, headers=CSRF).json())  # the owner's own

  def test_get_and_clone_of_shared_template_hide_out_of_scope_people(owner_client, app, db, lead, directory):
      tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"], "departments": ["billing", "support"],
                                        "caller_number": "+971501234567"},
                 shares={"roles": [manager_role(db)]}).json()["id"]
      client = authenticate(TestClient(app), lead)
      seen = client.get(f"/api/reports/templates/{tid}").json()["filters"]
      assert (seen["people"], seen["departments"], seen["caller_number"]) == (["Omar Haddad"], ["support"], "•••567")
      clone = client.post(f"/api/reports/templates/{tid}/clone", json={"name": "Mine"}, headers=CSRF).json()
      row = db.get(ReportTemplate, clone["id"])
      assert row.filters["people"] == ["Omar Haddad"] and row.filters["departments"] == ["support"]
      assert "caller_number" not in row.filters and "caller_match" not in row.filters
      only_billing = save(owner_client, name="Billing people", filters={**DAY, "people": ["Sara Ali"]},
                          shares={"roles": [manager_role(db)]}).json()["id"]
      assert client.get(f"/api/reports/templates/{only_billing}").json()["filters"]["people"] == []
      refused = client.post(f"/api/reports/templates/{only_billing}/clone", json={"name": "x"}, headers=CSRF)
      assert refused.status_code == 409 and refused.json()["detail"] == templates.NO_PEOPLE_LEFT

  def test_list_excludes_unshared_private_templates(owner_client, manager_client, staff_client, db):
      own_private = save(owner_client, name="Owner private").json()["id"]
      own_shared = save(owner_client, name="For managers", shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
      mgr_private = save(manager_client, name="Manager private").json()["id"]
      seen = manager_client.get("/api/reports/templates").json()
      assert [t["id"] for t in seen["mine"]] == [mgr_private] and [t["id"] for t in seen["shared"]] == [own_shared]
      assert seen["share_options"] is None and seen["can_build"] is True
      owner_seen = owner_client.get("/api/reports/templates").json()
      assert {t["id"] for t in owner_seen["mine"]} == {own_private, own_shared} and owner_seen["shared"] == []
      assert staff_client.get("/api/reports/templates").status_code == 403

  def test_private_template_of_colleague_is_404_on_get_run_clone(manager_client, app, db, tenant):
      tid = save(manager_client).json()["id"]
      colleague = authenticate(TestClient(app), make_member(db, tenant, "m2@test.com", MemberRole.manager))
      url = f"/api/reports/templates/{tid}"
      for resp in (colleague.get(url), colleague.post(f"{url}/run", json={}, headers=CSRF),
                   colleague.post(f"{url}/clone", json={"name": "x"}, headers=CSRF),
                   colleague.post(f"{url}/export", json={"format": "csv"}, headers=CSRF),
                   colleague.patch(url, json={"version": 1, "name": "x"}, headers=CSRF),
                   colleague.delete(url, headers=CSRF)):
          assert resp.status_code == 404 and resp.json()["detail"] == templates.TEMPLATE_NOT_FOUND

  def test_private_template_is_404_to_full_sharers(manager_client, admin_client, super_admin_client, tenant):
      # can_manage's "has shares" branch: Share and every department still never reach a private template
      url = f"/api/reports/templates/{save(manager_client).json()['id']}"
      for client, query in ((admin_client, ""), (super_admin_client, f"?tenant_id={tenant.id}")):
          for resp in (client.put(f"{url}/shares{query}", json={"roles": [], "departments": ["billing"]}, headers=CSRF),
                       client.patch(f"{url}{query}", json={"version": 1, "name": "x"}, headers=CSRF),
                       client.delete(f"{url}{query}", headers=CSRF)):
              assert resp.status_code == 404 and resp.json()["detail"] == templates.TEMPLATE_NOT_FOUND

  def test_template_of_another_organisation_is_404_everywhere(owner_client, outsider, db, bluebay):
      theirs = make_template(db, outsider, bluebay)
      url = f"/api/reports/templates/{theirs.id}"
      for method, path, body in (("GET", url, None), ("PATCH", url, {"version": 1, "name": "x"}),
                                 ("PUT", f"{url}/shares", {"roles": []}), ("POST", f"{url}/clone", {"name": "x"}),
                                 ("DELETE", url, None), ("POST", f"{url}/run", {}),
                                 ("POST", f"{url}/export", {"format": "csv"})):
          assert owner_client.request(method, path, json=body, headers=CSRF).status_code == 404, (method, path)

  def test_shared_template_runs_in_viewer_scope(owner_client, app, db, tenant, calls, lead):
      reader_role = Role(tenant_id=tenant.id, name="Reader", caps=["reports.view"]); db.add(reader_role); db.commit()
      reader = make_member(db, tenant, "reader@test.com", reader_role)
      tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id, reader_role.id]}).json()["id"]
      rows = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/run", json={}, headers=CSRF) \
          .json()["tables"][0]["rows"]
      assert [r["caller_id"] for r in rows] == ["+15550002222"]  # support only, as the lead's own access
      columns = authenticate(TestClient(app), reader).post(f"/api/reports/templates/{tid}/run", json={},
                                                         headers=CSRF).json()["tables"][0]["columns"]
      assert "ai_summary" not in {c["key"] for c in columns}  # no calls.view: no summaries

  def test_shared_template_chip_hides_out_of_scope_people(owner_client, app, db, lead, directory):
      tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]},
                 shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
      chips = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/run", json={},
                                                     headers=CSRF).json()["chips"]
      assert "Person: Omar Haddad" in chips and not any("Sara Ali" in c for c in chips)

  def test_running_with_changed_filters_needs_manage(owner_client, manager_client, db):
      tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
      url = f"/api/reports/templates/{tid}/run"
      # manager holds reports.build (Task 1); that doesn't let a recipient run their own filters
      refused = manager_client.post(url, json={"filters": {"range": "today"}}, headers=CSRF)
      assert refused.status_code == 403 and refused.json()["detail"] == templates.NOT_YOURS
      assert "Date: today" in owner_client.post(url, json={"filters": {"range": "today"}}, headers=CSRF).json()["chips"]

  def test_missing_department_answers_409(owner_client, db, tenant):
      tid = save(owner_client, filters={**DAY, "departments": ["billing"]}).json()["id"]
      tenant.department_extensions = {"support": "1002"}; db.commit()
      url = f"/api/reports/templates/{tid}"
      assert owner_client.get(url).json()["problem"] == templates.MISSING_DEPARTMENT
      for resp in (owner_client.post(f"{url}/run", json={}, headers=CSRF),
                   owner_client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF)):
          assert resp.status_code == 409 and resp.json()["detail"] == templates.MISSING_DEPARTMENT

  def test_unreadable_saved_filters_refuse_and_can_be_deleted(owner_client, db, owner, tenant):
      t = make_template(db, owner, tenant, filters={"range": "fortnight"})
      url = f"/api/reports/templates/{t.id}"
      body = owner_client.get(url).json()
      assert body["filters"] is None and body["problem"] == templates.UNREADABLE
      assert owner_client.post(f"{url}/run", json={}, headers=CSRF).status_code == 409
      assert owner_client.delete(url, headers=CSRF).status_code == 204

  def test_template_download_file_name_is_report_key_and_time(owner_client, db, calls):
      tid = save(owner_client, name='Weekly" ; filename="evil.exe').json()["id"]
      resp = owner_client.post(f"/api/reports/templates/{tid}/export", json={"format": "csv"}, headers=CSRF)
      assert re.fullmatch(r'attachment; filename="call-detail-\d{8}-\d{6}\.csv"', resp.headers["content-disposition"])
      line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).one()
      assert line.details["template"] == tid and line.details["report"] == "call_detail"

  def test_template_runs_share_the_per_person_run_limit(owner_client):
      tid = save(owner_client).json()["id"]
      assert all(owner_client.post("/api/reports/call_detail", json={"filters": DAY}, headers=CSRF).status_code == 200
                 for _ in range(30))
      assert owner_client.post(f"/api/reports/templates/{tid}/run", json={}, headers=CSRF).status_code == 429
  ```
  New matrix rows:
  ```python
  Row("GET", "/api/reports/templates", outsider(MANAGERS, HIDDEN)),
  Row("GET", "/api/reports/templates/{template_id}", outsider(MANAGERS, HIDDEN)),
  Row("POST", "/api/reports/templates/{template_id}/run", outsider(MANAGERS, HIDDEN), body={}),
  Row("POST", "/api/reports/templates/{template_id}/export", outsider({**MANAGERS, "manager_no_export": DENY}, HIDDEN),
      body={"format": "csv"}),  # reports.export
  ```
- [ ] **Step 2: Run the tests.** `... tests/test_report_templates_router.py tests/test_permission_matrix.py`. Expected: FAIL with 405 or 404 on the new routes, and unknown matrix routes.
- [ ] **Step 3: Implement** the interfaces.
  - The run uses `REPORTS[template.report_key].build(db, scope, template_request(..., page_size=body.page_size), report_context(db, scope, for_export=False))`.
  - The phase-1 tests guard the extraction: `test_reports_router.py:173-193` covers export audit and rate limits.
- [ ] **Step 4: Run the tests again.** `... tests/test_report_templates_router.py tests/test_reports_router.py tests/test_report_builders.py tests/test_permission_matrix.py`. Expected: all pass except the two known matrix cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/routers/reports.py backend/routers/report_templates.py backend/schemas/report_templates.py tests/test_report_templates_router.py tests/test_permission_matrix.py
  git commit -m "feat(reports): list, open, run and download report templates in the viewer's access

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Nothing outlives a department, a member, a caller or the history

**Files:**
- Modify: `backend/services/reports/templates.py`. Add `prune_department_shares`, `remove_owned`, `name_caller` and `remove_with_caller_numbers`.
- Modify: `backend/routers/tenants.py:310-313`. Prune shares next to `staff_pins.prune`.
- Modify: `backend/services/memberships.py:405-418`. In `remove_member`, call `remove_owned` before `db.delete(membership)` (`:412`).
- Modify: `backend/services/caller_data.py:494-502`. Add a `report_templates` Finder before `audit_lines`.
- Modify: `backend/services/org_erasure.py:64-72`. In `clear_history`, delete the templates that have a caller number. This is not added to `erased`, so the response stays as it is.
- Modify: `tests/test_caller_data.py:202-203`. The expected `erased` gains `"report_templates": 0`.
- Test: `tests/test_report_template_lifecycle.py` (new), and `tests/test_org_erasure.py`.

**Interfaces:**
- Produces:
  - `prune_department_shares(db, tenant_id: int, kept: set[str]) -> int`. It is one `DELETE` of the department shares of the organisation's templates whose department is not in `kept`, and returns the rowcount.
  - `remove_owned(db, scope, membership: Membership, request=None) -> int`. It writes `reports.template_deleted` `{report, shares: n, why: "owner_removed"}` per template, deletes them, and returns the count.
  - `name_caller(db, tenant_id, numbers: tuple[str, ...], is_theirs: Callable[[str | None], bool]) -> list[ReportTemplate]`. It returns the templates whose saved `caller_number` is theirs. `caller_data` passes `caller.numbers` (normalised E.164) and `caller.is_theirs`.
    - An exact match (`caller_match` missing or `"exact"`) is theirs when `is_theirs(caller_number)`.
    - A starts-with match is theirs when the prefix has at least 6 digits (`PREFIX_DIGITS = 6`) and the digits of one of `numbers` start with the prefix's digits. A shorter prefix, such as `+1`, names a country or an area, not a caller, and stays.
    - The organisation's own templates only: an all-organisations template never holds a caller number (Ruling 11).
  - `remove_with_caller_numbers(db, tenant_id) -> int`.
  - In `caller_data.py`: `Finder("report_templates", "Report templates naming the number", _find_templates, None, _erase_templates)`. Its summary is "Erase deletes these templates."
  - The audit action `reports.template_shares_removed` `{departments: [removed keys, sorted], shares: n}`, written in the tenant update only when n > 0.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_template_lifecycle.py`:
  ```python
  def put_departments(client, tenant, extensions):
      return client.put(f"/api/tenants/{tenant.id}", json={"department_extensions": extensions}, headers=CSRF)

  def test_department_share_dropped_on_department_removal(owner_client, db, owner, tenant):
      t = make_template(db, owner, tenant, departments=["billing", "support"])
      assert put_departments(owner_client, tenant, {"support": "1002"}).status_code == 200
      db.expire_all()
      assert [s.department for s in db.get(ReportTemplate, t.id).shares] == ["support"]
      line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_shares_removed")).one()
      assert line.details == {"departments": ["billing"], "shares": 1}

  def test_recreated_department_revives_no_share(owner_client, app, db, owner, tenant):
      t = make_template(db, owner, tenant, departments=["billing"])
      put_departments(owner_client, tenant, {"support": "1002"})
      put_departments(owner_client, tenant, {"billing": "1001", "support": "1002"})
      db.expire_all()
      assert db.get(ReportTemplate, t.id).shares == []
      billing = authenticate(TestClient(app), make_member(db, tenant, "b@test.com", MemberRole.manager, departments=["billing"]))
      assert billing.get(f"/api/reports/templates/{t.id}").status_code == 404

  def test_removed_member_templates_deleted_and_audited(owner_client, manager_client, app, db, tenant):
      boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
      private = make_template(db, boss, tenant)
      shared = make_template(db, boss, tenant, role_ids=[roles.builtin(db, "manager").id])
      assert owner_client.delete(f"/api/tenants/{tenant.id}/members/{boss.id}", headers=CSRF).status_code < 300
      db.expire_all()
      assert db.get(ReportTemplate, private.id) is None and db.get(ReportTemplate, shared.id) is None
      assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 0
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_deleted")).all()
      assert sorted(l.target_id for l in lines) == sorted([str(private.id), str(shared.id)])
      assert {l.details["why"] for l in lines} == {"owner_removed"}
      assert manager_client.get("/api/reports/templates").json()["shared"] == []

  def test_caller_erase_removes_templates_naming_the_number(db, tenant, owner):
      theirs = make_template(db, owner, tenant, filters={"caller_number": "+1 555 000 1111"})
      prefix = make_template(db, owner, tenant, filters={"caller_number": "+1555000111", "caller_match": "starts_with"})
      country = make_template(db, owner, tenant, filters={"caller_number": "+1", "caller_match": "starts_with"})
      other = make_template(db, owner, tenant, filters={"caller_number": "+15550009999"})
      caller = caller_data.find_caller(db, tenant, "+15550001111")
      assert {s["key"]: s["count"] for s in caller_data.search(caller)["sources"]}["report_templates"] == 2
      assert caller_data.erase(caller)["report_templates"] == 2
      db.commit(); db.expire_all()
      assert db.get(ReportTemplate, theirs.id) is None and db.get(ReportTemplate, prefix.id) is None  # 10-digit prefix
      assert db.get(ReportTemplate, country.id) is not None and db.get(ReportTemplate, other.id) is not None
  ```
  The file's imports:
  ```python
  from fastapi.testclient import TestClient
  from sqlalchemy import func, select

  from backend.models import AuditEvent, MemberRole, ReportTemplate, ReportTemplateShare
  from backend.services import caller_data, roles
  from tests.conftest import authenticate, make_member
  from tests.report_helpers import make_template
  from tests.test_reports_router import CSRF
  ```
  `tests/test_org_erasure.py` adds `ReportTemplate` and `ReportTemplateShare` to its `backend.models` import (Task 2 already needs them for `populate()`).
  In `tests/test_org_erasure.py`, after the clear-history tests:
  ```python
  def test_clear_history_deletes_templates_that_name_a_caller_number(super_admin_client, db, two_orgs):
      org, _made, other, _ = two_orgs
      assert _clear(super_admin_client, org.id).status_code == 200
      db.expire_all()
      names = lambda tid: sorted(db.scalars(select(ReportTemplate.name).where(ReportTemplate.tenant_id == tid)))
      assert names(org.id) == ["Monthly"]            # the caller-number one went
      assert names(other.id) == ["Monthly", "Weekly"]  # the other organisation's stay
  ```
- [ ] **Step 2: Run the tests.** `... tests/test_report_template_lifecycle.py tests/test_org_erasure.py tests/test_caller_data.py`. Expected: FAIL. The shares are still there, the templates survive, and the `report_templates` key is missing.
- [ ] **Step 3: Implement** the interfaces.
  - In `update_tenant`, when `"department_extensions" in changes and changes["department_extensions"] is not None`:
    1. Compute `removed = set(before_keys) - set(new_keys)` from `before["department_extensions"]`.
    2. Call `prune_department_shares(db, tenant.id, set(new_keys))`.
    3. When it returns n > 0, call `_audit(db, "reports.template_shares_removed", scope, tenant, request, details={...})`.
  - `name_caller` reads at most the organisation's 500 templates and applies the exact and starts-with rules above to the stored dict, so an unreadable template that names the number goes too.
  - If importing `templates` into `memberships.py` or `caller_data.py` makes a cycle, import inside the function.
- [ ] **Step 4: Run the tests again.** `... tests/test_report_template_lifecycle.py tests/test_org_erasure.py tests/test_caller_data.py tests/test_members_router.py tests/test_tenants_router.py tests/test_staff_directory.py`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/templates.py backend/routers/tenants.py backend/services/memberships.py backend/services/caller_data.py backend/services/org_erasure.py tests/test_report_template_lifecycle.py tests/test_org_erasure.py tests/test_caller_data.py
  git commit -m "feat(reports): templates go with a removed department, member, erased caller or cleared history

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: The Reports page lists templates, and the audit log names the new actions

**Files:**
- Create: `frontend/src/features/reports/templates.ts`, with types and API.
- Create: `frontend/src/features/reports/TemplateSections.tsx`
- Modify: `frontend/src/features/reports/ReportsPage.tsx:31-46`. The existing list becomes the "Ready-made" section, followed by `<TemplateSections />`.
- Modify: `frontend/src/features/reports/test-utils.ts`. Add the mocks below.
- Modify: `frontend/src/features/audit/describe.ts:42,272,447-453`. Add labels and summaries, and `report_templates: ["report template", "report templates"]` to `CALLER_DATA_WORDS`, so an "Erased a caller's data" line counts templates (Task 6's Finder key).
- Test: `frontend/src/features/reports/ReportsPage.test.tsx` and `frontend/src/features/audit/describe.test.ts`

**Interfaces:**
- Consumes: Task 5's `TemplateList` and `TemplateSummary` shapes.
- Produces in `templates.ts`:
  - Types `TemplateSummary`, `ShareOptions`, `Shares`, `TemplateList` and `ReportTemplate` (`TemplateOut`), mirroring the schemas. `report_key` is a `string`, not `ReportKey`, because Project 5 adds `custom`.
  - `templateKeys = { all: ["reports", "templates"], list: (tenantId), one: (id, tenantId), run: (id, req) }`
  - `templatesQuery(tenantId: number | null)`, `templateQuery(id: number, tenantId: number | null)`
  - `runTemplate(id, req: TemplateRunRequest, tenantId, signal?)`, `saveTemplate(body, tenantId)`, `changeTemplate(id, body, tenantId)`, `shareTemplate(id, shares, tenantId)`, `cloneTemplate(id, name, tenantId)`, `deleteTemplate(id, tenantId)`, `downloadTemplate(id, { format, sort, desc }, tenantId) -> Promise<string>`
  - `templateHref(t: TemplateSummary, operator: boolean) -> string`: `/reports/t/{id}`, plus `?tenant_id={t.tenant_id}` for an operator when it is set.
- Produces in `test-utils.ts`: `makeTemplateSummary(overrides)`, `makeTemplate(overrides)`, `mockTemplateList(list | {status})`, `mockTemplate(template | {status})`, `mockTemplateRun(result | {status, detail})`. GET mocks return the captured query `URLSearchParams[]`, as `mockCatalog` does. POST, PATCH and PUT mocks (this one and Tasks 8–10's) return the parsed JSON bodies, `unknown[]`, so tests read `runs[0]` directly.
- Screen copy:
  - Section headings (h2): "Ready-made", "My templates", "Shared with me".
  - A row's second line is "{report title} · Private", "{report title} · Shared with Billing, Manager" or "{report title} · From Ana Kaya".
  - My templates is empty for someone who can build: "No templates yet. Open a report, set its filters and choose Save as template." It is hidden for someone who can't build and has none.
  - Shared with me is empty: "Nothing is shared with you yet."
  - Templates fail to load: an inline "Couldn't load your templates" with Try again, under the Ready-made list, which stays.
- Audit labels:
  - `reports.template_saved` "Saved a report template"
  - `reports.template_changed` "Changed a report template"
  - `reports.template_shared` "Shared a report template"
  - `reports.template_cloned` "Cloned a report template"
  - `reports.template_deleted` "Deleted a report template"
  - `reports.template_shares_removed` "Took a removed department off report templates"
- Audit summaries:
  - The report's title from `d.report` for saved, changed, cloned and deleted. A deleted one with `why: "owner_removed"` adds ", with its owner".
  - For shared: "With 2 roles and 1 department", or "Private" when both are empty.

- [ ] **Step 1: Write the failing tests.** In `ReportsPage.test.tsx`:
  ```tsx
  it("lists ready-made reports, my templates and templates shared with me", async () => {
    mockCatalog();
    mockTemplateList({ mine: [makeTemplateSummary({ id: 12, name: "Weekly sales", shared_with: ["Billing", "Manager"] })],
      shared: [makeTemplateSummary({ id: 13, name: "Support week", is_owner: false, owner_name: "Ana Kaya" })],
      share_options: null, can_build: true });
    open();
    for (const name of ["Ready-made", "My templates", "Shared with me"]) expect(await screen.findByRole("heading", { level: 2, name })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Weekly sales.*Call detail · Shared with Billing, Manager/ })).toHaveAttribute("href", "/reports/t/12");
    expect(screen.getByRole("link", { name: /Support week.*From Ana Kaya/ })).toHaveAttribute("href", "/reports/t/13");
  });
  it("says how to make a template when there are none", async () => {
    mockCatalog(); mockTemplateList({ mine: [], shared: [], share_options: null, can_build: true });
    open();
    expect(await screen.findByText("No templates yet. Open a report, set its filters and choose Save as template.")).toBeInTheDocument();
    expect(screen.getByText("Nothing is shared with you yet.")).toBeInTheDocument();
  });
  it("keeps the ready-made list when templates can't load", async () => {
    mockCatalog(); mockTemplateList({ status: 500 });
    open();
    expect(await screen.findByText("Couldn't load your templates")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Call detail/ })).toBeInTheDocument();
  });
  ```
  The existing first test now checks the four ready-made links inside the "Ready-made" list: `within(screen.getByRole("list", { name: "Ready-made" }))`. In `describe.test.ts`:
  ```ts
  expect(eventLabel("reports.template_shared")).toBe("Shared a report template");
  expect(eventSummary(event("reports.template_saved", { report: "call_detail", filters: {}, shares: { roles: 0, departments: 0 } }))).toBe("Call detail");
  expect(eventSummary(event("reports.template_shared", { roles: [3, 4], departments: ["billing"] }))).toBe("With 2 roles and 1 department");
  expect(eventSummary(event("reports.template_deleted", { report: "put_through", shares: 0, why: "owner_removed" }))).toBe("Put through, with its owner");
  expect(eventSummary(event("caller_data.erased", { erased: { calls: 1, report_templates: 2 } }))).toBe("erased 1 call, 2 report templates");
  ```
- [ ] **Step 2: Run the tests.** `npx vitest run src/features/reports/ReportsPage.test.tsx src/features/audit/describe.test.ts`. Expected: FAIL (no headings, unknown labels).
- [ ] **Step 3: Implement.**
  - Each section is a `<section aria-labelledby>` with an h2, and a hairline `<ul aria-label={heading}>` in the existing row style.
  - The ready-made `<ul>` gets `aria-label="Ready-made"`.
  - Rows stack below 768px, and a long name wraps (`wrap-anywhere`), so nothing scrolls sideways at 390px.
- [ ] **Step 4: Run the tests again.** `npx vitest run src/features/reports src/features/audit`, then `npx tsc -b --noEmit`, then `npm run lint`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/templates.ts frontend/src/features/reports/TemplateSections.tsx frontend/src/features/reports/ReportsPage.tsx frontend/src/features/reports/ReportsPage.test.tsx frontend/src/features/reports/test-utils.ts frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts
  git commit -m "feat(reports): My templates and Shared with me on the Reports page

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 8: The template page at /reports/t/:id

**Files:**
- Create: `frontend/src/features/reports/ReportBody.tsx`. Extract `ReportPage.tsx:63-118` (pending, error, empty and rendered body) unchanged.
- Create: `frontend/src/features/reports/TemplatePage.tsx`
- Modify: `frontend/src/features/reports/ReportPage.tsx`. Use `ReportBody`.
- Modify: `frontend/src/features/reports/ReportHeader.tsx:16-26`. Add an optional `title?: string` that overrides `result.title`.
- Modify: `frontend/src/features/reports/DownloadMenu.tsx`. Add optional `templateId?: number` and `tenantId?: number | null`; when set, it calls `downloadTemplate` and sends no filters.
- Modify: `frontend/src/router.tsx:95`. Add `{ path: "reports/t/:id", lazy: ... TemplatePage }` in the `reports.view` group.
- Test: `frontend/src/features/reports/TemplatePage.test.tsx` (new). `ReportPage.test.tsx` and `DownloadMenu.test.tsx` keep passing unchanged.

**Interfaces:**
- Consumes: Task 7's API and `ReportBody({ reportKey, query, view, onSort, onPageChange, onClear?, canDownload })`. `onClear` becomes optional in the extraction; `ReportPage` keeps passing it, so its behaviour doesn't change.
- Produces: `TemplatePage`, which holds three pieces of local state:
  - `view` (page, sort, desc): it starts from the template and is never written to the URL.
  - `edited: ReportFilters | null`: only for `can_manage`.
  - `saved` status.
  - Behaviour:
    - The tenant comes from `?tenant_id=` for an operator only, as `parseReportFilters` reads it.
    - Chips: for `can_manage`, `<FilterChips filters={edited ?? template.filters} catalog={catalog} onChange={setEdited}>`. Everyone else gets the static pills below.
    - `ReportBody`'s `onClear`: for `can_manage`, it sets `edited` to the default `ReportFilters` (Clear filters shows). For everyone else it is undefined, and `ReportBody` hides Clear filters when `onClear` is missing.
    - `template.filters === null` (unreadable): no chips and no run; only the `problem` Alert, Clone hidden, and Delete for `can_manage`.
    - The run sends `filters` only while `edited` is set.
    - **Save changes** (primary, shown only while `edited` is set) PATCHes `{ version, filters: edited, sort, desc }`. It then shows a polite status line, "Saved", and refetches the template.
    - A 409 `STALE` shows under the button with a "Reload" link button.
- Screen copy:
  - Title: the template's name. Subtitle: `{report_title} · {period}`, then the phase-1 second line.
  - Non-managers see `result.chips` as a static list of pills (`<ul aria-label="Filters">`), then "Clone this template to change its filters." in Quiet Ink.
  - `problem` set: an Alert with the problem's text. For `can_manage` it adds "Change its departments and save it." for a missing or outside department, and nothing else for unreadable. The run isn't asked for.
  - 404: an EmptyState titled "This template isn't here any more", described "It may have been deleted, or it's no longer shared with you.", with an "All reports" link.

- [ ] **Step 1: Write the failing tests** in `TemplatePage.test.tsx`. Render with `renderRoutes([{ path: "/reports/t/:id", element: <TemplatePage /> }], { path: "/reports/t/12", me })`:
  ```tsx
  it("runs the template and shows its name as the title", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", report_key: "call_detail" }));
    const runs = mockTemplateRun(makeReportResult({ key: "call_detail", title: "Call detail" }));
    open(makeMe("manager"));
    expect(await screen.findByRole("heading", { level: 1, name: "Weekly sales" })).toBeInTheDocument();
    expect(runs[0]).toEqual({ page: 1, page_size: 50, sort: null, desc: true });  // no filters
  });
  it("shows a colleague's template's filters read only, with how to change them", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ is_owner: false, can_manage: false })); mockTemplateRun(makeReportResult());
    open(makeMe("manager"));
    const chips = await screen.findByRole("list", { name: "Filters" });
    expect(within(chips).getByText("Date: last 7 days")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Date:/ })).not.toBeInTheDocument();
    expect(screen.getByText("Clone this template to change its filters.")).toBeInTheDocument();
  });
  it("lets the owner change a filter, see it, and save it", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ version: 3 })); const runs = mockTemplateRun(makeReportResult());
    const patches = mockTemplatePatch(makeTemplate({ version: 4 }));
    const { user } = open(makeMe("manager"));
    await user.click(await screen.findByRole("button", { name: /^Date:/ }));
    await user.click(screen.getByRole("radio", { name: "Today" }));   // FilterChips' date editor
    await waitFor(() => expect(runs).toHaveLength(2));
    expect((runs[1] as ReportRequest).filters.range).toBe("today");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(patches[0]).toMatchObject({ version: 3, filters: { range: "today" } });
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
  });
  it("says the template is gone when it was deleted or unshared", async () => {
    mockCatalog(); mockTemplate({ status: 404 });
    open(makeMe("manager"));
    expect(await screen.findByText("This template isn't here any more")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All reports" })).toHaveAttribute("href", "/reports");
  });
  it("says why a template can't run, and doesn't run it", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ problem: "This template names a department that no longer exists" }));
    const runs = mockTemplateRun(makeReportResult());
    open(makeMe("manager"));
    expect(await screen.findByText("This template names a department that no longer exists")).toBeInTheDocument();
    expect(screen.getByText("Change its departments and save it.")).toBeInTheDocument();
    expect(runs).toEqual([]);
  });
  it("shows only the problem and Delete for a template whose filters can't be read", async () => {
    mockCatalog();
    mockTemplate(makeTemplate({ filters: null, can_manage: true,
      problem: "This template's filters can't be used any more. Change them and save it again." }));
    const runs = mockTemplateRun(makeReportResult());
    open(makeMe("manager"));
    expect(await screen.findByText(/filters can't be used any more/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Date:/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
    expect(runs).toEqual([]);
  });
  it("downloads through the template, without sending filters", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ id: 12 })); mockTemplateRun(makeReportResult());
    const asked = mockTemplateExport();
    const { user } = open(makeMe("manager"));
    await user.click(await screen.findByRole("button", { name: "Download" }));
    await user.click(screen.getByRole("menuitem", { name: "CSV" }));
    expect(asked[0]).toEqual({ format: "csv", sort: null, desc: true });
  });
  ```
  Add `mockTemplatePatch` and `mockTemplateExport` to `test-utils.ts`. The "Today" control name follows FilterChips' date editor as built; adjust the query to it, not the editor to the test.
- [ ] **Step 2: Run the tests.** `npx vitest run src/features/reports/TemplatePage.test.tsx`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** the interfaces.
  - The page wraps in `.report-print` with `PRINT_PAGE` and `usePrintLightTheme()`, as `ReportPage` does, so it prints the same way.
  - Download shows when `can(user, "reports.export") && catalog.can_export`.
- [ ] **Step 4: Run the tests again.** `npx vitest run src/features/reports`, then `npx tsc -b --noEmit`, then `npm run lint`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/ReportBody.tsx frontend/src/features/reports/TemplatePage.tsx frontend/src/features/reports/TemplatePage.test.tsx frontend/src/features/reports/ReportPage.tsx frontend/src/features/reports/ReportHeader.tsx frontend/src/features/reports/DownloadMenu.tsx frontend/src/features/reports/test-utils.ts frontend/src/router.tsx
  git commit -m "feat(reports): open a template at /reports/t/:id, run in your own access, and save changes

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: Save as template with sharing, Share, and Clone

**Files:**
- Create: `frontend/src/features/reports/ShareFields.tsx`
- Create: `frontend/src/features/reports/SaveTemplateDialog.tsx`
- Modify: `frontend/src/features/reports/ReportPage.tsx:134-146`. Add **Save as template** next to Print and Download, for `reports.build`.
- Modify: `frontend/src/features/reports/TemplatePage.tsx`. Add **Share…** (`can_manage` and `share_options` set) and **Clone…** (`reports.build`).
- Test: `frontend/src/features/reports/SaveTemplateDialog.test.tsx` (new)

**Interfaces:**
- Consumes: `saveTemplate`, `shareTemplate`, `cloneTemplate` and `templatesQuery` (Task 7).
- Produces:
  - `ShareFields({ options: ShareOptions, value: Shares, onChange, disabled })`.
    - Two `<fieldset>`s, legends "Roles" and "Departments", each a checkbox per option. A fieldset with no options is left out.
    - Above them, the hint "Everyone it's shared with sees only the calls their own access allows." (S1, said plainly).
  - `SaveTemplateDialog({ mode: "save" | "clone" | "share", ... })`. It uses one dialog, react-hook-form and zod. Name is 1–80 characters after trimming. The dialog shows:
    - `save`: title "Save as template", a Name field, then "Share with (optional)" with `ShareFields` when `share_options` is set. Otherwise, in the all-organisations view, it shows the line "Templates saved across all organisations are private."
    - `clone`: title "Clone template", Name prefilled with `Copy of {name}` cut to 80 characters, and no sharing.
    - `share`: title "Share {name}", `ShareFields` only.
    - Buttons: the primary is "Save template", "Clone" or "Save sharing", beside Cancel. While pending, the primary shows a spinner with "Saving…" and is disabled, and the dialog can't close.
  - After save or clone, it navigates to `templateHref(result)`. After share, it closes and announces "Sharing saved" in a polite status line on the page.
  - Server errors: a 422 for a field shows under Name, which takes focus. Anything else (a 403 or 409) shows in a `FormError` above the buttons. No toast.

- [ ] **Step 1: Write the failing tests:**
  ```tsx
  it("saves the report as shown, private by default, and opens it", async () => {
    mockCatalog(); mockReport(makeReportResult()); mockTemplateList({ mine: [], shared: [], share_options: null, can_build: true });
    const saved = mockTemplateSave(makeTemplate({ id: 21 }));
    const { user, router } = renderReport("/reports/call_detail?range=today", makeMe("manager"));
    await user.click(await screen.findByRole("button", { name: "Save as template" }));
    const dialog = screen.getByRole("dialog", { name: "Save as template" });
    await user.type(within(dialog).getByLabelText("Name"), "Today's calls");
    await user.click(within(dialog).getByRole("button", { name: "Save template" }));
    expect(saved[0]).toMatchObject({ name: "Today's calls", report_key: "call_detail",
      filters: { range: "today" }, shares: { roles: [], departments: [] } });
    await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/21"));
    expect(screen.queryByRole("group", { name: "Roles" })).not.toBeInTheDocument();
  });
  async function openSaveDialog(me = makeMe("manager"), shareOptions: ShareOptions | null = null) {
    mockCatalog(); mockReport(makeReportResult());
    mockTemplateList({ mine: [], shared: [], share_options: shareOptions, can_build: true });
    const rendered = renderReport("/reports/call_detail?range=today", me);
    await rendered.user.click(await screen.findByRole("button", { name: "Save as template" }));
    return { ...rendered, dialog: screen.getByRole("dialog", { name: "Save as template" }) };
  }
  it("offers roles and departments to someone who can share", async () => {
    const saved = mockTemplateSave(makeTemplate({ id: 21 }));
    const { user, dialog } = await openSaveDialog(makeMe("owner"),
      { roles: [{ id: 3, name: "Manager" }], departments: [{ key: "sales", label: "Sales" }] });
    await user.type(within(dialog).getByLabelText("Name"), "Sales week");
    await user.click(within(within(dialog).getByRole("group", { name: "Roles" })).getByRole("checkbox", { name: "Manager" }));
    await user.click(within(within(dialog).getByRole("group", { name: "Departments" })).getByRole("checkbox", { name: "Sales" }));
    await user.click(within(dialog).getByRole("button", { name: "Save template" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({ shares: { roles: [3], departments: ["sales"] } });
  });
  it("saves once when Save is pressed twice", async () => {
    const saved = mockTemplateSave(makeTemplate({ id: 21 }), { delayMs: 50 });
    const { user, dialog } = await openSaveDialog();
    await user.type(within(dialog).getByLabelText("Name"), "Today's calls");
    await user.dblClick(within(dialog).getByRole("button", { name: "Save template" }));
    await waitFor(() => expect(saved).toHaveLength(1));
  });
  it("shows a refused name under the field and focuses it", async () => {
    mockTemplateSave({ status: 422, detail: [{ loc: ["body", "name"], msg: "Value error, Take the control characters out of the name." }] });
    const { user, dialog } = await openSaveDialog();
    await user.type(within(dialog).getByLabelText("Name"), "Weekly");
    await user.click(within(dialog).getByRole("button", { name: "Save template" }));
    expect(await within(dialog).findByText(/Take the control characters out of the name/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Name")).toHaveFocus();
  });
  it("has no Save as template without Build and save reports", async () => {
    mockCatalog(); mockReport(makeReportResult());
    renderReport("/reports/call_detail?range=today", withCaps(makeMe("manager"), { remove: ["reports.build"] }));
    expect(await screen.findByRole("button", { name: "Print" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save as template" })).not.toBeInTheDocument();
  });
  it("clones a template into a private copy and opens it", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", is_owner: false, can_manage: false }));
    mockTemplateRun(makeReportResult());
    const cloned = mockTemplateClone(makeTemplate({ id: 22, name: "Copy of Weekly sales" }));
    const { user, router } = renderRoutes([{ path: "/reports/t/:id", element: <TemplatePage /> }],
      { path: "/reports/t/12", me: makeMe("manager") });
    await user.click(await screen.findByRole("button", { name: "Clone…" }));
    const dialog = screen.getByRole("dialog", { name: "Clone template" });
    expect(within(dialog).getByLabelText("Name")).toHaveValue("Copy of Weekly sales");
    await user.click(within(dialog).getByRole("button", { name: "Clone" }));
    await waitFor(() => expect(cloned).toHaveLength(1));
    expect(cloned[0]).toEqual({ name: "Copy of Weekly sales" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/reports/t/22"));
  });
  it("changes who a template is shared with", async () => {
    mockCatalog();
    mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, shares: { roles: [3], departments: [] } }));
    mockTemplateList({ mine: [], shared: [], can_build: true,
      share_options: { roles: [{ id: 3, name: "Manager" }], departments: [{ key: "sales", label: "Sales" }] } });
    mockTemplateRun(makeReportResult());
    const shared = mockTemplateShare(makeTemplate({ id: 12, shares: { roles: [], departments: ["sales"] } }));
    const { user } = renderRoutes([{ path: "/reports/t/:id", element: <TemplatePage /> }],
      { path: "/reports/t/12", me: makeMe("owner") });
    await user.click(await screen.findByRole("button", { name: "Share…" }));
    const dialog = screen.getByRole("dialog", { name: "Share Weekly sales" });
    const manager = within(dialog).getByRole("checkbox", { name: "Manager" });
    expect(manager).toBeChecked();
    await user.click(manager);
    await user.click(within(dialog).getByRole("checkbox", { name: "Sales" }));
    await user.click(within(dialog).getByRole("button", { name: "Save sharing" }));
    await waitFor(() => expect(shared).toHaveLength(1));
    expect(shared[0]).toEqual({ roles: [], departments: ["sales"] });
    expect(await screen.findByRole("status")).toHaveTextContent("Sharing saved");
  });
  ```
  Add `mockTemplateSave`, `mockTemplateClone`, `mockTemplateShare` and `renderReport` to `test-utils.ts`. `withCaps` comes from `src/test/caps.ts`.
- [ ] **Step 2: Run the tests.** `npx vitest run src/features/reports/SaveTemplateDialog.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces.
  - The Save body is the page's `filters` without `tenant_id`, plus `view.sort` and `view.desc`. The server drops defaults.
  - The tenant goes in the query for operators, as phase 1's `tenantQuery`.
- [ ] **Step 4: Run the tests again.** `npx vitest run src/features/reports`, then `npx tsc -b --noEmit`, then `npm run lint`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/ShareFields.tsx frontend/src/features/reports/SaveTemplateDialog.tsx frontend/src/features/reports/SaveTemplateDialog.test.tsx frontend/src/features/reports/ReportPage.tsx frontend/src/features/reports/TemplatePage.tsx frontend/src/features/reports/test-utils.ts
  git commit -m "feat(reports): Save as template with sharing, Share and Clone

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 10: Deleting a template through the Danger zone

**Files:**
- Create: `frontend/src/components/common/danger-zone.tsx`. Move `DangerRow`, `ConfirmByName` and `NameForm` here from `frontend/src/features/tenants/DangerZone.tsx:69-79,227-369` (`ConfirmByNameProps` starts at `:227`), and add the card as `DangerZoneCard({ children })`.
- Modify: `frontend/src/features/tenants/DangerZone.tsx`. Import the moved pieces; its behaviour doesn't change.
- Create: `frontend/src/features/reports/DeleteTemplate.tsx`
- Modify: `frontend/src/features/reports/TemplatePage.tsx`. Show `<DeleteTemplate>` at the foot for `can_manage`.
- Test: `frontend/src/features/reports/DeleteTemplate.test.tsx` (new). `frontend/src/features/tenants/DangerZone.test.tsx` stays unchanged and must pass.

**Interfaces:**
- Produces:
  - `ConfirmByName` gains `nameLabel: string`. The tenant callers pass "Type the organisation's name to confirm".
  - `DeleteTemplate({ template, tenantId })`. The row is "Delete template", described "Deletes it for everyone it's shared with. Files already downloaded stay as they are. This can't be undone.", with the button "Delete template…".
  - The dialog:
    - Title "Delete {name}"; consequence "This template is deleted for everyone it's shared with, and can't be brought back."
    - Note "Clone it first if you want to keep a copy.", shown only when it is shared.
    - `nameLabel` "Type the template's name to confirm"; confirm label "Delete template".
  - On success it invalidates `templateKeys.all`, navigates to `/reports`, and shows the toast "Deleted {name}". This is the one result toast, as a removal in DESIGN.md's Danger zone has. A 403 or 404 shows above the buttons.

- [ ] **Step 1: Write the failing tests:**
  ```tsx
  it("deletes the template once its name is typed, starting on Cancel", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", can_manage: true, shared_with: ["Manager"] }));
    mockTemplateRun(makeReportResult()); const deleted = mockTemplateDelete();
    const { user, router } = open(makeMe("manager"));
    const zone = await screen.findByRole("region", { name: "Danger zone" });
    await user.click(within(zone).getByRole("button", { name: "Delete template…" }));
    const dialog = screen.getByRole("alertdialog", { name: "Delete Weekly sales" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    const confirm = within(dialog).getByRole("button", { name: "Delete template" });
    expect(confirm).toBeDisabled();
    expect(within(dialog).getByText("Clone it first if you want to keep a copy.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Type the template's name to confirm"), "Weekly sales");
    await user.click(confirm);
    await waitFor(() => expect(deleted).toHaveLength(1));
    await waitFor(() => expect(router.state.location.pathname).toBe("/reports"));
  });
  it("isn't offered to someone who can't change the template", async () => {
    mockCatalog(); mockTemplate(makeTemplate({ can_manage: false, is_owner: false })); mockTemplateRun(makeReportResult());
    open(makeMe("manager"));
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
  });
  ```
- [ ] **Step 2: Run the tests.** `npx vitest run src/features/reports/DeleteTemplate.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the move and `DeleteTemplate`. The words follow DESIGN.md "Danger zone" and never ask "Are you sure?".
- [ ] **Step 4: Run the tests again.** `npx vitest run src/features/reports src/features/tenants`, then `npx tsc -b --noEmit`, then `npm run lint`. Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/components/common/danger-zone.tsx frontend/src/features/tenants/DangerZone.tsx frontend/src/features/reports/DeleteTemplate.tsx frontend/src/features/reports/DeleteTemplate.test.tsx frontend/src/features/reports/TemplatePage.tsx frontend/src/features/reports/test-utils.ts
  git commit -m "feat(reports): delete a template from its Danger zone

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 11: Docs

**Files:**
- Modify: `README.md:3` (the feature list: "with a call log and ready-made reports you can save as templates and share").
- Modify: `README.md:415-416`. Add two rows to the role table:
  - "Build and save reports": ✓ ✓ ✓
  - "Share report templates": ✓ ✓
- Modify: `README.md:463-485`. Add a **Templates** bullet to the Reports section. It covers:
  - Save as template.
  - Private by default, or shared with roles and departments.
  - Everyone runs it in their own access, and others see a saved caller number masked.
  - Clone; delete from the Danger zone.
  - The limits: 100 per person, 500 per organisation, 20 shares.
  - What removes a template: removing its owner, an erased caller or a clear of history.
  Also extend the "Upgrading" bullet: existing Owners, Admins and Managers get the new permissions as listed; custom roles don't.
- Modify: `docs/admin-and-settings.md:57`. The Reports row gets templates and sharing.
- Modify: `docs/admin-and-settings.md:510-511`. Add rows for `reports.build` (✓ ✓ ✓) and `reports.share` (✓ ✓), each with a line on what it allows. Note that a department-limited sharer shares only to their own departments.
- Modify: `DESIGN.md:412-420` (Danger zone). Its first line says the pattern is only at the foot of an organisation's Data retention page. Add that it is also at the foot of a report template's page, for those who can change it, with one row, "Delete template". Its result is the one toast, "Deleted {name}", as a removal has.
- Modify: `CHANGELOG.md:7`. Under `## [Unreleased]`, add `### Added`: **Report templates**, one paragraph in the 1.17.0 entry's voice, naming both permissions.

- [ ] **Step 1: Write the docs** as listed, in plain words and sentence case. Copy names and limits from Global Constraints exactly.
- [ ] **Step 2: Check the full suites.**
  - Backend: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider"`.
  - Frontend: `cd frontend && npx vitest run && npx tsc -b --noEmit && npm run lint`.
  - Expected: all pass except the known unrelated failures (2 agent-office matrix cases; WaitingAudio "uploads only with the rights confirmation" on Node 24).
- [ ] **Step 3: Commit.**
  ```
  git add README.md docs/admin-and-settings.md DESIGN.md CHANGELOG.md
  git commit -m "docs(reports): templates and sharing, and the two new permissions

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
