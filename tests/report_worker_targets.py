"""Targets the render pool's child imports; kept light so the child starts fast."""
import multiprocessing
import os
import time

from backend.services.reports.render import RenderOutcome


def dispatch(spec, out_path):
    if spec.report_key == "pid":
        out_path.write_text(f"{os.getpid()} {multiprocessing.get_start_method()}")
        return RenderOutcome(1, False)
    if spec.report_key.startswith("sleep:"):  # sleep:<seconds>, then a file
        time.sleep(float(spec.report_key.split(":", 1)[1]))
        out_path.write_text("slept")
        return RenderOutcome(1, False)
    if spec.report_key == "slow":
        out_path.write_text("started")
        time.sleep(60)
    if spec.report_key == "timeout":
        raise TimeoutError("the database timed out")
    if spec.report_key == "crash":
        os._exit(1)
    raise ValueError(spec.report_key)
