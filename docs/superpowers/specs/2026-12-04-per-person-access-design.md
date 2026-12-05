# Per-person access: Contacts (#61) and Appointments (#60)

The user approved building both issues together on 2026-12-04 ("proceed"). This design covers both of them. Choices marked **(ruling)** are mine. Each says what it would cost if it turns out wrong.

## Intent
Admins want to decide feature by feature who can use Contacts and Appointments, without making anyone an admin.

- **#61 (Contacts):** a receptionist should be able to keep contacts up to date without getting staff PINs or the dial-out switch.
- **#60 (Appointments):** a super admin decides which organisations have Appointments at all. Inside an organisation, only people who have been given it can see the bookings list.

## Goals
1. **Per-person extra permissions.** An organisation admin, or a super admin, can give one member a permission their role doesn't include, without changing their role. Changes take effect on that member's next request. Each change is audited, and the member list shows it.
2. **Contacts gets its own permissions:**
   - `contacts.view`
   - `contacts.edit`: add, edit, and accept or dismiss name suggestions.
   - `contacts.delete`: delete, and merge, because a merge deletes one contact.
   `dial_out.manage` keeps only the dial-out switch, the outside-line prefix, staff PINs and caller settings.
3. **Appointments gets a view permission,** `appointments.view`. It guards the bookings list and the appointments shown on a call. Until now that list needed `calls.view`.
4. **Appointments can be switched on or off per organisation** (`Tenant.appointments_enabled`). Only operators can change it. A platform default decides the setting for new organisations.

## Non-goals
- Taking a permission away from one person, apart from the transcript and export switches that already exist.
- Per-person extras for any permission other than the four below.
- Licence or plan-driven switching (#5).

## Anti-goals
- **A person who can grant access can never give someone more than they hold themselves.** This reuses the existing subset rule in `can_grant`.
- **Nobody loses contacts access on upgrade.**
- **Switching Appointments off never deletes bookings, calendar connections or booking settings.**

## Approaches considered
1. **Chosen: a per-member list of extra permissions** (`Membership.extra_caps`). It is joined with the role's permissions in `effective_caps`, so it uses the same checks, the same `/auth/me` capabilities and the same audit.
2. **Rejected: one custom role per person.** Roles multiply and the Roles page fills with clutter. The issues also say the switch must work "without changing the person's role".
3. **Rejected: one boolean per feature on Membership,** in the style of `can_export`. It doesn't scale, and every new feature would need new columns.

## Design

### Permissions (`backend/permissions.py`)
- **New capabilities.**
  - `CONTACTS_VIEW = "contacts.view"`, `CONTACTS_EDIT = "contacts.edit"`, `CONTACTS_DELETE = "contacts.delete"`, in a new `CAP_GROUPS` group named "Contacts". Labels: "View contacts", "Add and edit contacts", "Merge and delete contacts".
  - `APPOINTMENTS_VIEW = "appointments.view"` in the existing appointments group, labelled "View appointments".
- **Built-in roles.**
  - Owner and Admin hold everything, as they do today.
  - Manager, Receptionist and Staff get none of the four new permissions **(ruling)**. The issues say they are off for everyone except organisation admins.
  - Cost if wrong: Managers lose the Appointments page they see today until someone gives it back to them.
- **Grantable per person.** `PERSON_GRANTABLE = (CONTACTS_VIEW, CONTACTS_EDIT, CONTACTS_DELETE, APPOINTMENTS_VIEW)`. Nothing else can be given to one person.
- **Contact permissions include viewing.** `contacts.edit` or `contacts.delete` without `contacts.view` is stored with `contacts.view` added. This applies to roles and extras alike **(ruling)**.
- **Joining extras to the role.**
  - `Access` gains `extra_caps: frozenset[Cap] = frozenset()`.
  - `effective_caps` returns `(role.caps | access.extra_caps)` before narrowing. The narrowing switches never touch these four permissions.

### Membership
- Add the column `memberships.extra_caps`: `JSON NOT NULL DEFAULT '[]'`, holding sorted permission names.
- `MemberInvite` and `MemberUpdate` gain `extra_caps: list[str] | None`, and `MemberOut` gains `extra_caps: list[str]`.
- **What the server checks when saving extras:**
  - Each name must be in `PERSON_GRANTABLE`. Anything else gets a 422.
  - The actor must hold every permission they add or remove. Otherwise they get the existing 403, the same as `can_grant`.
  - Extras are ignored and stored empty for full-access roles.
- **Audit.** A change is recorded on the existing `user.access_changed` line as `changes.extra_caps: [old, new]`.
- **Who can edit extras:** the same people who can change a member's access today (`members.change_role`), and operators.

### Contacts (`backend/routers/contacts.py`)
| Route | Permission needed |
|---|---|
| GET contacts | `contacts.view` |
| POST, PUT, suggestion | `contacts.edit` |
| merge, DELETE | `contacts.delete` |
| caller-settings and staff-pins | `dial_out.manage` (unchanged) |

- **Upgrade.** A once-only, flagged backfill gives `contacts.view`, `contacts.edit` and `contacts.delete` to every custom role whose permissions include `dial_out.manage`.
  - It writes a `role.updated` audit line with no actor and the note "upgrade".
  - Built-in Owner and Admin already have everything.
  - No membership holds `dial_out.manage` as an extra, because it isn't grantable.

### Appointments
- **The bookings list** (`GET /api/appointments`, which also serves the call page) needs `appointments.view` instead of `calls.view`. Department narrowing stays as it is.
- **Custom roles get nothing on upgrade** **(ruling)**. A custom role holding `calls.view` does not receive `appointments.view`. This follows the issue's "off by default".
  - Cost if wrong: people on custom roles lose the list until an admin ticks the permission on their role.
- **The organisation switch.**
  - Add the column `tenants.appointments_enabled`: `BOOLEAN NOT NULL DEFAULT 1`. Existing organisations keep Appointments.
  - Only operators can change it: add it to `SUPER_ADMIN_TENANT_FIELDS`, with `TENANT_FIELD_CAPS = None`.
  - Changes are audited through the existing `tenant.updated` line.
- **The platform default.**
  - Stored in `SystemSetting` under the key `"platform_defaults"` as `{"appointments_enabled": bool}`, default `true` **(ruling)**. This keeps today's behaviour.
  - Read and written with `GET` and `PUT /api/system/platform-defaults`, for operators only, audited as `platform.defaults_updated`.
  - `POST /api/tenants` sets `appointments_enabled` from the default unless the request sends a value.
- **When the switch is off:**
  - **The server refuses.** Any route guarded by `appointments.view` or `appointments.manage`, including the OAuth finish re-check, answers 403 with exactly "Appointments isn't turned on for this organisation." This applies to operators too.
  - **Where to enforce it:** in `OrgScope.require` for those two permissions, using the scope's tenant. Members' `/auth/me` capabilities also drop both permissions.
  - **Calls offer no booking.** `calendar_booking.telephony_config` returns `None`, so Keeva gets no booking instructions or tools. `booking._setup` raises `BookingProblem("off", ...)`, so a booking already under way when the switch flips is refused.
  - **Nothing is deleted.** There are no calendar sync jobs, so there is nothing to pause.
- **`/auth/me`** returns `active.appointments_enabled`, so the dashboard can also hide Appointments from operators.

### Dashboard
- **Capabilities.** `lib/capabilities.ts` gets the four new permissions, and `role-caps.json` is updated.
- **Member dialog.** A new "Extra access" fieldset sits under the existing switches. It is shown only for roles without full access, and only lists permissions the viewer holds. It has four checkboxes:
  - Contacts: View, Add and edit, Merge and delete. Ticking Add and edit, or Merge and delete, also ticks View.
  - Appointments: View.
- **Member list.** The access summary adds "Contacts: view / edit / delete" and "Appointments" when a member has those extras.
- **The client copy of the permission rules.** `effectiveCaps()` in `members/api.ts` joins the extras in, so "What they can do" stays correct.
- **Contacts page.**
  - The route, the Settings sidebar, settings search and `SETTINGS_CAPS` use `contacts.view`.
  - Add and edit buttons and suggestions need `contacts.edit`. Merge and Delete need `contacts.delete`.
  - `CallerSettingsCard` and the "Dialling out" links need `dial_out.manage`.
- **Appointments.**
  - The nav item and the call page's appointments need `appointments.view` and `active.appointments_enabled`.
  - The Settings → Appointments entry needs `appointments.manage` and `appointments_enabled`.
- **Operator controls.**
  - Settings → Organisation gets the checkbox "Appointments for this organisation". It is visible only to operators, following `show_server_status`.
  - The Platform → Calendar apps page gets the checkbox "New organisations get Appointments", saved to platform defaults.
- **Audit labels.** Add labels in `describe.ts` for `user.access_changed`, the `extra_caps` field, `appointments_enabled`, and `platform.defaults_updated`.

## Left to the builder
- Exact copy for the hints. Use plain English, following DESIGN.md.
- The order of checkboxes in the fieldset.
- Test names.

## Verification
- **Backend tests:**
  - extras are joined into the member's permissions;
  - the subset rule refuses extras the actor doesn't hold;
  - names outside the grantable list get 422;
  - edit or delete adds view;
  - the audit line records the change;
  - a contacts-only member can use contacts but not PINs or caller settings;
  - the upgrade backfill on custom roles, running once only;
  - the appointments list needs `appointments.view`;
  - with the organisation switch off: 403 with the exact message, including for operators, no booking config, and `_setup` refuses;
  - the platform default applies to new organisations;
  - permission matrix rows for every route touched.
- **Dashboard tests:** the extras fieldset, contacts buttons following permissions, Appointments hidden when the switch is off, and the operator checkboxes.
- **The full test suites.**
