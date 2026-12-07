from pathlib import Path
from runpy import run_path

import pytest


def test_runtime_selection_ignores_minor_version_directory(tmp_path: Path) -> None:
    build = run_path(str(Path(__file__).resolve().parents[2] / "scripts/build_desktop_python.py"))
    version = build["PYTHON_VERSION"]
    runtime = tmp_path / f"cpython-{version}-windows-x86_64-none"
    alias = tmp_path / f"cpython-{version.rsplit('.', 1)[0]}-windows-x86_64-none"
    for root in (alias, runtime):
        exe = build["interpreter"](root)
        exe.parent.mkdir(parents=True)
        exe.touch()
    assert build["installed_runtime"](tmp_path) == runtime.resolve()
    build["interpreter"](runtime).unlink()
    with pytest.raises(RuntimeError, match="Expected one CPython"):
        build["installed_runtime"](tmp_path)
