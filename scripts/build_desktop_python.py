"""Build a relocatable, private Python for OceanX Agent Server and scientific code."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "frontend" / "ocean-desktop" / "sidecar"
PYTHON_VERSION = "3.11.18"


def interpreter(prefix: Path) -> Path:
    return prefix / ("python.exe" if os.name == "nt" else "bin/python3.11")


def installed_runtime(dest: Path) -> Path:
    # uv also creates a minor-version alias. On Windows a directory junction
    # looks like a normal directory to Python 3.11, so match the full version.
    roots = [p for p in dest.glob(f"cpython-{PYTHON_VERSION}-*")
             if p.resolve().parent == dest.resolve() and interpreter(p).is_file()]
    if len(roots) != 1:
        raise RuntimeError(f"Expected one CPython {PYTHON_VERSION} installation, found {list(dest.iterdir())}")
    return roots[0].resolve()


def run(*cmd: object, cwd: Path = ROOT) -> None:
    subprocess.run([str(s) for s in cmd], check=True, cwd=cwd)


def prepare(prefix: Path) -> None:
    exe = interpreter(prefix)
    if not exe.is_file() or not exe.resolve().is_relative_to(prefix.resolve()):
        raise RuntimeError("Expected an independent Python installation inside the bundle")
    # Preserve the project's public licences, but omit local build paths and
    # console wrappers that point back to the build machine's interpreter.
    packages = prefix / ("Lib" if os.name == "nt" else "lib/python3.11") / "site-packages"
    for dist in packages.glob("oceanmind-*.dist-info"):
        for name in ("direct_url.json", "uv_build.json", "uv_cache.json"):
            (dist / name).unlink(missing_ok=True)
    scripts = prefix / ("Scripts" if os.name == "nt" else "bin")
    for script in scripts.glob("*"):
        if script.is_symlink() or not script.is_file():
            continue
        with script.open("rb") as stream:
            header = stream.read(512)
        if os.name == "nt" and script.suffix == ".exe":
            # pip console entry points embed the build prefix. Python modules
            # themselves are retained and run via the bundled interpreter.
            if b"#!"+str(prefix).encode() in script.read_bytes():
                script.unlink()
        elif header.startswith(b"#!") and b"python" in header.splitlines()[0]:
            script.unlink()
    for link in prefix.rglob("*"):
        if link.is_symlink() and (link.readlink().is_absolute() or
                                  not link.resolve().is_relative_to(prefix.resolve())):
            raise RuntimeError(f"Non-relocatable runtime link: {link}")
    for module in ("natural_earth", "plot_fonts"):
        run(exe, "-I", "-B", "-m", "oceanx." + module, "--prefix", prefix)
    verify(prefix)


def verify(prefix: Path) -> None:
    run(interpreter(prefix), "-I", "-B", "-c", """
import sys, pathlib, platform
import oceanx, oceanx.research.server, langgraph_api, ipykernel
import xarray, netCDF4, h5netcdf, numpy, scipy, gsw, cartopy, matplotlib, pypdfium2
from oceanx import natural_earth, plot_fonts
base = pathlib.Path(sys.argv[1]).resolve()
assert pathlib.Path(sys.prefix).resolve() == base and sys.version_info[:2] == (3,11)
assert pathlib.Path(oceanx.__file__).resolve().is_relative_to(base)
assert (pathlib.Path(oceanx.__file__).parent / 'backend/schema.sql').is_file()
assert not natural_earth.missing(base / 'share/cartopy')
assert all((base / 'share/oceanx/fonts' / name).is_file() for name in (*plot_fonts.WEIGHTS, 'OFL.txt'))
print('Bundled Python', platform.python_version(), platform.machine(), 'verified')
""", prefix.resolve(), cwd=prefix)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, help="Test an already staged or installed runtime")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify.resolve())
        return
    SIDECAR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SIDECAR.parent, prefix=".runtime-build-") as tmp:
        work = Path(tmp)
        dest = work / "install"
        run("uv", "python", "install", PYTHON_VERSION, "--install-dir", dest, "--no-bin")
        stage = work / "python"
        installed_runtime(dest).rename(stage)
        run("uv", "pip", "install", "--python", interpreter(stage), "--break-system-packages",
            "--link-mode", "copy", ".[ocean-runtime]")
        prepare(stage)
        output = SIDECAR / "python"
        if output.exists():
            output.rename(work / "previous")
        try:
            stage.rename(output)
        except OSError:
            if (work / "previous").exists():
                (work / "previous").rename(output)
            raise


if __name__ == "__main__":
    main()
