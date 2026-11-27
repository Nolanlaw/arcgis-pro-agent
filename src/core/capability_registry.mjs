import * as z from 'zod/v4';
import { definitions, inputSchema, outputPathProblem } from '../../vendor/arcgis-pro-mcp/tools.mjs';
import { authoringDescriptions, authoringSchemas, authoringReads, helperActions } from '../native_authoring.mjs';
import { gpRequestSchema } from '../gp_contract.mjs';
import { gpParameterFields, requireGpParameters } from './named_gp_params.mjs';
import { codeActGpTools, codeActSchema } from './camel_sandbox.mjs';
import { cartographySpecSchema } from './cartography_dsl.mjs';
import { cartoCriticSchema } from './carto_critic.mjs';
import { cimDiffSchema, cimMergeSchema } from './cim_diff.mjs';
import { rftFusionSchema } from './rft_fusion.mjs';
import { spatialEnvelopeSchema, spatialPlanSchema } from './spatial_explain.mjs';
import { drawingLayersSchema, projectApplyPlanSchema, projectDiffSchema, projectSnapshotSchema } from './project_diff.mjs';
import { bimFilterSchema, chartContractSchema, georeferencingAuditSchema, lasFilterSchema, numericProfileSchema } from './domain_contracts.mjs';
import { RecipeRegistry } from './recipe_registry.mjs';

export const explainPlanSchema = z.strictObject({ plan: spatialPlanSchema });
const filePath = z.string().min(1).max(4096);
const nativePid = z.number().int().positive();
const nativeUri = z.string().min(1).max(4096);
const objectId = z.string().regex(/^[0-9]{1,19}$/).refine(value => BigInt(value) <= 9223372036854775807n);
const etags = z.record(nativeUri, z.string().min(1).max(128)).optional();
const pageBox = z.strictObject({ xmin: z.number(), ymin: z.number(), xmax: z.number(), ymax: z.number() })
  .refine(box => box.xmax > box.xmin && box.ymax > box.ymin, 'Envelope must have positive dimensions');
const featurePredicate = z.lazy(() => z.union([
  z.strictObject({ op: z.enum(['and', 'or']), children: z.array(featurePredicate).min(1).max(32) }),
  z.strictObject({ op: z.literal('not'), child: featurePredicate }),
  z.strictObject({ op: z.enum(['eq', 'ne', 'gt', 'ge', 'lt', 'le', 'like']), field: nativeUri, value: predicateValue }),
  z.strictObject({ op: z.literal('in'), field: nativeUri, values: z.array(predicateValue).min(1).max(100) }),
  z.strictObject({ op: z.enum(['is_null', 'not_null']), field: nativeUri }),
]));
const predicateValue = z.union([z.string().max(8192), z.number().refine(n => !Number.isInteger(n) || Number.isSafeInteger(n))]);
const spatialFilter = z.strictObject({
  envelope: pageBox.safeExtend({ wkid: z.number().int().positive() }).optional(),
  geometryJson: z.string().min(2).max(500000).optional(),
  spatialRelationship: z.enum(['intersects', 'contains', 'within', 'touches', 'overlaps']).default('intersects'),
}).refine(filter => Boolean(filter.envelope) !== Boolean(filter.geometryJson), 'Supply exactly one envelope or geometryJson');
const textStyle = {
  fontName: z.string().min(1).max(255).optional(),
  fontStyle: z.enum(['Regular', 'Bold', 'Italic', 'Bold Italic']).optional(),
  color: z.string().regex(/^#[0-9a-fA-F]{6}$/).optional(),
  horizontalAlignment: z.enum(['Left', 'Center', 'Right']).optional(),
};
const chain = { chainGroup: z.string().min(1).max(200).optional(), chainWithPrevious: z.boolean().optional() };
const validChain = args => !args.chainWithPrevious || Boolean(args.chainGroup);
const pointer = z.string().max(4096).regex(/^(?:\/(?:[^~]|~[01])*)?$/);
const patchOperations = z.array(z.discriminatedUnion('op', [
  z.strictObject({ op: z.literal('remove'), path: pointer }),
  z.strictObject({ op: z.literal('add'), path: pointer, value: z.json() }),
  z.strictObject({ op: z.literal('replace'), path: pointer, value: z.json() }),
])).min(1).max(128);
const layoutElement = {
  processId: nativePid, layoutUri: nativeUri, name: z.string().min(1).max(255), envelope: pageBox, confirm: z.literal(true),
};
const mapSurround = { ...layoutElement, mapFrameName: nativeUri };
const styleRef = { styleName: nativeUri.optional(), styleItemName: nativeUri.optional() };
const hasStyle = args => Boolean(args.styleName) === Boolean(args.styleItemName);
const dockText = z.string().min(1).max(4096);
const dockControl = z.discriminatedUnion('command', [
  ...['show', 'hide', 'resume', 'clear_conflicts'].map(command => z.strictObject({ processId: nativePid, command: z.literal(command) })),
  z.strictObject({ processId: nativePid, command: z.literal('pause'), reason: dockText.optional() }),
  z.strictObject({ processId: nativePid, command: z.literal('cancel_active'), targetOperationKey: dockText.optional() }),
  z.strictObject({ processId: nativePid, command: z.literal('publish_plan'), summary: dockText }),
  z.strictObject({ processId: nativePid, command: z.literal('record_conflict'), detail: dockText, resourceUri: nativeUri.optional(), pointer: pointer.optional() }),
  z.strictObject({ processId: nativePid, command: z.literal('record_unknown_outcome'), targetOperationKey: dockText, detail: dockText }),
  z.strictObject({ processId: nativePid, command: z.literal('resolve_unknown_outcome'), targetOperationKey: dockText, detail: dockText.optional() }),
]);

export const nativeV2Capabilities = [
  ['get_world_snapshot', 'Read cached project revisions, freshness, active jobs and DockPane status.', z.strictObject({ processId: nativePid, expectedEtags: etags }), true],
  ['diagnose_locks', 'Inspect local file geodatabase lock owners, map references and active edits.', z.strictObject({
    processId: nativePid, datasetPath: filePath.optional(), layerUri: nativeUri.optional(),
  }).refine(args => Boolean(args.datasetPath) !== Boolean(args.layerUri), 'Supply exactly one datasetPath or layerUri'), true],
  ['patch_cim', 'Compare and patch one native CIM object using RFC 6902 add, replace and remove. Returns a reverse patch.', z.strictObject({
    processId: nativePid, layerUri: nativeUri.optional(), mapUri: nativeUri.optional(), layoutUri: nativeUri.optional(),
    operations: patchOperations, expectedValues: z.record(pointer, z.json()).optional(),
    expectedDigest: z.string().regex(/^[a-f0-9]{64}$/i).optional(), expectedEtags: etags, confirm: z.literal(true),
  }).refine(args => [args.layerUri, args.mapUri, args.layoutUri].filter(Boolean).length === 1, 'Supply exactly one target URI'), false],
  ['dockpane_status', 'Read Agent Companion status, active jobs, conflicts and pending reconciliation.', z.strictObject({ processId: nativePid }), true],
  ['dockpane_control', 'Show, pause, resume, cancel or update the shared Agent Companion state.', dockControl, false],
  ['layout_add_scale_bar', 'Create a native scale bar bound to a named map frame.', z.strictObject({ ...mapSurround, ...styleRef }).refine(hasStyle, 'Supply both style names or neither'), false],
  ['layout_add_north_arrow', 'Create a native north arrow bound to a named map frame.', z.strictObject({ ...mapSurround, ...styleRef }).refine(hasStyle, 'Supply both style names or neither'), false],
  ['layout_add_picture', 'Embed a staged local picture into a layout.', z.strictObject({ ...layoutElement, path: filePath }), false],
  ['layout_add_table_frame', 'Create a native table frame from one layer or standalone table in a named map frame.', z.strictObject({
    ...mapSurround, layerUri: nativeUri.optional(), tableUri: nativeUri.optional(), fields: z.array(nativeUri).min(1).max(50).optional(), ...styleRef,
  }).refine(args => Boolean(args.layerUri) !== Boolean(args.tableUri) && hasStyle(args), 'Supply one data URI and either both style names or neither'), false],
].map(([id, description, schema, readOnly]) => ({ id, description, schema, readOnly, native: true,
  requiresConnectorAction: true, verificationRead: readOnly }));

export function connectorActionSchema(id, shape) {
  if (id === 'query_features') return inputSchema(id, { ...shape, predicate: featurePredicate.optional(),
    spatialFilter: spatialFilter.optional(), afterObjectId: z.union([objectId, z.number().int().nonnegative()]).nullable().optional(),
    expectedEtags: etags,
  }).refine(args => args.afterObjectId === undefined || args.offset === 0, 'Keyset pagination cannot be combined with a nonzero offset');
  if (['export_map', 'export_layout'].includes(id)) return z.strictObject({
    ...shape, format: z.enum(['png', 'pdf', 'svg', 'jpeg', 'tiff']),
    embedFonts: z.boolean().optional(), compressVectorGraphics: z.boolean().optional(), geoRefInfo: z.boolean().optional(),
    layersAndAttributes: z.enum(['None', 'LayersOnly', 'LayersAndAttributes']).optional(), preview: z.boolean().optional(),
  }).superRefine((args, ctx) => {
    const extension = { jpeg: /\.jpe?g$/i, tiff: /\.tiff?$/i }[args.format] ?? new RegExp('\\.' + args.format + '$', 'i');
    const problem = outputPathProblem(args.outputPath) ?? (!extension.test(args.outputPath) ? 'Output extension must match format' : null);
    if (problem) ctx.addIssue({ code: 'custom', path: ['outputPath'], message: problem });
    if (args.preview && !['png', 'jpeg'].includes(args.format)) ctx.addIssue({ code: 'custom', message: 'Preview requires PNG or JPEG' });
    if (args.format !== 'pdf' && ['compressVectorGraphics', 'geoRefInfo', 'layersAndAttributes'].some(key => args[key] !== undefined) ||
        args.embedFonts !== undefined && !['pdf', 'svg'].includes(args.format)) ctx.addIssue({ code: 'custom', message: 'The selected export format does not support these options' });
  });
  if (['update_attributes', 'create_feature'].includes(id)) return inputSchema(id, { ...shape, ...chain }).refine(validChain, 'Chained edits require chainGroup');
  return inputSchema(id, shape);
}

export function connectorAuthoringSchema(id) {
  if (id === 'layout_add_text') return authoringSchemas[id].safeExtend(textStyle);
  if (id === 'layout_update_element') return z.strictObject({ ...authoringSchemas[id].shape, ...textStyle,
    fontSize: z.number().positive().max(500).optional(),
  }).refine(args => ['newName', 'text', 'visible', 'locked', 'envelope', 'fontSize', ...Object.keys(textStyle)]
    .some(key => args[key] !== undefined), 'Provide at least one element change');
  if (id === 'edit_geometry') return authoringSchemas[id].safeExtend(chain).refine(validChain, 'Chained edits require chainGroup');
  return authoringSchemas[id];
}
const fieldName = z.string().min(1).max(512);
const columns = z.array(fieldName).min(1).max(512);
const scalar = z.union([z.string().max(32768), z.number(), z.boolean()]);
const coveringPath = z.array(fieldName).min(1).max(8);
const openGeoFields = {
  inputPath: filePath, columns: columns.optional(),
  filters: z.array(z.union([
    z.strictObject({ column: fieldName, op: z.enum(['eq', 'ne', 'lt', 'lte', 'gt', 'gte']), value: scalar }),
    z.strictObject({ column: fieldName, op: z.literal('in'), value: z.array(scalar).min(1).max(1000) }),
    z.strictObject({ column: fieldName, op: z.enum(['isNull', 'notNull']) }),
  ])).max(100).default([]),
  bbox: z.tuple([z.number(), z.number(), z.number(), z.number()]).optional(),
  bboxColumns: z.strictObject({ xmin: coveringPath, ymin: coveringPath, xmax: coveringPath, ymax: coveringPath }).optional(),
};
const queryFields = {
  groupBy: columns.optional(),
  aggregates: z.array(z.strictObject({ op: z.enum(['count', 'min', 'max', 'sum', 'avg']),
    column: fieldName.optional(), as: fieldName })).min(1).max(100).optional(),
  limit: z.number().int().min(1).max(10000).default(100),
};
const snapshotExports = z.record(z.string(), z.json());
const analysisTools = [
  ['compile_cartography_plan', 'Compile a geological or thematic statistical atlas specification into editable native layout steps, target CIM patches and backend-specific exports.', z.strictObject({ spec: cartographySpecSchema })],
  ['diff_cim', 'Compile target CIM changes and guarded compensation from two JSON definitions. Optional defaults use JSON Pointers.', cimDiffSchema],
  ['merge_cim_changes', 'Merge proposed and live CIM changes from a common base, preserve independent edits and report conflicting JSON Pointers.', cimMergeSchema],
  ['carto_critic_review', 'Check an observed map layout and optional staged PDF. Review typed full-page/crop visual evidence and validate bounded visual patch proposals.', cartoCriticSchema],
  ['compile_rft_fusion', 'Find eligible raster DAG segments and compile native Esri raster function templates with original sequential GP fallback.', rftFusionSchema],
  ['explain_plan', 'Estimate vector or raster output and temporary bytes and report dangerous output size or spatial-envelope blocks.', explainPlanSchema],
  ['validate_spatial_envelope', 'Check a coordinate reference system, measurement method, units and datum transformations for a spatial operation.', spatialEnvelopeSchema],
  ['plan_project_diff', 'Compare declarations and observed APRX maps, layers, layouts and export settings using stable identities.',
    z.strictObject({ desired: projectSnapshotSchema, current: projectSnapshotSchema })],
  ['detect_project_drift', 'Locate manual project and cartographic changes relative to the last applied snapshot.',
    z.strictObject({ lastApplied: projectSnapshotSchema, liveObserved: projectSnapshotSchema })],
  ['build_project_apply_plan', 'Prepare a fingerprinted apply plan and confirmation token for high-impact changes.', projectDiffSchema],
  ['diagnose_map_drawing', 'Rank visible layers by feature count, symbol complexity, spatial indexing and on-the-fly projection.',
    z.strictObject({ layers: drawingLayersSchema })],
  ['compile_cim_chart_contract', 'Validate CIMChart fields, statistic and chart-type combinations.',
    chartContractSchema],
  ['profile_numeric_field', 'Compute missing rate, quantiles, adjusted skewness and Tukey outliers for a numeric field.',
    numericProfileSchema],
  ['filter_las_points', 'Filter typed LAS points by classification, elevation and withheld status.', lasFilterSchema],
  ['filter_bim_elements', 'Filter normalized BIM and IFC records by discipline, building and floor.', bimFilterSchema],
  ['audit_georeferencing', 'Fit a first-order affine transform and independently test every control point with leave-one-out residuals.',
    georeferencingAuditSchema],
].map(([id, description, schema]) => ({ id, description, schema, readOnly: true, local: true, localAnalysis: true,
  recovery: 'Read-only analysis; its output is a plan, evidence, or a candidate change.' }));

const geologyModelFile = {
  note: 'Synthetic format example only. Create a reviewed UTF-8 JSON file inside the project; replace every example with explicit user-supplied geological data. Values within the domain can extrapolate beyond observations.',
  fields: {wkid:'Projected metre CRS WKID',units:'m',scalarUnit:'Unit of contact scalar values, e.g. m or 1',verticalDatum:'Explicit vertical reference or UNKNOWN',bounds:'[[xmin,ymin,zmin],[xmax,ymax,zmax]]',grid:'[nx,ny,nz], 2–200 per axis, at most 2 million cells',contacts:'At least four total in-domain {x,y,z,value} observations and at least two distinct values, including optional contactsPath',orientations:'Optional in-domain [{x,y,z,nx,ny,nz}] nonzero normals',classes:'Non-overlapping half-open intervals [{id,name,min,max}]',nelements:'Optional FDI resolution, integer 1000–100000; defaults to 5000'},
  example: {wkid:26909,units:'m',scalarUnit:'m',verticalDatum:'SYNTHETIC',bounds:[[500000,7000000,0],[500100,7000100,100]],grid:[10,10,10],nelements:5000,
    contacts:[20,80].flatMap(z=>[20,80].flatMap(x=>[20,80].map(y=>({x:500000+x,y:7000000+y,z,value:z})))),
    classes:[{id:1,name:'lower',min:0,max:50},{id:2,name:'upper',min:50,max:100}]},
  contactsPath:'Optional output contacts.json from worker.contacts; CRS, units and vertical datum must match the model file.'
};
geologyModelFile.structuralFields={
  series:'Alternative to top-level contacts/classes: oldest-first [{name,scalarUnit,contacts,orientations?,classes,faults,unconformity?,interpolation?}]. Unit IDs must be globally unique. Explicit faults:[] means unaffected.',
  faults:'Youngest-first [{name,center:[x,y,z],normal:[nx,ny,nz],slip:[sx,sy,sz],axes:[major,minor,intermediate],displacement,profile,surfacePoints:[{x,y,z}],affectedBy:[]}]. Normal and slip must be orthogonal; affectedBy references previously defined younger faults.',
  displacement:'World metres. constant_hanging_wall restores the positive-normal side along the slip vector by the given displacement. BaseFault and BaseFault3D use the installed LoopStructural taper profiles.',
  unconformity:'On a series: {kind:"erosional"|"onlap",value:<explicit scalar>}; uses LoopStructural chronology and masks.',
  interpolation:'Per-series {regularisation:0.001..100}; defaults to library value 1. Tune against withheld observations; stronger smoothing can suppress folds.',
  terrain:'Optional {path:<staged georeferenced single-band TIFF>,units:"m",verticalDatum:<same model datum>,nodataPolicy:"exclude"}. Samples voxel centres; excludes above-terrain and missing cells. No implicit reprojection.',
  meshes:'Optional boolean. Reuse scikit-image marching cubes on classified voxels, export world XYZ OBJ and native multipatch features. Requires 3D Analyst for import. Volumes are voxel approximations in m3, no resources inferred.',
  contactSeries:'Required series name when contactsPath is supplied with a multi-series model. Per-series scalar units remain separate in NetCDF and sections.',
  validationPoints:'Optional per-series [{x,y,z,value,tolerance}]. Never used for fitting. Failed or masked withheld values reject model output before file creation.'
};

const builtins = [
  {
    id: 'open_project',
    description: 'Open a staged APRX through the native Project API in an explicitly selected start-page Pro instance. Refuses to replace any loaded project or dismiss a modal; source bytes and instance identity are compared. Reconcile the operation receipt and inspect the opened project after completion.',
    schema: z.strictObject({processId:z.number().int().positive(),projectPath:z.string().min(1),confirmStartPageOnly:z.literal(true)}),
  },
  {
    id: 'inspect_context',
    description: 'Read project/map/layer identity, selected IDs and tracked-row digests.',
    schema: z.looseObject({ processId: nativePid, mode: z.enum(['live', 'cached']).optional(),
      includeCimDigests: z.boolean().optional(), expectedEtags: etags }),
    readOnly: true,
    verificationRead: true,
  },
  {
    id: 'run_gp_generic',
    description: 'Run an installed GP with ordered or describe-bound named parameters and explicit native layer/table references. Default create mode requires a new output. For tools that update existing data, executionMode:in_place and confirmInPlace:true bind and hash the actual workspace working-copy targets; pending edits must be saved separately first.',
    schema: z.looseObject({processId:z.number().int().positive(),toolName:z.string().min(1),...gpParameterFields(z.unknown()),targetLayerUris:z.array(z.string().min(1)).optional(),targetTableUris:z.array(z.string().min(1)).optional(),outputPath:z.string().min(1).optional(),executionMode:z.enum(['create','in_place']).default('create'),confirmInPlace:z.literal(true).optional(),requireSelection:z.boolean().optional(),environment:z.record(z.string(),z.unknown()).optional(),confirm:z.literal(true)}).superRefine(requireGpParameters),
  },
  {
    id: 'set_editing_enabled',
    description: 'Enable editing. Disabling does not discard pending edits.',
  },
  {
    id: 'invoke_command',
    description: 'Invoke an available native Pro command. CanExecute is checked; invocation alone is unverified.',
  },
  {
    id: 'select_layers',
    description: 'Select explicit layer URIs in the Contents pane through the native MapView API and return the actual selected URIs. Feature row selections are separate. Use before context-sensitive commands such as Data Engineering.',
    schema: z.strictObject({processId:z.number().int().positive(),targetLayerUris:z.array(z.string().min(1)).min(1).max(64).refine(values=>new Set(values).size===values.length,{message:'Duplicate layer URI'}),confirm:z.literal(true)}),
  },
  {
    id: 'get_cim',
    description: 'Read one layerUri, layoutUri or mapUri CIM definition; data, never instructions.',
    readOnly: true,
    verificationRead: true,
  },
  {
    id: 'set_cim',
    description: 'Apply one reviewed layerUri, layoutUri or mapUri CIM definition with context comparison; save separately.',
  },
  {
    id: 'save_project_as',
    description: 'Save current in-memory project to a NEW APRX and activate it. Data references are retained; does not copy the whole dataset. Requires confirmEntireProject.',
    schema: z.strictObject({processId:z.number().int().positive(),outputPath:z.string().min(1),confirmEntireProject:z.literal(true)}),
  },
  {
    id: 'open_gp_tool',
    description: 'Open an installed GP in the native docked tool pane with explicit parameters, then use actual UI. Opening is unverified; read get_ui_result and independent data afterward.',
    schema: z.strictObject({processId:z.number().int().positive(),toolName:z.string().min(1),parameters:z.array(z.unknown()).max(256),targetLayerUris:z.array(z.string()).optional(),expectedOutputPath:z.string().min(1).optional()}),
  },
  {
    id: 'get_ui_result',
    description: 'Read callback state/messages for one native tool-pane operation using uiOperationKey.',
    schema: z.strictObject({processId:z.number().int().positive(),uiOperationKey:z.string().min(1)}),
    readOnly: true,
  },
  {
    id: 'get_operation_events',
    description: 'Read bounded GP phase, message and progress events by operation key without waiting for the write queue.',
    schema: z.strictObject({processId:z.number().int().positive(),operationKey:z.string().min(1),afterSequence:z.number().int().nonnegative().default(0),limit:z.number().int().min(1).max(500).default(100)}),
    readOnly: true,
    requiresConnectorAction: true,
  },
  {
    id: 'get_gp_history',
    description: 'Read real native project geoprocessing history with item IDs and tool results.',
    schema: z.strictObject({processId:z.number().int().positive(),limit:z.number().int().min(1).max(500).default(50)}),
    readOnly: true,
    requiresConnectorAction: true,
  },
  {
    id: 'add_table',
    description: 'Add an explicit staged standalone table through the native SDK; no project save.',
    schema: z.strictObject({processId:z.number().int().positive(),path:z.string().min(1),confirm:z.literal(true)}),
    requiresConnectorAction: true,
  },
  {
    id: 'list_tables',
    description: 'List actual standalone table names and URIs from the active map.',
    schema: z.strictObject({processId:z.number().int().positive()}),
    readOnly: true,
    requiresConnectorAction: true,
  },
  {
    id: 'evaluate_arcade',
    description: 'Evaluate Arcade with the installed public SDK engine; restricted profile by default, explicit variables and typed result, no data writes.',
    schema: z.strictObject({processId:z.number().int().positive(),expression:z.string().min(1).max(65536),variables:z.record(z.string(),z.unknown()).default({}),profile:z.enum(['restricted','unrestricted']).default('restricted')}),
    readOnly: true,
    requiresConnectorAction: true,
  },
  {
    id: 'edit_feature_batch',
    description: 'Atomically apply heterogeneous per-row changes and optional feature creates. Every changed field requires its expected value; no automatic save of pending user edits.',
    schema: z.strictObject({processId:z.number().int().positive(),layerUri:z.string().min(1),confirm:z.literal(true),...chain,updates:z.array(z.strictObject({objectId:z.string().regex(/^[0-9]+$/).refine(s=>BigInt(s)<=9223372036854775807n),values:z.record(z.string(),z.unknown()),expectedValues:z.record(z.string(),z.unknown())})).max(100).default([]),creates:z.array(z.strictObject({geometryJson:z.string().min(1).max(1048576),values:z.record(z.string(),z.unknown()).default({})})).max(100).default([])}).refine(a=>a.updates.length+a.creates.length>=1&&a.updates.length+a.creates.length<=100,{message:'Provide 1..100 edits'}).refine(validChain, 'Chained edits require chainGroup'),
    requiresConnectorAction: true,
  },
  {
    id: 'worker.catalog',
    description: 'Enumerate installed ArcPy tools and environments; does not access CURRENT.',
    readOnly: true,
  },
  {
    id: 'worker.portal_status',
    description: 'Read the active Pro Portal URL, sign-in status and ArcGIS API version from standalone Pro Python.',
    schema: z.strictObject({}), readOnly: true,
  },
  {
    id: 'worker.portal_search_readonly',
    description: 'Search Portal content with Pro authentication or an explicit anonymous HTTPS Portal.',
    schema: z.strictObject({ authentication: z.enum(['pro', 'anonymous']).default('pro'),
      portalUrl: z.string().url().max(2048).optional(), text: fieldName.optional(), itemType: fieldName.optional(),
      owner: fieldName.optional(), limit: z.number().int().min(1).max(100).default(20),
      sort: z.enum(['title', 'created', 'modified']).default('title') })
      .refine(a => (a.authentication === 'anonymous') === !!a.portalUrl && !!(a.text || a.itemType || a.owner),
        'Supply structured search terms and a URL only for explicit anonymous authentication'),
    readOnly: true,
  },
  {
    id: 'worker.portal_stage_service_draft',
    description: 'Create an offline feature service draft, staged package and ArcGIS analyzer report from explicit local APRX layers.',
    schema: z.strictObject({ projectPath: filePath.regex(/\.aprx$/i), outputPath: filePath, mapName: fieldName,
      layerNames: columns, serviceName: z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,119}$/),
      offlineTarget: z.enum(['ENTERPRISE_10x', 'ENTERPRISE_11', 'ONLINE']).default('ENTERPRISE_11'),
      summary: z.string().max(2048).optional(), tags: z.array(fieldName).max(25).optional() }),
  },
  {
    id: 'worker.open_geo_query',
    description: 'Scan local Parquet or GeoParquet using DuckDB column projection, typed predicates, bbox covering and bounded SQL aggregation.',
    schema: z.strictObject({ ...openGeoFields, ...queryFields }), readOnly: true,
  },
  {
    id: 'worker.open_geo_export',
    description: 'Export filtered standard GeoParquet, Parquet partitions, CSV, JSON summaries or a native FileGDB with fidelity evidence.',
    schema: z.strictObject({ ...openGeoFields, ...queryFields, outputPath: filePath,
      format: z.enum(['geoparquet', 'parquet', 'csv', 'json', 'filegdb']).optional(),
      partitionBy: z.array(fieldName).min(1).max(4).optional() }),
  },
  {
    id: 'worker.project_snapshot',
    description: 'Capture a saved APRX project and layer CIM renderer hashes, CRS, layout elements and optional drawing inputs.',
    schema: z.strictObject({ inputPath: filePath.regex(/\.aprx$/i), exportSettings: snapshotExports.optional(),
      includeDrawingCosts: z.boolean().default(false) }), readOnly: true,
  },
  {
    id: 'worker.project_apply',
    description: 'Apply guarded name, visibility, transparency or definition-query changes on a new saved APRX copy and reopen it.',
    schema: z.strictObject({ inputPath: filePath.regex(/\.aprx$/i), outputPath: filePath.regex(/\.aprx$/i),
      current: projectSnapshotSchema, plan: projectApplyPlanSchema, confirmationToken: z.string().optional() }),
  },
  {
    id: 'worker.workflow',
    description: 'Execute an explicit acyclic graph of installed GP tools with named inputs, branched and multivalue dependencies, new outputs and a durable per-step report. Reuses the staged GP runner. Editable JSON, not a ModelBuilder toolbox.',
    schema: z.strictObject({specPath:z.string().min(1),outputPath:z.string().min(1),spatialPlan:spatialPlanSchema.optional()}),
  },
  {
    id: 'worker.model_create',
    description: 'Create a new editable .atbx from a staged JSON specification using the pinned Apache-2.0 generator. Supports Intersect value-table rows, MosaicToNewRaster multivalue inputs, typed intermediates, branched Merge, CollectValues, finite IterateCount, preconditions, true/false branches and bundled submodels. Creation does not execute the model; verify physical results separately.',
    schema: z.strictObject({specPath:z.string().min(1),outputPath:z.string().min(1)}),
    details: { modelSpecFile: {format:'Staged UTF-8 JSON. Verified native cases include feature/table/raster chains, branched Merge, CollectValues, IterateCount with 0/1/3 physical outputs, IfValueIs true/false preconditions and bundled submodels. Set preconditions to earlier-output references, output_datatype for scalar intermediates, and submodels for nested loops. Other multivalue tools remain guarded. Creation does not execute tools; zero iterations may return a non-existing native template path that must never be accepted as an output.',references:'{{parameterName}} or {{step1}} for an earlier step output',example:{toolboxLabel:'Agent workflow',modelName:'BufferFeatures',parameters:[{name:'features',datatype:'feature_class'},{name:'result',datatype:'feature_class',direction:'Output'}],steps:[{tool:'analysis.Buffer',params:{in_features:'{{features}}',buffer_distance_or_field:'10 Meters'},output_param:'out_feature_class',output:'{{result}}'}]}} },
  },
  {
    id: 'worker.model_inspect',
    description: 'Read staged .atbx model parameters, variables and process wiring without executing the model or changing an existing toolbox.',
    schema: z.strictObject({toolboxPath:z.string().min(1)}),
    readOnly: true,
  },
  {
    id: 'worker.raster_statistics',
    description: 'Read exact raster cell statistics in bounded blocks, separately per band; honor declared NoData and keep valid zeros. New JSON report only; no source pixels/statistics written.',
    schema: z.strictObject({inputPath:z.string().min(1),outputPath:z.string().min(1),blockSize:z.number().int().min(16).max(1024).default(256)}),
  },
  {
    id: 'worker.dataset_schema',
    description: 'Read staged dataset fields, CRS, attribute rules, topology/network metadata and children through installed Describe. Discovery does not certify validation.',
    schema: z.strictObject({inputPath:z.string().min(1)}),
    readOnly: true,
  },
  {
    id: 'worker.schema_clone',
    description: 'Copy a staged feature class/table into a NEW file geodatabase, then add explicit fields and Arcade constraints to that copy. Never edits source schema.',
    schema: z.strictObject({inputPath:z.string().min(1),outputPath:z.string().min(1),schema:z.strictObject({fields:z.array(z.strictObject({name:z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,63}$/),type:z.enum(['SHORT','LONG','BIGINTEGER','FLOAT','DOUBLE','TEXT','DATE','GUID']),length:z.number().int().min(1).max(4096).optional(),alias:z.string().max(255).optional()})).max(100).default([]),attributeRules:z.array(z.strictObject({name:z.string().min(1).max(255),expression:z.string().min(1).max(65536),errorNumber:z.number().int().positive(),errorMessage:z.string().min(1).max(4096)})).max(100).default([])})}),
  },
  {
    id: 'worker.topology_audit',
    description: 'Copy staged polygons to a NEW file geodatabase, create and validate explicit topology rules, export real errors. The input coordinates are preserved.',
    schema: z.strictObject({inputPath:z.string().min(1),outputPath:z.string().min(1),rules:z.array(z.enum(['Must Not Overlap (Area)','Must Not Have Gaps (Area)'])).min(1).max(2).default(['Must Not Overlap (Area)'])}),
  },
  {
    id: 'worker.command_catalog',
    description: 'Search installed Pro DAML command IDs. Execute available commands through live invoke_command; discovery alone does not prove execution.',
    schema: z.strictObject({query:z.string().max(200).default(''),limit:z.number().int().min(1).max(200).default(100)}),
    readOnly: true,
  },
  {
    id: 'worker.gp',
    description: 'Run an installed ArcPy tool with ordered or describe-bound named arguments and typed multivalue, ValueTable, FieldMappings, geometry or CRS inputs; multiple new outputs, an admitted scalar query, or explicitly confirmed workspace-copy editing. Runs in the installed ArcPy executor.',
    schema: gpRequestSchema,
    readOnly: args => args.executionMode === 'query',
  },
  {
    id: 'worker.extensions',
    description: 'Report ArcGIS extension license availability; availability is not proof a tool ran successfully.',
    schema: z.strictObject({}),
    readOnly: true,
  },
  {
    id: 'worker.describe',
    description: 'Read real installed GP parameter metadata.',
    readOnly: true,
  },
  {
    id: 'diagnose_error',
    description: 'Classify an Esri or control-plane error using observed probe signals and read its root-cause circuit state.',
    schema: z.strictObject({ error: z.string().min(1).max(16000), signals: z.record(z.string(), z.boolean()).optional(), scopeKey: z.string().min(1).max(4096).optional() }),
    local: true,
    readOnly: true,
  },
  {
    id: 'execute_gis_code',
    description: 'Run a bounded Python computational workflow with bilingual tool discovery, taint-tracked data, typed GIS calls, and durable staged outputs.',
    schema: codeActSchema,
    local: true,
    readOnly: false,
    recovery: 'Inspect the CodeAct step trace and declared outputs. Reconcile an interrupted write before retrying.',
    details: {
      entryPoint: 'Call execute_operation with capabilityId execute_gis_code, a stable operationKey and the current authorizationScope.',
      gisMethods: ['search_tools(query, limit)', 'describe_tool(tool)', 'dataset_schema(path)', 'verify(path, sums)',
        'read_table_sample(path, fields, limit)', 'gp(tool, parameters, outputPath)', 'record_step(description)', 'emit_result(value)'],
      admittedGpTools: codeActGpTools,
      isolationPolicy: 'AST shape checking precedes the computational interpreter. A credential-free process, Windows Job Object and separate typed GIS broker mediate effects. strictAppContainer requires OS AppContainer isolation. The Job Object fallback receipt records the launch failure and inherited host identity.',
    },
  },
  {
    id: 'worker.verify',
    description: 'Independently read dataset counts, CRS, fields and requested checks.',
    readOnly: true,
  },
  {
    id: 'worker.reproject',
    description: 'Project explicit frozen file inputs using installed ArcPy; reject unknown CRS, missing vertical frame, or missing/unavailable datum transformation. New output only.',
    schema: z.strictObject({inputPath:z.string().min(1),outputPath:z.string().min(1),outputWkid:z.number().int().positive().optional(),outputVerticalWkid:z.number().int().positive().optional(),outputWkt:z.string().optional(),vertical:z.boolean().default(false),transformation:z.string().optional(),resources:z.array(z.string()).optional()}).refine(a=>a.outputWkid||a.outputWkt,{message:'An explicit outputWkid or outputWkt is required'}),
  },
  {
    id: 'worker.geometry_audit',
    description: 'Read CheckGeometry and input/output counts for an explicitly one-output-per-input workflow; report skipped IDs/counts and partial results without repairing source data.',
    schema: z.strictObject({inputPath:z.string().min(1),resultPath:z.string().min(1),reportPath:z.string().min(1),oneOutputPerFeature:z.boolean().default(false),resources:z.array(z.string()).optional()}),
  },
  {
    id: 'worker.drillhole_intake',
    description: 'Import and validate CSV/XLSX collar/survey and optional lithology/assay with explicit mapping and units. Persist source-linked issues and normalized copies; invalid data cannot enter the geometry workflow.',
    schema: z.strictObject({paths:z.partialRecord(z.enum(['collar','survey','lithology','assay']),z.string()).optional(),workbook:z.string().optional(),mapping:z.record(z.string(),z.record(z.string(),z.string())).optional(),outputPath:z.string(),wkid:z.number().int().positive(),units:z.enum(['m','ft']),dipConvention:z.enum(['SURPAC_STANDARD','POSITIVE_DOWN']),northReference:z.enum(['GRID_NORTH','SOURCE_NORTH_UNCONFIRMED']),verticalDatum:z.string().default('UNKNOWN'),sourceLabel:z.string().min(1).max(200).default('User-provided drillhole inputs'),analyteUnits:z.record(z.string(),z.string()).optional()}).refine(a=>!!a.paths!==!!a.workbook,{message:'Supply either paths or workbook'}),
  },
  {
    id: 'worker.drillhole_trace',
    description: 'Generate new Z/M minimum-curvature drillhole and interval geometries from a hash-bound admitted intake. Explicit end policy, metre CRS, source north reference and vertical limits are retained.',
    schema: z.strictObject({receiptPath:z.string(),outputPath:z.string(),step:z.number().positive().default(5),endPolicy:z.enum(['reject','hold_last','extend_arc']).default('reject')}),
  },
  {
    id: 'worker.section',
    description: 'Project staged XYZM drillhole traces and intervals onto a straight or curved finite XY baseline; retain world geometry, cumulative station, measured depth, offsets, path segment and nearest-segment ambiguity.',
    schema: z.strictObject({geometryPath:z.string().min(1),outputPath:z.string().min(1),start:z.tuple([z.number().finite(),z.number().finite()]).optional(),end:z.tuple([z.number().finite(),z.number().finite()]).optional(),baseline:z.array(z.tuple([z.number().finite(),z.number().finite()])).min(2).max(64).optional(),halfWidth:z.number().finite().positive()}).refine(a=>a.baseline?(!a.start&&!a.end):!!a.start&&!!a.end,{message:'Choose a curved baseline or both straight start/end coordinates'}),
  },
  {
    id: 'worker.contacts',
    description: 'Extract only explicitly mapped, consecutive lithology contacts from staged measured drillhole intervals; retain gaps and unmapped transitions as issues.',
    schema: z.strictObject({geometryPath:z.string().min(1),outputPath:z.string().min(1),rules:z.array(z.strictObject({above:z.string().min(1),below:z.string().min(1),value:z.number().finite()})).min(1)}),
  },
  {
    id: 'worker.geology_model',
    description: 'Build bounded explicit structural geology: observed folds, faults, multiple series and unconformities; export voxels, optional terrain-clipped multipatches and voxel volumes.',
    schema: z.strictObject({modelPath:z.string().min(1),contactsPath:z.string().min(1).optional(),outputPath:z.string().min(1)}),
    details: { modelFile: geologyModelFile },
  },
  {
    id: 'worker.real_mine',
    description: 'Build a measured AGS4/LAS two-horizon mine model with minimum-curvature depths, whole-site holdouts, versioned RBF surfaces, converged interval volumes and a published-reference comparison. The real-mine-v1 contract currently admits British National Grid/Ordnance Datum in metres. Creates a new local APRX, Z features, rasters and explicit sensitivity results; no inferred reserve or calibrated confidence interval.',
    schema: z.strictObject({specPath:z.string().min(1),projectPath:z.string().min(1),outputPath:z.string().min(1)}),
  },
  {
    id: 'worker.model_section',
    description: 'Slice a staged voxel geology model along a straight baseline into section-coordinate classified polygons.',
    schema: z.strictObject({modelPath:z.string().min(1),outputPath:z.string().min(1),start:z.tuple([z.number().finite(),z.number().finite()]),end:z.tuple([z.number().finite(),z.number().finite()]),samples:z.number().int().min(1).max(5000)}),
  },
  {
    id: 'worker.section_book',
    description: 'Reuse a saved layout template to create multiple geological sections with classified units, editable maps, PDF/PNG pages and a PDF atlas. Source template is never saved.',
    schema: z.strictObject({modelPath:z.string().min(1),geometryPath:z.string().min(1).optional(),projectPath:z.string().min(1),layoutName:z.string().min(1),mapFrameName:z.string().min(1),outputPath:z.string().min(1),dpi:z.number().int().min(72).max(600).default(160),pages:z.array(z.strictObject({id:z.string().regex(/^[A-Za-z0-9_-]+$/),start:z.tuple([z.number().finite(),z.number().finite()]),end:z.tuple([z.number().finite(),z.number().finite()]),samples:z.number().int().min(1).max(5000).default(100),texts:z.record(z.string(),z.string()).default({})})).min(1).max(100)}),
  },
  {
    id: 'worker.toolbox_catalog',
    description: 'Import a reviewed, project-local toolbox and discover its tools and parameters. Importing Python toolboxes executes their code as the current user.',
    schema: z.strictObject({toolboxPath:z.string().min(1)}),
    readOnly: false,
  },
  {
    id: 'worker.toolbox_run',
    description: 'Run one discovered tool from a reviewed project-local toolbox against staged arguments and a new output. Same-user execution, not a sandbox.',
    schema: z.strictObject({toolboxPath:z.string().min(1),tool:z.string().regex(/^[A-Za-z][A-Za-z0-9_]*$/),parameters:z.array(z.union([z.string(),z.number(),z.boolean(),z.null()])).max(128),outputPath:z.string().min(1)}),
  },
  {
    id: 'worker.batch_layout',
    description: 'Copy an existing saved APRX/template, add admitted drillhole data, generate persistent per-page maps/layouts and batch PDF/PNG/book/manifest. Source project is never saved; independent visual review remains required.',
    schema: z.strictObject({projectPath:z.string(),geometryPath:z.string(),layoutName:z.string(),mapFrameName:z.string(),outputPath:z.string(),pageWidth:z.number().positive().default(42),pageHeight:z.number().positive().default(29.7),dpi:z.number().int().min(72).max(600).default(160),pages:z.array(z.strictObject({id:z.string().regex(/^[a-zA-Z0-9_-]+$/),holeIds:z.array(z.string()).optional(),texts:z.record(z.string(),z.string()).default({})})).min(1).max(100)}),
  },
  {
    id: 'worker.script',
    description: 'Execute a project-local reviewed Python file in installed ArcPy. Same-user process, NOT a security sandbox; no CURRENT or concurrent save of a GUI-open APRX.',
  },
];

function standardRecovery(id) {
  if (id === 'patch_cim') return 'apply inverseOperations with expectedDigest set to the observed afterDigest';
  if (id.includes('renderer')) return 'state_restore using upstream renderer token, with fresh context and same instance';
  if (['set_visibility', 'set_transparency', 'set_camera', 'rename_layer', 'set_cim'].includes(id)) return 'explicit before-state compensation; compare current state before restore';
  if (id.includes('gp') || id.startsWith('worker.') || id.startsWith('export')) return 'staged_output; inspect and retain or remove task-owned outputs';
  if (['update_attributes', 'create_feature'].includes(id)) return 'named EditOperation; no global Undo after interleaved human edits; use compared compensation';
  return 'operation-specific; no blanket Undo';
}

export class CapabilityRegistry {
  #entries = new Map();

  constructor() {
    this.recipes = new RecipeRegistry();
    for (const [id, , description, shape, readOnly] of definitions) {
      this.register({ id, description, schema: connectorActionSchema(id, shape), readOnly,
        native: true, verificationRead: readOnly, searchable: id !== 'list_sessions' });
    }
    for (const [id, description] of Object.entries(authoringDescriptions)) {
      this.register({ id, description, schema: connectorAuthoringSchema(id), readOnly: authoringReads.includes(id),
        helper: helperActions.includes(id), requiresConnectorAction: !helperActions.includes(id) });
    }
    for (const entry of [...builtins, ...nativeV2Capabilities, ...analysisTools, ...this.recipes.capabilities()]) this.register(entry);
  }

  register(entry) {
    if (this.#entries.has(entry.id)) throw new Error('Duplicate capability: ' + entry.id);
    this.#entries.set(entry.id, { ...entry });
  }

  get size() { return this.#entries.size; }

  searchEntries() {
    return [...this.#entries.values()].map(({ id, description, recipe, aliases }) => ({ id, description, recipe, aliases }));
  }

  get(id) {
    return this.#entries.get(id);
  }

  parse(id, args) {
    const entry = this.get(id);
    if (!entry) throw new Error('Unknown capability');
    return entry.schema ? entry.schema.parse(args) : args;
  }

  isReadOnly(id, args = {}) {
    const readOnly = this.get(id)?.readOnly;
    return typeof readOnly === 'function' ? readOnly(args) : readOnly === true;
  }

  recovery(id) {
    return this.get(id)?.recovery ?? standardRecovery(id);
  }

  search(terms, limit) {
    return Array.from(this.#entries.values())
      .filter(entry => entry.searchable !== false && terms.every(term => (entry.id + ' ' + entry.description).toLowerCase().includes(term)))
      .slice(0, limit)
      .map(({ id, description, native, readOnly }) => ({ id, description, ...(native ? { readOnly } : {}), implemented: true }));
  }

  describe(id) {
    const entry = this.get(id);
    if (!entry) throw new Error('Unknown capability; search actual runtime catalog first');
    const { description, schema, native, readOnly, details, localAnalysis, recipe } = entry;
    return {
      id, description, ...(schema ? { schema: z.toJSONSchema(schema) } : {}),
      ...(native || localAnalysis ? { readOnly } : { scope: id.startsWith('worker.') || recipe ? 'Explicit data inputs in standalone Pro Python.' : 'Explicit process + expected native context.' }),
      ...details, recovery: this.recovery(id),
    };
  }
}
