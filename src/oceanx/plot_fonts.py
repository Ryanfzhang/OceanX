"""Install the optional CJK fallback in the Python environment used for plotting.

Run once at setup time. The execution sandbox never needs network access for fonts.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

REVISION = "a85815a42757630ce188fdad368c2dfc444d4773"
BASE = f"https://raw.githubusercontent.com/google/fonts/{REVISION}/ofl/notosanssc/"
FONT = "NotoSansSC%5Bwght%5D.ttf"
DIGESTS = {
    FONT: "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da",
    "OFL.txt": "1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9",
}
WEIGHTS = {"NotoSansSC-Regular.ttf": 400, "NotoSansSC-Bold.ttf": 700}


def _download(name: str) -> bytes:
    with urlopen(BASE + name, timeout=90) as response:  # noqa: S310 - fixed HTTPS origin
        data = response.read(24 * 1024 * 1024)
    if sha256(data).hexdigest() != DIGESTS[name]:
        raise ValueError(f"Unexpected checksum for {name}")
    return data


def install(prefix: Path) -> Path:
    root = prefix / "share" / "oceanx" / "fonts"
    missing = [name for name in ("OFL.txt", *WEIGHTS) if not (root / name).is_file()]
    if not missing:
        return root
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as staging:
        temporary = Path(staging)
        if "OFL.txt" in missing:
            (temporary / "OFL.txt").write_bytes(_download("OFL.txt"))
        if any(name in missing for name in WEIGHTS):
            from fontTools.ttLib import TTFont
            from fontTools.varLib.instancer import instantiateVariableFont

            data = _download(FONT)
            for name, weight in WEIGHTS.items():
                if name in missing:
                    with TTFont(BytesIO(data)) as font:
                        instantiateVariableFont(font, {"wght": weight}, inplace=True, updateFontNames=True)
                        font.save(temporary / name)
        for name in missing:
            (temporary / name).replace(root / name)
    return root


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path(sys.prefix))
    print(install(parser.parse_args().prefix))
