"""Frozen entry point for the OceanX Desktop sidecar."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def configure_packaged_python() -> None:
    """Use the application's private interpreter for Agent Server and analysis."""
    if not getattr(sys, "frozen", False):
        return
    runtime = Path(sys.executable).resolve().parent.parent / "python"
    python = runtime / ("python.exe" if sys.platform == "win32" else "bin/python3.11")
    if not python.is_file():
        # A standalone build probe runs before the runtime is staged.
        if len(sys.argv) > 1 and sys.argv[1] in {"backend", "sandbox-self-check"}:
            raise RuntimeError("OceanX bundled Python is missing. Reinstall the complete app.")
        return
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "CONDA_PREFIX", "OCEAN_CONDA_ENV"):
        os.environ.pop(name, None)
    os.environ.update(OCEAN_SANDBOX_PYTHON=str(python), PYTHONNOUSERSITE="1",
                      PYTHONSAFEPATH="1", PYTHONDONTWRITEBYTECODE="1")


configure_packaged_python()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "sandbox-probe":
    from oceanx.sandbox_probe_entry import main

    raise SystemExit(main(sys.argv[2:]))

from oceanx.cli import app


if __name__ == "__main__":
    app()
