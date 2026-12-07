import {describe, expect, it} from 'vitest';
import {applyBasemapTheme, configureBasemap, createBasemapStyle, getBasemapStyle} from './basemap.js';
import {desktopMapConfig} from '../shared/map-config.js';
import landData from './assets/basemap/ne_10m_land.geojson?raw';

describe('runtime map configuration', () => {
  it('uses bundled geography when no map key is configured', () => {
    const style = createBasemapStyle('');
    expect(style.sources.land.type).toBe('geojson');
    expect(style.sources.land).toMatchObject({data: expect.stringContaining('ne_10m_land')});
    expect(style.sources['carto-light']).toBeUndefined();
    expect(style.layers.map(layer => layer.id)).toContain('coastline');
  });

  it('retains regional coastline detail and offshore islands around Taiwan', () => {
    type Polygon = {geometry: {coordinates: [number, number][][]}};
    const {features}: {features: Polygon[]} = JSON.parse(landData);
    const rings = features.map(({geometry}) => geometry.coordinates[0]);
    const within = (west: number, south: number, east: number, north: number) =>
      rings.filter(ring => ring.every(([x, y]) => x > west && x < east && y > south && y < north));
    expect(within(120, 21.8, 122.1, 25.4).some(ring => ring.length > 200)).toBe(true);
    expect(within(119.5, 23.45, 119.7, 23.7).length).toBeGreaterThan(0);
  });

  it('changes the map at runtime with an encoded browser key', () => {
    configureBasemap(' first+key ');
    const first = getBasemapStyle().sources['carto-light'];
    expect(first.type).toBe('raster');
    if (first.type !== 'raster') throw new Error('Expected raster');
    expect(first.tiles?.[0]).toContain('?key=first%2Bkey');
    configureBasemap('second');
    const second = getBasemapStyle().sources['carto-light'];
    if (second.type !== 'raster') throw new Error('Expected raster');
    expect(second.tiles?.[0]).toContain('?key=second');
    expect(second.attribution).toContain('CARTO');
    configureBasemap('');
    expect(getBasemapStyle().sources['carto-light']).toBeUndefined();
  });

  it('follows the dark theme with dark geography and dark CARTO tiles', () => {
    const paints: Record<string, unknown> = {};
    let tiles: string[] = [];
    const map = {
      getLayer: () => ({}),
      getSource: () => ({setTiles: (next: string[]) => {tiles = next;}}),
      setPaintProperty: (layer: string, name: string, value: unknown) => {paints[`${layer}:${name}`] = value;},
    };
    configureBasemap('key');
    applyBasemapTheme(map, true);
    expect(paints['land:fill-color']).not.toBe(paints['ocean-background:background-color']);
    expect(tiles[0]).toContain('/dark_all/');
    applyBasemapTheme(map, false);
    expect(paints['land:fill-color']).toBe('#f0eee6');
    expect(tiles[0]).toContain('/light_all/');
    configureBasemap('');
  });

  it('exposes only the browser map key and ignores legacy build settings', () => {
    expect(desktopMapConfig({OCEAN_DESKTOP_CARTO_API_KEY: ' browser-key ',
      DEEPSEEK_API_KEY: 'private-model-key', VITE_CARTO_BASEMAPS_API_KEY: 'old'}))
      .toEqual({cartoKey: 'browser-key'});
    expect(desktopMapConfig({VITE_CARTO_BASEMAPS_API_KEY: 'old'})).toEqual({cartoKey: ''});
  });
});
