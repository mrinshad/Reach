import ast
from pathlib import Path
import pytest

REACH_DIR = Path(__file__).resolve().parent.parent.parent / "reach"
STAGE_NAMES = {"screening", "sources", "outreach", "apply", "track"}

def get_imported_modules(py_file: Path):
    """Parse a python file using AST and extract all top-level imported module names."""
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    except Exception as e:
        pytest.fail(f"Could not parse {py_file}: {e}")
        
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.append(node.module)
    return modules

def test_core_does_not_import_stages_or_api():
    """core/ must never import from stage folders, api, or cli."""
    core_dir = REACH_DIR / "core"
    if not core_dir.exists():
        return
        
    for py_file in core_dir.rglob("*.py"):
        imported = get_imported_modules(py_file)
        for mod in imported:
            # Check for reach.screening, reach.api, reach.cli, etc.
            parts = mod.split(".")
            if len(parts) >= 2 and parts[0] == "reach":
                target = parts[1]
                assert target not in STAGE_NAMES, (
                    f"Architecture violation in {py_file}: core/ must not import from stage '{target}' ({mod})"
                )
                assert target not in {"api", "cli"}, (
                    f"Architecture violation in {py_file}: core/ must not import from '{target}' ({mod})"
                )

def test_stages_do_not_import_api_or_cli():
    """Stage folders must never import from api or cli."""
    for stage in STAGE_NAMES:
        stage_dir = REACH_DIR / stage
        if not stage_dir.exists():
            continue
        for py_file in stage_dir.rglob("*.py"):
            imported = get_imported_modules(py_file)
            for mod in imported:
                parts = mod.split(".")
                if len(parts) >= 2 and parts[0] == "reach":
                    target = parts[1]
                    assert target not in {"api", "cli"}, (
                        f"Architecture violation in {py_file}: stage '{stage}' must not import from '{target}' ({mod})"
                    )


def test_stage_init_no_reexports():
    """Stage __init__.py files must not import or re-export symbols (REDESIGN_PLAN Rule 1)."""
    for stage in STAGE_NAMES:
        init_file = REACH_DIR / stage / "__init__.py"
        if not init_file.exists():
            continue
        tree = ast.parse(init_file.read_text(encoding="utf-8"), filename=str(init_file))
        for node in ast.walk(tree):
            assert not isinstance(node, (ast.Import, ast.ImportFrom)), (
                f"Architecture violation in {init_file}: __init__.py must not re-export symbols"
            )
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        pytest.fail(f"Architecture violation in {init_file}: __all__ re-export is forbidden")
