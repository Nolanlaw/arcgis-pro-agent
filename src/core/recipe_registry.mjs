import * as z from 'zod/v4';
import drillhole from '../../recipes/drillhole-section-atlas.recipe.json' with { type: 'json' };
import stac from '../../recipes/stac-imagery-thematic.recipe.json' with { type: 'json' };
import postgis from '../../recipes/postgis-query-cartography.recipe.json' with { type: 'json' };

const text = z.string().trim().min(1).max(4096);
const names = z.array(text).min(1).max(32);
const path = z.string().min(1).max(4096);
const point = z.tuple([z.number(), z.number()]);
const slug = z.string().regex(/^[a-z][a-z0-9-]{0,79}$/);
const stage = z.string().regex(/^[a-z][a-z0-9_]{0,63}$/);
const sqlName = z.string().regex(/^[a-z_][a-z0-9_]{0,62}$/);
const wkid = z.number().int().positive();
const permission = z.enum(['read_staged_inputs', 'write_new_local_outputs', 'read_public_stac_asset', 'read_postgis_relation']);
const layout = {
  projectPath: path.regex(/\.aprx$/i), layoutName: text, mapFrameName: text, titleElement: text,
  coordinateElement: text, dpi: z.number().int().min(72).max(600).default(300),
};
export const drillholeRecipeIntakeSchema = z.strictObject({
  paths: z.partialRecord(z.enum(['collar', 'survey', 'lithology', 'assay']), path).optional(),
  workbook: path.optional(), mapping: z.record(z.string(), z.record(z.string(), z.string())).optional(),
  wkid, units: z.literal('m'), dipConvention: z.literal('SURPAC_STANDARD'),
  northReference: z.enum(['GRID_NORTH', 'SOURCE_NORTH_UNCONFIRMED']), verticalDatum: z.string().default('UNKNOWN'),
  sourceLabel: z.string().min(1).max(200).default('User-provided drillhole inputs'),
  analyteUnits: z.record(z.string(), z.string()).optional(),
}).refine(input => input.paths ? !input.workbook && !!input.paths.collar && !!input.paths.survey : !!input.workbook,
  'Provide a workbook or the collar and survey paths');

const drillholeParameters = z.strictObject({
  outputPath: path, ...layout, intake: drillholeRecipeIntakeSchema,
  trace: z.strictObject({ step: z.number().positive().default(5),
    endPolicy: z.enum(['reject', 'hold_last', 'extend_arc']).default('reject') }).default({ step: 5, endPolicy: 'reject' }),
  pages: z.array(z.strictObject({ id: z.string().regex(/^[a-zA-Z0-9_-]{1,48}$/), title: text,
    start: point, end: point, halfWidth: z.number().positive() })).min(1).max(50),
}).refine(({ pages }) => new Set(pages.map(page => page.id.toLowerCase())).size === pages.length &&
  pages.every(({ start, end }) => Math.hypot(end[0] - start[0], end[1] - start[1]) >= 1e-6),
  'Section pages need distinct IDs and finite, nonzero baselines');

const stacParameters = z.strictObject({
  outputPath: path, ...layout, title: text,
  stacItemPath: path.regex(/\.json$/i), assetKey: text,
  asset: z.discriminatedUnion('mode', [
    z.strictObject({ mode: z.literal('frozen_local'), path: path.regex(/\.tiff?$/i) }),
    z.strictObject({ mode: z.literal('public_https'), maxBytes: z.number().int().min(1024).max(512 * 1024 ** 2) }),
  ]),
  rftPath: path.regex(/\.rft\.(xml|json)$/i),
  expectedWkid: wkid, symbologyPath: path.regex(/\.lyrx$/i).optional(),
});

const commonSource = {
  idFields: z.array(sqlName).min(1).max(5), wkid, expectedCount: z.number().int().positive().optional(),
};
const postgisParameters = z.strictObject({
  outputPath: path, ...layout, title: text, symbologyPath: path.regex(/\.lyrx$/i).optional(),
  source: z.discriminatedUnion('mode', [
    z.strictObject({ ...commonSource, mode: z.literal('postgis'), connectionPath: path.regex(/\.sde$/i),
      readOnlyConnection: z.literal(true), schema: sqlName, relation: sqlName,
      columns: z.array(sqlName).min(1).max(128), geometryColumn: sqlName,
      shapeType: z.enum(['POINT', 'MULTIPOINT', 'POLYLINE', 'POLYGON']), hasZ: z.boolean().default(false),
      filters: z.array(z.strictObject({ column: sqlName,
        value: z.union([z.string().max(2048), z.number(), z.boolean(), z.null()]) })).max(30).default([]) }),
    z.strictObject({ ...commonSource, mode: z.literal('frozen_features'), path, sourceDescription: text }),
  ]),
}).refine(({ source }) => new Set(source.idFields).size === source.idFields.length &&
  (source.mode !== 'postgis' || (new Set(source.columns).size === source.columns.length &&
    source.columns.includes(source.geometryColumn) && source.idFields.every(field => source.columns.includes(field) &&
    field !== source.geometryColumn) && source.filters.every(filter => source.columns.includes(filter.column) &&
    filter.column !== source.geometryColumn))), 'Select distinct columns with the specified geometry and stable ID fields');

export const recipeManifestSchema = z.strictObject({
  id: slug, version: z.string().regex(/^[1-9]\d*\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/u),
  title: text, summary: text, aliases: names, inputContract: slug,
  licenses: z.strictObject({ pro: z.literal('Basic'), extensions: z.array(text).max(10) }),
  permissions: z.array(permission).min(2).max(4),
  steps: z.array(stage).min(2).max(10),
  outputs: z.array(z.strictObject({ path: text, type: z.enum(['aprx', 'pdf', 'report', 'raster', 'feature_class']) })).min(2).max(20),
  rollback: z.strictObject({ sourceWrites: z.literal(false), onFailure: z.literal('retain_new_outputs'),
    cleanup: z.literal('inspect_then_remove_run_directory') }),
  verification: z.strictObject({ independent: z.literal(true), verifier: stage }),
  deterministicTests: z.array(z.strictObject({
    file: z.literal('tests/project-diff-recipes-domain.test.mjs'), case: text,
  })).min(1).max(10),
});

const basePermissions = ['read_staged_inputs', 'write_new_local_outputs'];
const contracts = {
  'drillhole-section-atlas': {
    schema: drillholeParameters, permissions: basePermissions,
    steps: ['drillhole_intake', 'drillhole_trace', 'project_sections', 'export_atlas'],
    verifier: 'verify_drillhole_atlas', fixture: 'drillhole recipe compiles and declares an independently checkable atlas',
    files: { 'atlas.aprx': 'aprx', 'atlas.pdf': 'pdf', 'atlas.json': 'report', 'trace/geometry.json': 'report' },
  },
  'stac-imagery-thematic': {
    schema: stacParameters, permissions: [...basePermissions, 'read_public_stac_asset'],
    extensions: ['ImageAnalyst'],
    steps: ['freeze_stac_asset', 'apply_rft', 'profile_raster', 'export_atlas'],
    verifier: 'verify_stac_imagery', fixture: 'STAC recipe binds a frozen asset, RFT, raster statistics and editable map',
    files: { 'thematic.tif': 'raster', 'raster-statistics.json': 'report', 'atlas.aprx': 'aprx', 'atlas.pdf': 'pdf', 'atlas.json': 'report' },
  },
  'postgis-query-cartography': {
    schema: postgisParameters, permissions: [...basePermissions, 'read_postgis_relation'],
    steps: ['freeze_readonly_query', 'export_atlas'],
    verifier: 'verify_postgis_cartography', fixture: 'PostGIS recipe freezes a typed read-only query and verifies its declared artifacts',
    files: { 'query.gdb/features': 'feature_class', 'query.json': 'report', 'atlas.aprx': 'aprx', 'atlas.pdf': 'pdf', 'atlas.json': 'report' },
  },
};

export function validateRecipePromotion(recipe) {
  const parsed = recipeManifestSchema.safeParse(recipe);
  if (!parsed.success) return { passed: false, errors: parsed.error.issues.map(issue => issue.path.join('.') + ' ' + issue.message) };
  const entry = parsed.data, contract = Object.hasOwn(contracts, entry.id) && contracts[entry.id];
  if (!contract) return { passed: false, errors: ['Recipe requires a registered parameter, execution and verification contract'] };
  const errors = [];
  if (entry.inputContract !== entry.id || entry.version.split('.')[0] !== '1') errors.push('Unknown input contract version');
  if ([...entry.licenses.extensions].sort().join(',') !== [...(contract.extensions ?? [])].sort().join(',') ||
      [...entry.permissions].sort().join(',') !== [...contract.permissions].sort().join(',')) {
    errors.push('License and permission declarations must match the registered execution contract');
  }
  if (entry.steps.join(',') !== contract.steps.join(',')) errors.push('Recipe steps do not match the registered executor');
  if (entry.verification.verifier !== contract.verifier || entry.steps.includes(entry.verification.verifier)) {
    errors.push('Recipe requires its own registered post-run verifier');
  }
  if (!entry.deterministicTests.some(test => test.case === contract.fixture)) errors.push('Recipe requires its registered deterministic regression case');
  if (entry.outputs.length !== Object.keys(contract.files).length ||
      new Set(entry.outputs.map(output => output.path)).size !== entry.outputs.length ||
      entry.outputs.some(output => !Object.hasOwn(contract.files, output.path) || output.type !== contract.files[output.path])) {
    errors.push('Recipe output declarations do not match the verifier artifact contract');
  }
  return { passed: errors.length === 0, errors };
}

export class RecipeRegistry {
  #recipes = new Map();

  constructor(recipes = [drillhole, stac, postgis]) {
    for (const recipe of recipes) {
      const gate = validateRecipePromotion(recipe);
      if (!gate.passed) throw Error('Recipe promotion rejected: ' + gate.errors.join('; '));
      if (this.#recipes.has(recipe.id)) throw Error('Duplicate recipe: ' + recipe.id);
      this.#recipes.set(recipe.id, recipeManifestSchema.parse(recipe));
    }
  }

  capabilities() {
    return Array.from(this.#recipes.values(), recipe => ({
      id: 'recipe.' + recipe.id, description: recipe.summary, local: true,
      recipe: recipe.id, aliases: [recipe.title, ...recipe.aliases], schema: contracts[recipe.id].schema,
      details: { recipe: structuredClone(recipe),
        entryPoint: 'Pass this recipe capability ID to execute_operation with a stable key and explicit parameters.' },
      recovery: 'Inspect the staged recipe directory and independent verifier receipt. Reconcile an interrupted run using the existing operation key.',
    }));
  }

  plan(id, arguments_) {
    const recipe = this.#recipes.get(id);
    if (!recipe) throw Error('Unknown promoted recipe');
    const parameters = contracts[id].schema.parse(arguments_);
    const { projectPath, symbologyPath, intake, asset, stacItemPath, rftPath, source } = parameters;
    const inputPaths = [projectPath, symbologyPath, stacItemPath, rftPath,
      asset?.mode === 'frozen_local' && asset.path,
      ...(intake?.workbook ? [intake.workbook] : Object.values(intake?.paths ?? {})),
      source?.mode === 'frozen_features' && source.path].filter(Boolean);
    return { recipeId: id, version: recipe.version, parameters, steps: recipe.steps, licenses: recipe.licenses,
      outputs: recipe.outputs, verifier: recipe.verification.verifier, inputPaths,
      ...(source?.mode === 'postgis' && { connectionPath: source.connectionPath }) };
  }
}
