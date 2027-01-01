import { geoArea } from 'd3-geo';

export interface GeoJSONFeature {
  type: 'Feature';
  properties: {
    name: string;
    state?: string;
    [key: string]: any;
  };
  geometry: {
    type: 'Polygon' | 'MultiPolygon';
    coordinates: any;
  };
}

export interface GeoJSONData {
  type: 'FeatureCollection';
  features: GeoJSONFeature[];
}

// District exteriors cover less than a hemisphere. D3 expects their holes
// to use the opposite winding, including in each part of a MultiPolygon.
function normalizePolygon(rings: number[][][]): number[][][] {
  return rings.map((ring, index) => {
    const complement = geoArea({ type: 'Polygon', coordinates: [ring] }) > 2 * Math.PI;
    return complement === (index > 0) ? ring : ring.slice().reverse();
  });
}

export function normalizeGeoJSON(geo: GeoJSONData): GeoJSONData {
  return {
    ...geo,
    features: geo.features.map(feature => {
      const geometry = feature.geometry;
      if (!geometry) return feature;
      const coordinates = geometry.type === 'MultiPolygon'
        ? geometry.coordinates.map(normalizePolygon)
        : normalizePolygon(geometry.coordinates);
      return { ...feature, geometry: { ...geometry, coordinates } };
    }),
  };
}
