"""Independent native raster, model weights, held-borehole and GDB readback."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile
import numpy as np
import torch
import joblib
from sklearn.feature_extraction.text import TfidfVectorizer

out = Path(TASK['outputPath']); out.mkdir(parents=True, exist_ok=False)
producer = Path(TASK['producerPath']); components = Path(TASK['componentRoot'])
sys.path.insert(0, str(components/'python-ags4-component'))
from python_ags4 import AGS4
torch.set_num_threads(2)
manifest = json.loads((producer/'manifest.json').read_text(encoding='utf8'))
assert hashlib.sha256(Path(TASK['inputPath']).read_bytes()).hexdigest() == manifest['sourceSHA256']
controls = np.load(producer/'image-training/control.npz')
weights = torch.load(producer/'image-training/weights.pt', map_location='cpu', weights_only=True)
weights = {k:v.numpy() for k, v in weights.items()}
hidden = np.maximum(np.einsum('oc,chw->ohw', weights['0.weight'][:, :, 0, 0], controls['image'])
                    + weights['0.bias'][:, None, None], 0.)
scores = np.einsum('oc,chw->ohw', weights['2.weight'][:, :, 0, 0], hidden) + weights['2.bias'][:, None, None]
image_prediction = scores.argmax(0)+1; valid = controls['valid']
assert not np.any(controls['train'] & controls['holdout'])
train_rows = np.nonzero(controls['train'])[0]; held_rows = np.nonzero(controls['holdout'])[0]
assert (held_rows.min()-train_rows.max()-1)*2.5 == 60.
assert np.array_equal(image_prediction[controls['holdout']], controls['labels'][controls['holdout']])
for name in ['emd', 'dlpk']:
    raster = arcpy.Raster(str(producer/('classified-'+name+'.tif')))
    values = arcpy.RasterToNumPyArray(raster, nodata_to_value=-9999)
    assert values.shape == (96, 96) and raster.bandCount == 1
    assert raster.spatialReference.factoryCode == 26909
    assert raster.meanCellWidth == raster.meanCellHeight == 2.5
    assert [raster.extent.XMin, raster.extent.YMin, raster.extent.XMax, raster.extent.YMax] == [500000., 4000000., 500240., 4000240.]
    assert np.array_equal(values[valid], image_prediction[valid])
    assert np.all(values[~valid] == -9999), 'Native inference lost source NoData'
with zipfile.ZipFile(producer/'control.dlpk') as package:
    assert 'control.emd' in package.namelist() and 'model.pt' in package.namelist()
    for name in package.namelist():
        assert not Path(name).is_absolute() and '..' not in Path(name).parts
        assert package.read(name) == (producer/'image-model'/name).read_bytes()

tables, _ = AGS4.AGS4_to_dataframe(Path(TASK['inputPath']), rename_duplicate_headers=False)
collars = {r.LOCA_ID:r for r in tables['LOCA'].itertuples() if r.HEADING == 'DATA'}
source = [r for r in tables['GEOL'].itertuples() if r.HEADING == 'DATA']
assert len(source) == 278 and len(collars) == 18
rows = json.loads((producer/'text-training/rows.json').read_text(encoding='utf8'))
fc = str(producer/'geoai.gdb/BoreholeIntervalCollars')
names = ['RowKey', 'Hole', 'FromM', 'ToM', 'TrainFlag', 'GEOL_DESC', 'TrueCode',
         'TabCode', 'LinearCode', 'NativeCode', 'ExpectedCode', 'ExpectedScore', 'geo_ai_score', 'SHAPE@XY']
names += ['Emb'+str(i).zfill(2) for i in range(16)]
native = {r[0]:dict(zip(names, r)) for r in arcpy.da.SearchCursor(fc, names)}
assert len(native) == len(source)
spatial_reference = arcpy.Describe(fc).spatialReference
assert spatial_reference.factoryCode == 27700
coordinate_errors = []
train = []
for key, original in enumerate(source, 1):
    r = native[key]; c = collars[original.LOCA_ID]
    assert r['Hole'] == original.LOCA_ID and r['GEOL_DESC'] == original.GEOL_DESC
    assert r['TrueCode'] == original.GEOL_LEG
    assert (r['FromM'], r['ToM']) == (float(original.GEOL_TOP), float(original.GEOL_BASE))
    coordinate_error = max(abs(a-b) for a, b in zip(r['SHAPE@XY'], (float(c.LOCA_NATE), float(c.LOCA_NATN))))
    assert coordinate_error <= spatial_reference.XYResolution/2, 'Collar differs beyond native coordinate resolution'
    coordinate_errors.append(coordinate_error)
    train.append(bool(r['TrainFlag']))
train = np.array(train); texts = [r.GEOL_DESC for r in source]; truth = np.array([r.GEOL_LEG for r in source])
train_holes = {source[i].LOCA_ID for i in np.where(train)[0]}; held_holes = {source[i].LOCA_ID for i in np.where(~train)[0]}
assert not train_holes & held_holes
max_train_x = max(float(collars[h].LOCA_NATE) for h in train_holes)
min_held_x = min(float(collars[h].LOCA_NATE) for h in held_holes)
assert min_held_x > max_train_x
vocabulary = json.loads((producer/'text-training/vocabulary.json').read_text(encoding='utf8'))
vectorizer = TfidfVectorizer(ngram_range=(1, 2), max_features=768, sublinear_tf=True).fit(np.array(texts)[train])
assert vectorizer.vocabulary_ == vocabulary['vocabulary']
assert np.array_equal(vectorizer.idf_, vocabulary['idf'])
x = vectorizer.transform(texts).toarray().astype(np.float32)
weights = {k:v.numpy() for k, v in torch.load(producer/'text-training/text-weights.pt', map_location='cpu', weights_only=True).items()}
embedding = np.tanh(x @ weights['0.weight'].T + weights['0.bias'])
logits = embedding @ weights['2.weight'].T + weights['2.bias']
probability = np.exp(logits-logits.max(1, keepdims=True)); probability /= probability.sum(1, keepdims=True)
neural = np.array(vocabulary['classes'])[probability.argmax(1)]
assert [native[i]['NativeCode'] for i in range(1, 279)] == neural.tolist(), 'Native NLP differs from independent tensor inference'
stored_embedding = np.array([[native[i]['Emb'+str(j).zfill(2)] for j in range(16)] for i in range(1, 279)])
embedding_error = float(np.max(np.abs(stored_embedding-embedding)))
assert embedding_error < 2e-6
confidence_error = float(np.max(np.abs([native[i]['ExpectedScore'] for i in range(1, 279)]-probability.max(1))))
assert confidence_error < 2e-6
native_confidence_error = float(np.max(np.abs([native[i]['geo_ai_score'] for i in range(1, 279)]-probability.max(1))))
assert native_confidence_error < 2e-6, 'Native NLP confidence differs from independent tensor inference'
models = joblib.load(producer/'text-training/models.joblib')
assert models['forest'].n_jobs == 1 and models['forest'].random_state == 482
tabular = np.array([[float(r.GEOL_TOP), float(r.GEOL_BASE)-float(r.GEOL_TOP),
    float(collars[r.LOCA_ID].LOCA_GL), float(collars[r.LOCA_ID].LOCA_NATE),
    float(collars[r.LOCA_ID].LOCA_NATN)] for r in source])
assert models['forest'].predict(tabular).tolist() == [native[i]['TabCode'] for i in range(1, 279)]
linear = models['linear']; linear_scores = x @ linear.coef_.T + linear.intercept_
linear_prediction = linear.classes_[linear_scores.argmax(1)]
assert linear_prediction.tolist() == [native[i]['LinearCode'] for i in range(1, 279)]
assert sorted(train_holes) == manifest['borehole']['trainingHoles']
assert sorted(held_holes) == manifest['borehole']['holdoutHoles']
assert sorted(set(truth[~train])-set(vocabulary['classes'])) == manifest['borehole']['unseenHoldoutCodes']
native_predictions = np.array([native[i]['NativeCode'] for i in range(1, 279)])
assert float((native_predictions[~train] == truth[~train]).mean()) == manifest['borehole']['neuralHoldoutAccuracy']
with zipfile.ZipFile(producer/'BoreholeText.dlpk') as package:
    for name in package.namelist():
        assert '/' not in name and '..' not in Path(name).parts
        assert package.read(name) == (producer/'BoreholeText'/name).read_bytes()
aprx = arcpy.mp.ArcGISProject(str(producer/'geoai.aprx'))
layers = [layer for m in aprx.listMaps() for layer in m.listLayers()]
assert len(layers) == 2 and not any(layer.isBroken for layer in layers)
result = dict(status='passed', nativeRasterFormats=['EMD', 'DLPK'], rasterValidPixels=int(valid.sum()),
    rasterNoDataPixels=int((~valid).sum()), rasterSpatialGapM=60., nativeTextRows=len(native),
    trainingHoles=sorted(train_holes), heldHoles=sorted(held_holes), eastEnvelopeGapM=min_held_x-max_train_x,
    maxEmbeddingError=embedding_error, maxConfidenceError=confidence_error,
    maxNativeConfidenceError=native_confidence_error,
    maxCollarCoordinateErrorM=max(coordinate_errors), nativeXYResolutionM=spatial_reference.XYResolution,
    boreholeMetrics=manifest['borehole'], versions=manifest['versions'], processor=manifest['processor'],
    peakWorkingSetBytes=manifest['processPeakWorkingSetBytes'], elapsedSeconds=manifest['elapsedSeconds'],
    projectUnbrokenLayers=len(layers), sourceUnchanged=True,
    scope='Controlled image chain plus actual BGS lithology-code table/text/embedding deployment; no general field accuracy claim')
(out/'verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result; OUTPUTS = [str(out/'verification.json')]
