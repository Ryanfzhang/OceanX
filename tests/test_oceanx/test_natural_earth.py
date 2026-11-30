"""The Natural Earth files installed with OceanX are where cartopy looks for them, without a network."""

import os
import subprocess
import sys

import pytest

from oceanx import natural_earth


def test_files_live_in_the_environment_that_runs_the_agents_code(tmp_path):
    assert natural_earth.data_root(tmp_path) == tmp_path / "share" / "cartopy"
    assert natural_earth.data_root() == natural_earth.data_root(sys.prefix)
    assert natural_earth.shapefile(tmp_path, "50m", "physical", "coastline") == (
        tmp_path / "shapefiles" / "natural_earth" / "physical" / "ne_50m_coastline.shp")


def test_missing_lists_every_feature_at_every_scale_until_it_is_there(tmp_path):
    assert len(natural_earth.missing(tmp_path)) == len(natural_earth.FEATURES) * len(natural_earth.SCALES)
    for category, name in natural_earth.FEATURES:
        for scale in natural_earth.SCALES:
            path = natural_earth.shapefile(tmp_path, scale, category, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
    assert natural_earth.missing(tmp_path) == []


def test_cartopy_reads_an_installed_file_through_the_variable_before_the_network(tmp_path):
    pytest.importorskip("cartopy")
    installed = natural_earth.shapefile(tmp_path, "10m", "physical", "coastline")
    installed.parent.mkdir(parents=True)
    installed.touch()
    # A data directory that does not exist: cartopy would have to download into it if it ignored the variable.
    environment = {**os.environ, natural_earth.DATA_DIR_ENV: str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "empty")}
    program = ("from cartopy.io import shapereader; "
               "print(shapereader.natural_earth(resolution='10m', category='physical', name='coastline'))")
    found = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True, text=True, env=environment, check=True, timeout=120)
    assert found.stdout.strip() == str(installed)
