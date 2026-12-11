# Keevah webhooks and API

Other systems (a CRM, a helpdesk, Zapier or Make) can hear about calls as they happen (**webhooks**) and read
calls and messages when they want (**the API**). Both belong to one organisation and only ever see that
organisation's calls.

Owners and Admins set them up in **Settings → Integrations** (anyone whose role has *Manage webhooks and API
tokens*). Adding, changing, switching off and deleting webhooks, new signing secrets, and making and revoking tokens
are all in the audit log. Secrets and tokens never are.

The interactive API page (`/docs`) is switched off in production, so this page is the reference.

## Webhooks

A webhook is an address Keevah sends a `POST` request to each time one of the events you chose happens.

### Events

| Event | When |
| --- | --- |
| `call.started` | The receptionist answered a call. Sent once per call, while it's going on. |
| `call.ended` | A call finished and was saved. |
| `message.taken` | A call ended with a message for someone (a voicemail to ring back). |
| `call.transferred` | A call ended after being put through to staff. Its data has `transfers`, each department or person it was offered to and what happened. |
| `appointment.booked` | The receptionist booked an appointment on a call. |
| `appointment.rescheduled` | A caller moved an appointment the receptionist booked. |
| `appointment.cancelled` | A caller cancelled an appointment the receptionist booked. |

Test calls made from Settings → Setup send nothing. **Send test** sends a `webhook.test` event to that one webhook.

A call that ends with a message sends both `call.ended` and `message.taken`; one put through sends `call.ended` and
`call.transferred`. They share the call's `call_id`, so a receiver can handle the one it cares about.

### What's sent

The body is JSON:

```json
{
  "id": "evt_6f1c2b9a0e5d4c7b8a9f0e1d2c3b4a59",
  "event": "call.ended",
  "timestamp": "2026-11-12T09:31:05Z",
  "organisation_id": 3,
  "data": {
    "call_id": 1482,
    "call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
    "started_at": "2026-11-12T09:28:40Z",
    "ended_at": "2026-11-12T09:31:02Z",
    "duration_seconds": 142,
    "caller_number": "+971501234567",
    "caller_name": "Sara Ahmed",
    "caller_company": "Emaar",
    "reference": "INV-1001",
    "reason": "billing_inquiry",
    "outcome": "voicemail",
    "transferred_to": null,
    "summary": "Asked why invoice INV-1001 was charged twice.",
    "action_items": ["Check the double charge on INV-1001", "Ring Sara back today"],
    "message": "Please ring me back about the invoice.",
    "callback_number": "+971501234567"
  }
}
```

- `id` is the event's id. A resend carries the same `id`, so a receiver can skip one it has already handled.
- Times are UTC, in ISO 8601.
- `outcome` is `completed`, `transferred`, `voicemail` (a message was left) or `abandoned`.
- `call.started` carries only `call_uuid`, `started_at`, `caller_number` and `caller_name` (often still empty): the
  call has no `call_id` until it ends. Match it to the later events by `call_uuid`.
- **The transcript** is added as `"transcript": [{"speaker": "caller", "text": "…", "at_ms": 1500}, …]` only when the
  webhook's **Include transcript** is on. Only someone who can read transcripts can switch it on.
- The appointment events carry the appointment as it is after the change, the same fields for all three:
  `id` (the same for an appointment's booked, rescheduled and cancelled events), `status` (`booked` or `cancelled`),
  `type` (the appointment type's name), `start` and `end` (UTC), `time_zone` (the organisation's, for showing the
  time), `caller_name`, `caller_number`, `caller_email` (or null), `call_uuid` (the call it was booked on),
  `call_id` (usually null: a call is only saved when it ends; match it to `call.ended` by `call_uuid`),
  `calendar_provider` (`google` or `microsoft`) and `calendar` (whose calendar it is in). For example:

  ```json
  {"id": 12, "status": "booked", "type": "Consultation", "start": "2026-11-17T06:00:00Z",
   "end": "2026-11-17T06:30:00Z", "time_zone": "Asia/Dubai", "caller_name": "Alice Wong",
   "caller_number": "+971501234567", "caller_email": null, "call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
   "call_id": null, "calendar_provider": "google", "calendar": "Front desk"}
  ```

Each request also has these headers:

| Header | Value |
| --- | --- |
| `Content-Type` | `application/json` |
| `User-Agent` | `Keevah-Webhooks/1` |
| `Keevah-Event` | The event, e.g. `call.ended` |
| `Keevah-Event-Id` | The event's `id` |
| `Keevah-Delivery` | This delivery's number (a resend has a new one) |
| `Keevah-Signature` | `t=<unix time>,v1=<signature>` |

### Checking the signature

Each webhook has its own **signing secret** (`whsec_…`), shown once when the webhook is added. Keep it on the
receiving system. If it's lost, choose **New signing secret**: the old one stops working at once.

`v1` is the hex HMAC-SHA256, keyed with the whole secret (including `whsec_`), of the timestamp `t`, a full stop and
the raw request body, exactly as received. Check it before trusting the request, and refuse requests whose `t` is more
than 5 minutes old, so an old request can't be replayed.

Python:

```python
import hashlib
import hmac
import time

def verify(secret: str, signature_header: str, body: bytes, tolerance: int = 300) -> bool:
    parts = dict(item.split("=", 1) for item in signature_header.split(","))
    timestamp, received = parts.get("t", ""), parts.get("v1", "")
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received)

# Flask, for example:
# ok = verify(SECRET, request.headers["Keevah-Signature"], request.get_data())
```

Node.js:

```js
const crypto = require("node:crypto");

function verify(secret, signatureHeader, rawBody, tolerance = 300) {
  const parts = Object.fromEntries(signatureHeader.split(",").map((p) => p.split("=", 2)));
  const timestamp = Number(parts.t);
  if (!Number.isInteger(timestamp) || Math.abs(Date.now() / 1000 - timestamp) > tolerance) return false;
  const expected = crypto.createHmac("sha256", secret).update(`${parts.t}.`).update(rawBody).digest("hex");
  const received = Buffer.from(parts.v1 || "", "utf8");
  return received.length === expected.length && crypto.timingSafeEqual(Buffer.from(expected, "utf8"), received);
}

// Express: use the raw body, not parsed JSON.
// app.post("/hooks/keevah", express.raw({ type: "application/json" }), (req, res) => {
//   if (!verify(process.env.KEEVAH_SECRET, req.get("Keevah-Signature"), req.body)) return res.sendStatus(401);
//   const event = JSON.parse(req.body);
//   res.sendStatus(204);
// });
```

### Answering, retries and the delivery log

- Answer with any `2xx` status within 10 seconds. Do the work afterwards if it takes longer.
- Anything else counts as a failure: another status, no answer in 10 seconds, a connection that fails, or a redirect
  (redirects aren't followed). Keevah tries again after 30 seconds, 2 and 10 minutes, half an hour, 1, 2, 4, 8 and 8
  hours: ten tries over about a day. Then the delivery is marked **Failed**.
- The delivery log (Settings → Webhooks → **Show delivery log**) lists the last deliveries: the event, the result,
  how many tries, and the last answer (status code or a short reason) and how long it took. It never shows the
  secret. **Resend** sends a delivered or failed event again. The log keeps 30 days.
- A webhook whose requests have all failed for more than a day (and at least 50 tries in a row) is **switched off**.
  Its owners are emailed, and what it still had to send is dropped. Fix the receiver, switch it back on, and resend
  what you need from the log.
- Requests go out one at a time from the server, so they can arrive in a different order from the events. Use
  `timestamp` and `call_id` rather than the order of arrival.

### Addresses

- Use an `https://` address (plain `http://` is refused in production).
- Webhooks never go to this server, a private network or link-local addresses (such as cloud metadata at
  169.254.169.254). The address is looked up again each time Keevah sends, and the request goes to the address
  that was checked. To try a receiver on your own computer in development, set `WEBHOOKS_ALLOW_PRIVATE_TARGETS=true`
  in `.env`; never in production.

## The API

The API is at `https://<your Keevah address>/api/v1`. Every request needs an API token:

```
Authorization: Bearer kv_0123456789ab_…
```

### Tokens

Make one in **Settings → Integrations → API tokens** for each system that reads from Keevah, so each can be revoked
on its own. A token is shown once, when it's made: Keevah keeps only a hash of it. Choose what it can do:

| Scope | Allows |
| --- | --- |
| `calls:read` | `GET /api/v1/calls`, `GET /api/v1/calls/{id}` |
| `messages:read` | `GET /api/v1/messages` |
| `messages:write` | `POST /api/v1/messages/{id}/returned` |

A token expires after 30, 90 or 365 days, or never. **Revoke** stops it at once. The list shows when each was last
used. Nobody can give a token more than they can do themselves.

The API reads no cookies: being signed in to the dashboard doesn't let a browser use it.

### Answers and errors

| Status | Means |
| --- | --- |
| `200`, `204` | Done. |
| `401` | No token, or it isn't valid, has expired or was revoked (also when the organisation is switched off). |
| `403` | The token doesn't have the scope this needs. |
| `404` | No such call or message in this organisation. Another organisation's look exactly the same. |
| `422` | A parameter is wrong; `detail` says which. |
| `429` | More than 120 requests a minute with this token. Wait for `Retry-After` seconds. |

Errors are JSON: `{"detail": "…"}`.

### List calls

`GET /api/v1/calls`, scope `calls:read`. Newest first.

| Parameter | |
| --- | --- |
| `date_from`, `date_to` | `YYYY-MM-DD`, both included, in the organisation's own time zone |
| `outcome` | `completed`, `transferred`, `voicemail` or `abandoned` |
| `caller_number` | Part of the caller's number; spaces and hyphens are ignored |
| `include_tests` | `true` to include test calls from Setup (left out by default) |
| `page`, `page_size` | From 1; `page_size` 1 to 100, 25 by default |

```bash
curl -s "https://keevah.example.com/api/v1/calls?date_from=2026-11-01&outcome=voicemail&page_size=50" \
  -H "Authorization: Bearer $KEEVAH_TOKEN"
```

```json
{
  "items": [
    {
      "id": 1482, "call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
      "started_at": "2026-11-12T09:28:40Z", "ended_at": "2026-11-12T09:31:02Z", "duration_seconds": 142,
      "caller_number": "+971501234567", "caller_name": "Sara Ahmed", "caller_company": "Emaar",
      "reference": "INV-1001", "reason": "billing_inquiry", "outcome": "voicemail", "transferred_to": null,
      "is_test": false
    }
  ],
  "total": 1, "page": 1, "page_size": 50
}
```

### Get one call

`GET /api/v1/calls/{id}`, scope `calls:read`. The list's fields, plus `summary`, `action_items`, `message`,
`callback_number` and `returned_at`. Transcripts aren't available through the API.

```bash
curl -s https://keevah.example.com/api/v1/calls/1482 -H "Authorization: Bearer $KEEVAH_TOKEN"
```

### List messages

`GET /api/v1/messages`, scope `messages:read`. Messages callers left, newest first.

| Parameter | |
| --- | --- |
| `state` | `waiting` (nobody has rung back yet; the default), `returned` or `all` |
| `page`, `page_size` | As for calls |

```bash
curl -s "https://keevah.example.com/api/v1/messages?state=waiting" -H "Authorization: Bearer $KEEVAH_TOKEN"
```

Each item has `id` (the call's id), `call_uuid`, `started_at`, `caller_number`, `caller_name`, `caller_company`,
`callback_number`, `message` and `returned_at`.

### Mark a message returned

`POST /api/v1/messages/{id}/returned`, scope `messages:write`. Answers `204`. Marking one that's already returned
changes nothing. It's in the organisation's audit log, naming the token.

```bash
curl -s -X POST https://keevah.example.com/api/v1/messages/1482/returned -H "Authorization: Bearer $KEEVAH_TOKEN"
```

## Return calls (dashboard routes)

These belong to the dashboard, not the token API: they use a signed-in session, and need `settings.reception` for the first two.

| Route | |
| --- | --- |
| `GET /api/tenants/{id}/return-calls` | The connection's state: `enabled`, `state` (`off`, `connecting`, `connected`, `reconnecting` or `stopped`), `detail`, `last_event_at`, `events_24h` and `no_records_warning` |
| `POST /api/tenants/{id}/return-calls/reconnect` | Asks the telephony service to connect again; answers with the same fields. Audited as `return_calls.reconnected` |
| `GET /api/call-logs?return_calls=true` | Only calls where the caller was returning a colleague's missed call; each call carries `return_call` (`extension`, `confirmed`, `outcome`) |

## Uploading lists (dashboard routes)

These belong to the dashboard, not the token API: they use a signed-in session. `{list}` is `departments`, `staff` or `members`, so there are twelve routes. Departments and staff need `settings.departments`; members need `members.invite` and `members.view` (and `members.change_role` for each row that changes an existing member). Each route has its own count, so each person gets 20 previews and 20 applies an hour for each list. A file is at most 1,048,576 bytes (413 above that; a request body over 1,114,112 bytes is refused with 413 before it is read, and a chunked one with 411) and 1,000 data rows; a file that can't be read, or lacks a required column, answers 422 with the reason.

| Route | |
| --- | --- |
| `POST /api/tenants/{id}/imports/{list}/preview` | Multipart `file` (CSV or xlsx). Reads it and saves nothing: `rows` (`line`, `status` of `new`, `update`, `same` or `error`, `reason`, `values`), `counts` and `over_limit`. `line` is the spreadsheet row, the headings being row 1 |
| `POST /api/tenants/{id}/imports/{list}/apply` | Multipart `file` and `mode` (`add` or `add_update`). Reads the file again and saves the valid rows: `added`, `updated`, `skipped` and `errors` (`line`, `reason`). Audited as `import.departments`, `import.staff` or `import.members` |
| `GET /api/tenants/{id}/imports/{list}/template?format=csv` or `?format=xlsx` | An empty file with the columns for that list |
| `GET /api/tenants/{id}/imports/{list}/current?format=csv` or `?format=xlsx` | The list as it is now, in the same columns. Cells that start like a formula get a `'` in front, and an upload takes one leading `'` off only when `=`, `+`, `-` or `@` follows it. PINs are never included |

## For Keevah developers: sending an event

Code that records something calls `backend.services.webhooks.emit(db, tenant_id, event, payload)`. It queues one
delivery per switched-on webhook of the organisation that asked for `event`, in the caller's transaction (the caller
commits), and returns how many. `payload` becomes `data`: plain JSON values, datetimes become ISO 8601 UTC, and a
`transcript` key goes only to webhooks with Include transcript on. A new event must be added to `EVENTS` in
`backend/services/webhooks.py`, to the dashboard's list (`frontend/src/features/integrations/api.ts`) and here.
Sending happens in the scheduler's `webhooks` job, so only in the process that runs the timed jobs.
