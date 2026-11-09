"""The old role guard, require_role, is a compatibility shim until every route moves onto org_scope or
platform_operator. Its call sites may only go down: lower BASELINE as routes move, and it reaches 0 when the shim goes.
"""
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
BASELINE = 53


def _count(root: Path = BACKEND) -> int:
    """`require_role(` in every backend module except dependencies.py, where the shim itself lives."""
    return sum(path.read_text().count("require_role(") for path in root.rglob("*.py")
               if path != root / "dependencies.py")


def test_require_role_count_never_goes_up():
    assert _count() <= BASELINE, "Move routes onto org_scope or platform_operator; don't add require_role"


def test_the_count_looks_in_every_module_but_the_shims_own(tmp_path):
    (tmp_path / "routers").mkdir()
    (tmp_path / "routers" / "calls.py").write_text("a = Depends(require_role(ALL_ROLES))\nb = require_role(X)\n")
    (tmp_path / "dependencies.py").write_text("def require_role(roles):\n    return require_role(roles)\n")
    assert _count(tmp_path) == 2
