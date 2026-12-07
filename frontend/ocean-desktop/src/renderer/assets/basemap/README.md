# Offline basemap

The desktop, web and demo maps use [Natural Earth land at 1:10,000,000](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-land/) (public domain).
MapLibre renders this coastline locally, even without a CARTO key. The geometry
is suitable for regional context. Use the scientific dataset's own land mask
for analysis.

To regenerate the bundled file, install pyshp and Shapely 2.1 or newer and run
`python build_land.py /path/to/ne_10m_land.shp` with the .dbf and .shx alongside it.
The converter omits the synthetic Null Island marker, snaps coordinates to
0.0001 degrees and separates islands for spatial indexing.
