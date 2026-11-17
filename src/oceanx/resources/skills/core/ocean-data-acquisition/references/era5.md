# ERA5 atmospheric reanalysis

Use the [pressure-level catalogue](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-pressure-levels) for fields such as winds, temperature and geopotential at selected hPa levels. Use the [single-level catalogue](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels) for near-surface air temperature, soil water and surface fluxes.

In the authorised download environment, configure the user's CDS account and accept the product terms. Use the catalogue's “Show API request code” for the selected variables, valid UTC times, region (north, west, south, east), format and pressure levels where applicable. Pass that selection to `cdsapi.Client().retrieve(dataset, request, temporary_path)`. Keep the request and its CDS job ID when available so an interrupted transfer can reuse the same result. [CDS API setup](https://cds.climate.copernicus.eu/how-to-api)

A NetCDF request can return a ZIP with separate files for instantaneous and mean-rate fields. Inspect the payload, then validate the union of its members against the requested variables, timestamps, grid and levels. Match field metadata and units: for example, mean surface sensible and latent heat flux can arrive as `avg_ishf` and `avg_slhtf` in W m⁻². Preserve the flux sign convention. Identify an accumulated energy field in J m⁻² separately.

On restart, validate existing single files and split members before submitting. Reuse a matching queued or completed CDS job if possible. Request only the missing selection, stage the result outside the input directory and publish verified files. Record the selected sampling hours when comparing reanalysis to station daily extremes.
