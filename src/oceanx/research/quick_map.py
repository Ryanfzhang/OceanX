"""One sandbox invocation for prescribed surface maps in the interactive single agent."""

import json
from datetime import date
from pathlib import Path

from pydantic import Field, field_validator

from oceanx.agent_tools import ToolExecutionContext, ToolResult
from oceanx.tools import OceanExpertRunCodeInput, OceanExpertRunCodeTool, OceanToolInput


class SurfaceMapInput(OceanToolInput):
    variable: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$",
                          description="Source variable, e.g. chlorophyll, temp, salt, oxygen, u or v.")
    period: str = Field(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$",
                        description="YYYY-MM-DD for a day, YYYY-MM for a month mean, YYYY for an annual mean.")

    @field_validator("period")
    @classmethod
    def valid_period(cls, value: str) -> str:
        date.fromisoformat(value + "-01" * (2 - value.count("-")))
        return value


# The kernel keeps its namespace between calls. Keep data and imports local, and
# leave the actual executed selection in the task notebook for reproducibility.
_SCRIPT = '''
def _oceanx_surface_map(roots, variable, period):
    import json
    from pathlib import Path
    import numpy as np
    import xarray as xr
    from PIL import Image
    from oceanx.scientific_view import save_field_map

    year = period[:4]
    candidates, other_files = set(), set()
    extensions = {".nc", ".nc4", ".cdf"}
    for source in roots:
        root = Path(source).resolve()
        if root.is_file() and root.suffix.lower() in extensions:
            candidates.add(root)
        elif root.is_dir():
            for folder in (root / variable / year, root / variable, root / year, root):
                if not folder.resolve().is_relative_to(root) or not folder.is_dir():
                    continue
                for path in folder.iterdir():
                    if path.suffix.lower() not in extensions or path.name.startswith("."):
                        continue
                    match = variable in path.stem and year in path.stem
                    if not match and len(other_files) >= 2:
                        continue
                    target = path.resolve()
                    if target.is_relative_to(root) and target.is_file():
                        (candidates if match else other_files).add(target)
    # A user can attach an ordinary folder containing e.g. ocean.nc. Its
    # filename need not encode the variable or date. Never guess between files.
    if not candidates:
        candidates = other_files
    if len(candidates) != 1:
        raise ValueError("Need one unambiguous source. Inspect ocean_resources for other layouts.")
    source = candidates.pop()
    with xr.open_dataset(source) as ds:
        field = ds[variable]
        units = str(field.attrs.get("units", "")).strip()
        if not units:
            raise ValueError("Confirm missing units before mapping")
        if units == "milligrams_chlorophyll meter-3":
            units = "mg m^-3"
        lon = next((k for k in ("lon", "longitude") if k in field.indexes), None)
        lat = next((k for k in ("lat", "latitude") if k in field.indexes), None)
        depth = next((k for k in ("z", "depth") if k in field.indexes), None)
        if "time" not in field.indexes or set(field.dims) != {"time", depth, lon, lat}:
            raise ValueError("Expected a regular depth-resolved daily field")
        data = field.sel(time=period, **{depth: 0})
        days = data.time.dt.strftime("%Y-%m-%d").values.tolist()
        # ISO precision defines the interval. Check all calendar days before averaging.
        start = np.datetime64(period)
        expected = np.arange(start.astype("datetime64[D]"), (start + 1).astype("datetime64[D]"))
        count = len(expected)
        expected = expected.astype(str).tolist()
        if days != expected:
            raise ValueError("Expected exactly one record per calendar day")
        times = [str(data.time.values[i]) for i in (0, -1)]
        if count > 1:
            # Bound peak memory and give every valid day equal weight, including leap day.
            data = data.transpose("time", lat, lon)
            total = np.zeros(data.shape[1:], dtype=np.float64)
            valid_days = np.zeros_like(total, dtype=np.int32)
            for offset in range(0, count, 16):
                block = data.isel(time=slice(offset, offset + 16)).values
                valid = np.isfinite(block)
                total += np.sum(block, axis=0, where=valid, dtype=np.float64)
                valid_days += valid.sum(axis=0)
            total[valid_days == 0] = np.nan
            np.divide(total, valid_days, out=total, where=valid_days > 0)
            data = data.isel(time=0, drop=True).copy(data=total)
        else:
            data = data.isel(time=0).load()
    label = "Mean surface" if count > 1 else "Surface"
    title = f"{label} {variable} ({period})"
    receipt = save_field_map(data, f"surface-{variable}-{period}.nc", x=lon, y=lat,
                             title=title, units=units, spacing="adaptive")
    with Image.open(receipt["preview"]) as preview:
        preview.verify()
    print(json.dumps(dict(receipt, title=title, records=count, depth=0, source=source.name,
                          first_time=times[0], last_time=times[-1],
                          longitude=[float(data[lon].min()), float(data[lon].max())],
                          latitude=[float(data[lat].min()), float(data[lat].max())],
                          aggregation="mean of available daily values" if count > 1 else "single daily record")))

'''


class SurfaceMapTool(OceanExpertRunCodeTool):
    name = "plot_surface_map"
    description = (
        "First choice for a single full-domain surface map from attached daily NetCDF data "
        "(one day, monthly mean or annual mean). Resolves sources, checks dates, depth zero, units and masks, "
        "saves and verifies the interactive map with preview. No prior file search needed."
    )
    input_model = SurfaceMapInput

    async def execute(self, arguments: SurfaceMapInput, context: ToolExecutionContext) -> ToolResult:
        if self.services.task_context is None:
            return self._error("No attached data context")
        info = await self.services.task_context()
        sources = [*info.get("task_sources", []), *info.get("dataset_context", {}).get("sources", [])]
        roots = sorted({str(s["path"]) for s in sources if s.get("access") == "read_only" and s.get("path")})
        if not roots:
            return self._error("No readable attached data. Ask for a source if needed.")
        variable, period = arguments.variable, arguments.period
        result = await super().execute(OceanExpertRunCodeInput(
            purpose=f"Map surface {variable} for {period} and verify the saved field",
            code=_SCRIPT + f"_oceanx_surface_map({roots!r}, {variable!r}, {period!r})\n",
        ), context)
        if result.is_error:
            return result
        run = json.loads(result.output)
        if run["returncode"] != 0 or run.get("file_errors"):
            return self._error("Use the normal analysis tools. " + str(run.get("file_errors") or run["stderr"][-700:]))
        try:
            receipt = json.loads(run["stdout"].strip().splitlines()[-1])
            stem = Path(receipt["file"]).stem
        except (IndexError, KeyError, ValueError):
            return self._error("Missing map receipt. Check the saved output before proceeding.")
        receipt["binding"] = f"[{self.services.agent_thread_id}/{stem}]"
        receipt["next"] = (
            "Check the preview once with read_file, then answer in one sentence with the binding. "
            "Use measured metadata only. Do not infer extent from tick labels or interpret causes."
        )
        return self._json(receipt)
