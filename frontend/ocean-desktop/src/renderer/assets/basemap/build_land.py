"""Convert the public-domain Natural Earth 10m physical land shapefile to GeoJSON."""
import json
import sys
from pathlib import Path

import shapefile
import shapely
from shapely.geometry import mapping, shape


def main(source: str) -> None:
    with shapefile.Reader(source) as data:
        land = [
            shape(record.shape.__geo_interface__)
            for record in data.iterShapeRecords()
            if record.record[0].lower() != "null island"
        ]
    polygons = shapely.get_parts(shapely.set_precision(land, 0.0001))
    polygons = shapely.orient_polygons(polygons[~shapely.is_empty(polygons)])
    if not len(polygons) or not shapely.is_valid(polygons).all():
        raise ValueError("Invalid land geometry")
    target = Path(__file__).with_name("ne_10m_land.geojson")
    with target.open("w", encoding="utf-8") as output:
        output.write('{"type":"FeatureCollection","features":[\n')
        for index, polygon in enumerate(polygons):
            if index:
                output.write(",\n")
            feature = {"type": "Feature", "properties": {}, "geometry": mapping(polygon)}
            json.dump(feature, output, separators=(",", ":"))
        output.write("\n]}\n")


if __name__ == "__main__":
    main(sys.argv[1])
