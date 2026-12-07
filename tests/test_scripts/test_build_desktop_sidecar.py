from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from oceanx.scientific_runtime import (
    FROZEN_SCIENTIFIC_RUNTIME_MODULES,
    capture_frozen_scientific_runtime_manifest,
)


def _module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "build_desktop_sidecar.py"
    specification = importlib.util.spec_from_file_location("build_desktop_sidecar", path)
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


def test_sandbox_can_copy_figure_sources_from_the_frozen_bundle(tmp_path: Path) -> None:
    from oceanx import expert_execution

    source = Path(__file__).resolve().parents[2] / "src"
    _module()._install_execution_sources(source, tmp_path)
    package = tmp_path / "_internal" / "oceanx"
    # scientific_view.py is included separately by PyInstaller --add-data.
    (package / "scientific_view.py").write_bytes((source / "oceanx/scientific_view.py").read_bytes())
    from unittest.mock import patch

    with patch.object(expert_execution, "__file__", str(package / "expert_execution.py")):
        expert_execution._install_result_runtime(tmp_path / "isolated")
        assert expert_execution._analysis_probe_source().is_file()
    for name in ("figure_check.py", "ocean_layers.py"):
        assert (package / name).read_bytes() == (source / "oceanx" / name).read_bytes()
    assert (tmp_path / "isolated/oceanx/figure_style.py").is_file()
    assert (tmp_path / "isolated/oceanx_array_ops.py").is_file()


def test_frozen_sidecar_baseline_is_generated_by_the_final_executable(monkeypatch, tmp_path: Path) -> None:
    module = _module()
    manifest = capture_frozen_scientific_runtime_manifest(
        required_modules=FROZEN_SCIENTIFIC_RUNTIME_MODULES
    )
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout=json.dumps(manifest.payload), stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    executable = tmp_path / "ocean-backend"
    executable.write_text("binary", encoding="utf-8")
    output = tmp_path / "ocean-scientific-runtime.json"

    module._write_frozen_runtime_baseline(executable, output)

    assert captured["command"] == [str(executable), "scientific-runtime"]
    assert captured["kwargs"]["timeout"] == module.FROZEN_RUNTIME_PROBE_TIMEOUT_SECONDS
    assert json.loads(output.read_text(encoding="utf-8")) == manifest.payload


def test_invalid_frozen_sidecar_baseline_does_not_replace_existing_file(monkeypatch, tmp_path: Path) -> None:
    module = _module()
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="{}", stderr=""),
    )
    executable = tmp_path / "ocean-backend"
    executable.write_text("binary", encoding="utf-8")
    output = tmp_path / "ocean-scientific-runtime.json"
    output.write_text("existing", encoding="utf-8")

    with pytest.raises(RuntimeError, match="incompatible"):
        module._write_frozen_runtime_baseline(executable, output)

    assert output.read_text(encoding="utf-8") == "existing"
