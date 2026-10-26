"""Outage alerts. One engine owns storm control for the whole process: the app creates it at start-up and installs
it here, and everything else (the monitors, the backup job) hands it results through `report`.

Before an engine is installed (tests, scripts, a worker that doesn't run the timed jobs) `report` does nothing.
`report` blocks on the database and SMTP: call it from a thread in async code.
"""
from backend.services.alerts.engine import AlertEngine, Observation

__all__ = ["AlertEngine", "Observation", "current", "install", "report"]

_engine: AlertEngine | None = None


def install(engine: AlertEngine | None) -> None:
    global _engine
    _engine = engine


def current() -> AlertEngine | None:
    return _engine


def report(observation: Observation) -> None:
    engine = _engine
    if engine is not None:
        engine.observe([observation])
