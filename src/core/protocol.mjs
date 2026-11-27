export const V1_PROTOCOL = 'arcgis-pro-agent/v1';
export const V2_PROTOCOL = 'arcgis-pro-agent/v2';
export const supportedProtocols = Object.freeze([V1_PROTOCOL, V2_PROTOCOL]);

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
