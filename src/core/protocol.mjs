export const V1_PROTOCOL = 'arcgis-pro-agent/v1';
export const V2_PROTOCOL = 'arcgis-pro-agent/v2';
export const supportedProtocols = Object.freeze([V1_PROTOCOL, V2_PROTOCOL]);

const v2Actions = new Map([
  ['get_world_snapshot', 'world_snapshot_cache'], ['diagnose_locks', 'diagnose_locks'],
  ['patch_cim', 'patch_cim_rfc6902'], ['dockpane_status', 'companion_dockpane'],
  ['dockpane_control', 'companion_dockpane'],
  ...['scale_bar', 'north_arrow', 'picture', 'table_frame'].map(kind => [`layout_add_${kind}`, 'layout_extended_authoring']),
]);

export function requireConnectorFeatures(connector, action, args) {
  const required = new Set();
  if (v2Actions.has(action)) required.add(v2Actions.get(action));
  if (args.expectedEtags) required.add('resource_etag_events');
  if (action === 'inspect_context' && (args.mode === 'cached' || args.includeCimDigests === false)) required.add('world_snapshot_cache');
  if (action === 'query_features') {
    if (args.predicate || args.spatialFilter) required.add('predicate_spatial_query');
    if (args.afterObjectId !== undefined) required.add('keyset_pagination');
  }
  if (args.chainGroup !== undefined || args.chainWithPrevious !== undefined) required.add('chained_edit_operation');
  if (['export_map', 'export_layout'].includes(action) && (
    !['png', 'pdf'].includes(args.format) || args.preview === true ||
    ['embedFonts', 'compressVectorGraphics', 'geoRefInfo', 'layersAndAttributes'].some(key => args[key] !== undefined)
  )) required.add('export_extended_formats');
  if (['layout_add_text', 'layout_update_element'].includes(action) && (
    (action === 'layout_update_element' && args.fontSize !== undefined) ||
    ['fontName', 'fontStyle', 'color', 'horizontalAlignment'].some(key => args[key] !== undefined)
  )) required.add('layout_extended_authoring');
  const missing = [...required].filter(feature => !connector?.features?.includes(feature));
  if (missing.length) throw Error(`CONNECTOR_UPGRADE_REQUIRED: ${action} requires ${missing.join(', ')}; install the current Pro Add-in`);
}

// 'version' is the connector wire version. 'connectorBuild' is independent.
// The v2 feature bitmap uses the existing, extensible names in ping.features.
const stableV2 = /^2\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?![\s\S])/;
const names = values => Array.isArray(values) && values.every(value => typeof value === 'string' && /^[a-z][a-z0-9_.:-]*(?![\s\S])/i.test(value));

export function negotiateConnectorHandshake(ping, requiredFeatures = []) {
  if (ping?.software !== 'ArcGISPro') return { compatible: false, reason: 'software' };
  const { protocol, version, connectorBuild: build, actions, features } = ping;
  if (protocol === V1_PROTOCOL) {
    if (version !== '0.4.2') return { compatible: false, reason: 'version' };
  } else if (protocol === V2_PROTOCOL) {
    if (typeof version !== 'string' || !stableV2.test(version)) return { compatible: false, reason: 'version' };
    if (!names(features) || (actions !== undefined && !names(actions))) return { compatible: false, reason: 'feature_bitmap' };
  } else return { compatible: false, reason: 'protocol' };

  const advertised = new Set(Array.isArray(features) ? features : []);
  const missingFeatures = requiredFeatures.filter(feature => !advertised.has(feature));
  if (missingFeatures.length) return { compatible: false, reason: 'required_features', missingFeatures };

  return { compatible: true, protocol, version, connector: { build, actions, features } };
}
