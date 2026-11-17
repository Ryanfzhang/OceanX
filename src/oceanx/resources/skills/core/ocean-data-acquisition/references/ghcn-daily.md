# NOAA GHCN-Daily station observations

The [NOAA HTTPS archive](https://www.ncei.noaa.gov/pub/data/ghcn/daily/) serves public station files without a token. Read `ghcnd-stations.txt` for station IDs, coordinates and elevations. Join `ghcnd-inventory.txt` by station ID and element to choose candidate stations for the requested region and years. For each selected ID, download `all/<station-id>.dly`. Keep the IDs as strings and retain the station metadata with the observations.

Each fixed-width row contains one station, year, month and element, followed by 31 groups of VALUE, MFLAG, QFLAG and SFLAG. Decode valid calendar dates; treat −9999 as missing. For a quality-screened temperature series, exclude nonblank QFLAG, retain the flag policy and convert TMAX/TMIN from tenths of °C to °C. Units and flags differ by element. [NOAA file layout, units and flag definitions](https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt)

Inventory start/end years can span gaps. Check actual valid days per station for the event and baseline, and check for duplicate station–date–element records. Preserve station observation dates when matching to UTC reanalysis. Reuse verified station files, retry missing or interrupted transfers, and record retrieval date, product version and selection alongside the output.
