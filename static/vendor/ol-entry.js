// Only the OpenLayers pieces the map uses, so slow machines download ~1/3 of the full build.
// Rebuild static/vendor/ol.js after changing this list:
//   npm i --no-save ol@10.11.0 esbuild
//   npx esbuild static/vendor/ol-entry.js --bundle --minify --format=esm --outfile=static/vendor/ol.js
export { default as Map } from "ol/Map.js";
export { default as View } from "ol/View.js";
export { default as Feature } from "ol/Feature.js";
export { default as VectorLayer } from "ol/layer/Vector.js";
export { default as VectorSource } from "ol/source/Vector.js";
export { default as GeoJSON } from "ol/format/GeoJSON.js";
export { Point, LineString, Polygon } from "ol/geom.js";
export { Style, Fill, Stroke, Text, RegularShape, Circle, Icon } from "ol/style.js";
export { fromLonLat, transformExtent } from "ol/proj.js";
export { default as ScaleLine } from "ol/control/ScaleLine.js";
export { defaults as defaultControls } from "ol/control/defaults.js";
export { defaults as defaultInteractions } from "ol/interaction/defaults.js";
