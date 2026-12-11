# A separate Gemini key for Ask for help

## Why
Ask for help and live calls share one Gemini key, so questions to the help chat use up the quota calls depend on.

## Goals
- A super admin can give Ask for help its own Gemini key in Settings → AI models, and remove it again.
- With no separate key, behaviour is unchanged.

## Not wanted
- Falling back to the main key when the separate key fails or hits its limit. That would spend the calls' quota,
  which is what this prevents.
- A separate model setting, or per-organisation keys.

## Approaches
1. **A second key in the dashboard (picked).** Changeable without touching the server.
2. A variable in the server's settings file. Less code, but needs server access and a restart.

## Design
- Stored encrypted as a SystemSetting of its own, next to `gemini_api_key`, with the same validation, check against
  Google, permissions (super admin) and auditing as the main key. The key is never returned, only its last four
  characters.
- Ask for help uses the separate key when one is stored, else the main key (dashboard, then `.env`).
- It is used by Ask for help only. It is never sent to the telephony service.
- The page shows it under the main key as "Ask for help key (optional)", with "Leave empty to use the main key."
  and a way to remove it.
- Tests for the backend and the page; the administration manual, README and CHANGELOG say how to set it.

## Left to the builder
Endpoint and component names. How backup and restore treat it: the same as the main key.
