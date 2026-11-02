"""Public ArcPy workflows. Mutations produce a new staged copy, never save inputs."""
import json
import math
from pathlib import Path
import re


def new_output(root, value):
    root, output = Path(root).resolve(), Path(value).resolve()
    if output == root or not output.is_relative_to(root) or output.exists():
        raise ValueError('Output must be a new path inside the task project')
    return output


def staged_input(root, value):
    value = Path(value).resolve()
    if not value.is_relative_to(Path(root).resolve()):
        raise ValueError('Stage inputs inside this task project')
    return str(value)


def checked_environment(root, values=None):
    values = dict(values or {})
    allowed = {'cellSize', 'snapRaster', 'mask', 'parallelProcessingFactor',
               'outputCoordinateSystem', 'resamplingMethod', 'compression', 'processorType'}
    if set(values) - allowed:
        raise ValueError('Unsupported environment; workspace and overwriteOutput are managed by the job')
    if 'processorType' in values and values['processorType'] not in ('CPU', 'GPU'):
        raise ValueError('processorType must be CPU or GPU')
    for key in ('snapRaster', 'mask'):
        if key in values:
            values[key] = staged_input(root, values[key])
    if 'cellSize' in values:
        size = values['cellSize']
        if isinstance(size, bool) or not (isinstance(size, (int, float)) and math.isfinite(size) and size > 0 or size in ('MAXOF', 'MINOF')):
            raise ValueError('cellSize must be positive or MAXOF/MINOF')
    if 'parallelProcessingFactor' in values:
        factor = str(values['parallelProcessingFactor'])
        if not re.fullmatch(r'(?:100|[1-9]?[0-9])%|[0-9]+', factor):
            raise ValueError('parallelProcessingFactor must be a nonnegative core count or 0..100%')
    if 'outputCoordinateSystem' in values:
        wkid = values['outputCoordinateSystem']
        if isinstance(wkid, bool) or not isinstance(wkid, int) or wkid <= 0:
            raise ValueError('outputCoordinateSystem requires an explicit positive WKID')
    if 'resamplingMethod' in values and values['resamplingMethod'] not in ('NEAREST', 'BILINEAR', 'CUBIC', 'MAJORITY'):
        raise ValueError('Unknown resampling method')
    if 'compression' in values and values['compression'] not in ('NONE', 'LZ77', 'LZW', 'DEFLATE'):
        raise ValueError('Use an explicit lossless compression method')
    return values


class Moments:
    """Merge block population moments without subtracting two large squared sums."""
    def __init__(self):
        self.n = self.missing = 0
        self.mean = self.m2 = 0.0
        self.low = self.high = None

    def add(self, values, nodata=None):
        good = []
        for value in values:
            x = float(value)
            if not math.isfinite(x) or nodata is not None and x == nodata:
                self.missing += 1
            else:
                good.append(x)
        if not good:
            return
        n = len(good)
        origin = good[0]
        mean = origin + math.fsum(x - origin for x in good) / n
        m2 = math.fsum((x - mean) ** 2 for x in good)
        total, delta = self.n + n, mean - self.mean
        self.m2 += m2 + delta * delta * self.n * n / total
        self.mean += delta * n / total
        self.n = total
        self.low = min(good) if self.low is None else min(self.low, min(good))
        self.high = max(good) if self.high is None else max(self.high, max(good))

    def result(self):
        return {'validCount': self.n, 'noDataCount': self.missing, 'minimum': self.low,
                'maximum': self.high, 'mean': self.mean if self.n else None,
                'populationStdDev': math.sqrt(max(0, self.m2 / self.n)) if self.n else None}


def raster_statistics(arcpy, root, request):
    source = staged_input(root, request['inputPath'])
    output = new_output(root, request['outputPath'])
    size = request.get('blockSize', 256)
    if isinstance(size, bool) or not isinstance(size, int) or not 16 <= size <= 1024:
        raise ValueError('blockSize must be 16..1024 cells')
    raster = arcpy.Raster(source)
    if raster.isMultidimensional:
        raise ValueError('Select one multidimensional raster slice explicitly before statistics')
    # getRasterBands() aborts the local Pro 3.7 Python process for this single-band
    # TIFF. Read the existing dataset directly and use Describe's actual child
    # catalog paths for multiband rasters instead of manufacturing band names.
    bands = [raster] if raster.bandCount == 1 else [arcpy.Raster(c.catalogPath)
        for c in arcpy.Describe(source).children if c.dataType == 'RasterBand']
    if len(bands) != raster.bandCount:
        raise ValueError('Cannot resolve all raster bands from dataset metadata')
    stats, reads = [], 0
    for index, band in enumerate(bands):
        moments = Moments()
        nodata = band.noDataValue
        for row in range(0, raster.height, size):
            for col in range(0, raster.width, size):
                rows, cols = min(size, raster.height - row), min(size, raster.width - col)
                corner = arcpy.Point(raster.extent.XMin + col * raster.meanCellWidth,
                                     raster.extent.YMin + row * raster.meanCellHeight)
                block = arcpy.RasterToNumPyArray(band, corner, cols, rows)
                moments.add(block.ravel(), nodata)
                reads += 1
        stats.append({'band': index + 1, 'declaredNoData': nodata, **moments.result()})
    value = {'inputPath': source, 'width': raster.width, 'height': raster.height,
             'bandCount': len(bands), 'wkid': raster.spatialReference.factoryCode,
             'blockSize': size, 'blockReads': reads, 'bands': stats,
             'note': 'Exact cell population statistics. Declared NoData and non-finite values excluded; zero remains valid. No source statistics or pixels written.'}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
    return {**value, 'outputs': [str(output)], 'verification_status': 'unverified'}


def inspect_dataset(arcpy, root, request):
    source = staged_input(root, request['inputPath'])
    desc = arcpy.Describe(source)
    result = {'path': source, 'dataType': desc.dataType}
    for key in ('name', 'shapeType', 'hasZ', 'hasM', 'isVersioned', 'hasGlobalID',
                'featureClassNames', 'clusterTolerance', 'networkType', 'schemaGeneration'):
        if hasattr(desc, key):
            value = getattr(desc, key)
            if isinstance(value, (str, int, float, bool, list, tuple)):
                result[key] = value
    if hasattr(desc, 'spatialReference'):
        sr = desc.spatialReference
        result['spatialReference'] = {'name': sr.name, 'wkid': sr.factoryCode, 'wkt': sr.exportToString()}
    if hasattr(desc, 'fields'):
        result['fields'] = [{'name': f.name, 'type': f.type, 'length': f.length,
                             'nullable': f.isNullable, 'domain': f.domain} for f in desc.fields]
        result['count'] = int(arcpy.management.GetCount(source)[0])
    result['attributeRules'] = []
    for rule in getattr(desc, 'attributeRules', []):
        properties = {}
        for key in ('name', 'type', 'fieldName', 'scriptExpression', 'isEnabled', 'batch',
                    'triggeringEvents', 'errorNumber', 'errorMessage', 'referencesExternalService'):
            try:
                properties[key] = getattr(rule, key)
            except (AttributeError, RuntimeError):
                pass
        result['attributeRules'].append(properties)
    result['children'] = [{'name': c.name, 'dataType': c.dataType,
                           'path': c.catalogPath} for c in getattr(desc, 'children', [])]
    result['note'] = 'Read-only schema discovery. Presence of a topology, rule or network is not proof it is validated or solved.'
    return result


def validate_schema(spec):
    allowed = {'fields', 'attributeRules'}
    if set(spec) - allowed:
        raise ValueError('Unknown schema key')
    fields, rules = spec.get('fields', []), spec.get('attributeRules', [])
    if not isinstance(fields, list) or not isinstance(rules, list) or len(fields) > 100 or len(rules) > 100:
        raise ValueError('At most 100 explicit fields and attribute rules')
    names = set()
    for field in fields:
        name = field.get('name', '')
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', name) or name.lower() in names:
            raise ValueError('Fields require unique valid names')
        names.add(name.lower())
        if field.get('type') not in ('SHORT', 'LONG', 'BIGINTEGER', 'FLOAT', 'DOUBLE', 'TEXT', 'DATE', 'GUID'):
            raise ValueError('Unsupported field type')
        if field.get('type') == 'TEXT' and not 1 <= field.get('length', 255) <= 4096:
            raise ValueError('TEXT length must be 1..4096')
        if set(field) - {'name', 'type', 'length', 'alias'}:
            raise ValueError('Unknown field key')
    names.clear()
    for rule in rules:
        if not rule.get('name') or rule['name'] in names or not rule.get('expression') or not rule.get('errorMessage'):
            raise ValueError('Each constraint requires a unique name, expression, errorNumber and errorMessage')
        if not isinstance(rule.get('errorNumber'), int) or rule['errorNumber'] <= 0:
            raise ValueError('Constraint requires a positive errorNumber')
        if set(rule) - {'name', 'expression', 'errorNumber', 'errorMessage'}:
            raise ValueError('Unknown constraint key')
        names.add(rule['name'])
    return {'fields': fields, 'attributeRules': rules}


def schema_clone(arcpy, root, request):
    spec = validate_schema(request.get('schema', {}))
    source = staged_input(root, request['inputPath'])
    output = new_output(root, request['outputPath'])
    if output.suffix.lower() != '.gdb':
        raise ValueError('schema_clone output must be a new file geodatabase')
    desc = arcpy.Describe(source)
    if desc.dataType not in ('FeatureClass', 'ShapeFile', 'Table'):
        raise ValueError('Use a feature class or table as schema clone input')
    old_names = {f.name.lower() for f in desc.fields}
    if any(f['name'].lower() in old_names for f in spec['fields']):
        raise ValueError('Added fields already exist in input')
    output.parent.mkdir(parents=True, exist_ok=True)
    arcpy.management.CreateFileGDB(str(output.parent), output.name)
    target = str(output / 'features')
    if hasattr(desc, 'shapeType'):
        arcpy.management.CopyFeatures(source, target)
    else:
        arcpy.management.CopyRows(source, target)
    for f in spec['fields']:
        arcpy.management.AddField(target, f['name'], f['type'], field_length=f.get('length', 255), field_alias=f.get('alias', f['name']))
    if spec['attributeRules']:
        if not arcpy.Describe(target).hasGlobalID:
            arcpy.management.AddGlobalIDs(target)
        for rule in spec['attributeRules']:
            arcpy.management.AddAttributeRule(target, rule['name'], 'CONSTRAINT', rule['expression'],
                triggering_events='INSERT;UPDATE', error_number=rule['errorNumber'], error_message=rule['errorMessage'])
    return {'outputs': [str(output), target], 'schema': inspect_dataset(arcpy, root, {'inputPath': target}),
            'verification_status': 'unverified', 'note': 'Only the new copy was changed. Constraints apply to future inserts/updates; existing rows are not retroactively certified.'}


def topology_audit(arcpy, root, request):
    source = staged_input(root, request['inputPath'])
    output = new_output(root, request['outputPath'])
    rules = request.get('rules', ['Must Not Overlap (Area)'])
    if not rules or len(rules) != len(set(rules)) or set(rules) - {'Must Not Overlap (Area)', 'Must Not Have Gaps (Area)'}:
        raise ValueError('Specify distinct supported polygon topology rules')
    desc = arcpy.Describe(source)
    if desc.shapeType != 'Polygon' or not desc.spatialReference.factoryCode:
        raise ValueError('Topology audit requires polygons with a known CRS')
    if output.suffix.lower() != '.gdb':
        raise ValueError('Topology audit output must be a new file geodatabase')
    output.parent.mkdir(parents=True, exist_ok=True)
    arcpy.management.CreateFileGDB(str(output.parent), output.name)
    dataset = str(output / 'audit')
    arcpy.management.CreateFeatureDataset(str(output), 'audit', desc.spatialReference)
    features, topology = dataset + '/features', dataset + '/topology'
    arcpy.management.CopyFeatures(source, features)
    arcpy.management.CreateTopology(dataset, 'topology')
    arcpy.management.AddFeatureClassToTopology(topology, features, 1, 1)
    for rule in rules:
        arcpy.management.AddRuleToTopology(topology, rule, features)
    arcpy.management.ValidateTopology(topology, 'Full_Extent')
    arcpy.management.ExportTopologyErrors(topology, str(output), 'errors')
    errors = []
    for kind in ('point', 'line', 'poly'):
        p = str(output / ('errors_' + kind))
        if arcpy.Exists(p):
            errors.append({'path': p, 'count': int(arcpy.management.GetCount(p)[0])})
    return {'outputs': [str(output)], 'topology': topology, 'rules': rules, 'errors': errors,
            'verification_status': 'unverified', 'note': 'Validation can snap copied coordinates within topology tolerance. The source dataset was not modified. Errors are findings, not execution failures.'}
