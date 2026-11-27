export const semanticFeatures = [
  'definitionQuery', 'selection', 'joins', 'spatialResolution', 'domains', 'attachments', 'relationshipClasses',
];

const mitigationsByFeature = {
  definitionQuery: 'Record the source WHERE clause, materialize the filtered rows, and compare the resulting IDs and count.',
  selection: 'Freeze the selected object IDs and independently verify that the output contains those rows.',
  joins: 'Record key fields and cardinality, materialize joined fields, and check unmatched and duplicate keys.',
  spatialResolution: 'Compare source and target CRS plus XY, Z and M resolution and tolerance after transfer.',
  domains: 'Export the domain definitions and field assignments and verify both on the destination.',
  attachments: 'Transfer attachments with their parent IDs and independently compare attachment counts and checksums.',
  relationshipClasses: 'Export keys, rules and cardinalities, then verify that the destination relationships resolve.',
};

export function assessSemanticsTransfer({ sourceBackend, targetBackend, featuresDeclared = semanticFeatures }) {
  if (typeof sourceBackend !== 'string' || !sourceBackend.trim() || typeof targetBackend !== 'string' || !targetBackend.trim()) {
    throw Error('INVALID_REQUEST: semantics requires named source and target backends');
  }
  if (!featuresDeclared || typeof featuresDeclared !== 'object') throw Error('INVALID_REQUEST: featuresDeclared must be an array or object');
  const declared = Array.isArray(featuresDeclared) ? featuresDeclared
    : Object.keys(featuresDeclared).filter(feature => featuresDeclared[feature] !== false);
  if (declared.some(feature => !semanticFeatures.includes(feature))) throw Error('INVALID_REQUEST: unknown GIS semantics feature');
  const features = semanticFeatures.filter(feature => declared.includes(feature));
  const transfer = sourceBackend !== targetBackend || targetBackend === 'file';
  const preserved = transfer ? [] : features;
  const droppedOrUnverified = transfer ? features : [];
  return { sourceBackend, targetBackend, preserved, droppedOrUnverified,
    warnings: droppedOrUnverified.map(feature => feature + ': preservation requires destination readback for ' + sourceBackend + ' → ' + targetBackend),
    mitigations: droppedOrUnverified.map(feature => ({ feature, action: mitigationsByFeature[feature] })),
  };
}
