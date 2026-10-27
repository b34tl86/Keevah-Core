## What changes

<!-- In plain words: what someone using Keevah will notice, and why. -->

## How it was checked

- [ ] `python -m pytest -q` passes (backend and telephony)
- [ ] In `frontend/`: `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` and `npm run build` pass
- [ ] New behaviour has a test that failed before the change
- [ ] Tried in the running app, where it shows there (say how)

## Also updated

- [ ] `CHANGELOG.md`, under `## [Unreleased]`
- [ ] `README.md`, `.env.example` or `docs/` where settings or behaviour changed
- [ ] Nothing here is a secret, a real `.env` value, or a real organisation's data
