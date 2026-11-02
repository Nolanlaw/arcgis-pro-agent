"""CPU GeoAI training, portable raster/NLP packages and native Pro inference.

TASK: outputPath, componentRoot, inputPath (public BGS AGS), templatePath.
The small radiometric control is synthetic; BGS interval prose/codes are measured
source records. Their scores are reported separately without a field-skill claim.
"""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import time
import zipfile

os.environ['OMP_NUM_THREADS'] = '2'
os.environ['MKL_NUM_THREADS'] = '2'
out = Path(TASK['outputPath']); out.mkdir(parents=True, exist_ok=False)
components = Path(TASK['componentRoot'])
sys.path.insert(0, str(components)); sys.path.insert(0, str(components/'python-ags4-component'))
import numpy as np
import psutil
import sklearn
import torch
import transformers
from threadpoolctl import threadpool_limits
from geoai_train import image_control, borehole_models
from native_models import staged_model

started = time.perf_counter(); process = psutil.Process()
with threadpool_limits(limits=2):
    image_metrics = image_control(out/'image-training')
    rows, text_metrics = borehole_models(out/'text-training', TASK['inputPath'])
    controls = np.load(out/'image-training/control.npz')
    pixels = controls['image'].copy(); pixels[:, ~controls['valid']] = -9999.
    input_raster = out/'control.tif'
    arcpy.NumPyArrayToRaster(pixels, arcpy.Point(500000., 4000000.), 2.5, 2.5, -9999.).save(str(input_raster))
    arcpy.management.DefineProjection(str(input_raster), arcpy.SpatialReference(26909))
    model_dir = out/'image-model'; shutil.copytree(components/'raster-prf', model_dir)
    shutil.copyfile(out/'image-training/model.pt', model_dir/'model.pt')
    emd = dict(Framework='Templates', ModelConfiguration='TorchScriptClassifier', ModelFile='model.pt',
        ModelType='ImageClassification', InferenceFunction='ImageClassifier.py', ImageHeight=32,
        ImageWidth=32, ExtractBands=[0, 1, 2], ModelPadding=0, BatchSize=1,
        Classes=[dict(Value=i, Name='Control'+str(i), Color=c) for i, c in
                 [(1, [200, 60, 60]), (2, [60, 180, 60]), (3, [60, 60, 200])]])
    (model_dir/'control.emd').write_text(json.dumps(emd, indent=2), encoding='utf8')
    package = out/'control.dlpk'
    with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(model_dir.rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts:
                z.write(p, p.relative_to(model_dir).as_posix())
    arcpy.CheckOutExtension('ImageAnalyst')
    with arcpy.EnvManager(processorType='CPU', parallelProcessingFactor='0',
                          snapRaster=str(input_raster), cellSize=2.5, extent=str(input_raster)):
        for name, definition in [('emd', model_dir/'control.emd'), ('dlpk', package)]:
            with staged_model(definition, asset_root=model_dir) as native_definition:
                classified = arcpy.ia.ClassifyPixelsUsingDeepLearning(str(input_raster), str(native_definition),
                    'batch_size 1', 'PROCESS_AS_MOSAICKED_IMAGE')
                classified.save(str(out/('classified-'+name+'.tif')))

    gdb = out/'geoai.gdb'; arcpy.management.CreateFileGDB(str(out), gdb.name)
    fc = gdb/'BoreholeIntervalCollars'
    arcpy.management.CreateFeatureclass(str(gdb), fc.name, 'POINT', spatial_reference=arcpy.SpatialReference(27700))
    fields = [('RowKey', 'LONG', None), ('Hole', 'TEXT', 40), ('FromM', 'DOUBLE', None),
        ('ToM', 'DOUBLE', None), ('TrainFlag', 'SHORT', None), ('GEOL_DESC', 'TEXT', 6000),
        ('TrueCode', 'TEXT', 20), ('TabCode', 'TEXT', 20), ('LinearCode', 'TEXT', 20),
        ('ExpectedCode', 'TEXT', 20), ('ExpectedScore', 'DOUBLE', None)]
    fields += [('Emb'+str(i).zfill(2), 'DOUBLE', None) for i in range(16)]
    for name, kind, length in fields:
        arcpy.management.AddField(str(fc), name, kind, field_length=length)
    with arcpy.da.InsertCursor(str(fc), ['SHAPE@XY']+[f[0] for f in fields]) as cursor:
        for r in rows:
            cursor.insertRow([(r['x'], r['y']), r['row'], r['hole'], r['top'], r['bottom'], int(r['train']),
                r['text'], r['label'], r['tabular'], r['linear'], r['neural'], r['confidence']]+r['embedding'])

    text_dir = out/'BoreholeText'; text_dir.mkdir()
    for name in ['text-model.pt', 'vocabulary.json']:
        shutil.copyfile(out/'text-training'/name, text_dir/name)
    shutil.copyfile(components/'GeoAITextClassifier.py', text_dir/'GeoAITextClassifier.py')
    vocab = json.loads((text_dir/'vocabulary.json').read_text(encoding='utf8'))
    text_emd = dict(InferenceFunction='GeoAITextClassifier.py', ModelType='TextClassifier',
        OutputField='predicted_lithology', ModelFile='text-model.pt', Labels=vocab['classes'], Label=vocab['classes'],
        Label2Id={label:i for i, label in enumerate(vocab['classes'])}, TextColumns=['GEOL_DESC'],
        LabelColumns=['TrueCode'], IsMultilabelClassificationProblem=False, PretrainedModel='')
    (text_dir/'BoreholeText.emd').write_text(json.dumps(text_emd, indent=2), encoding='utf8')
    text_package = out/'BoreholeText.dlpk'
    with zipfile.ZipFile(text_package, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(text_dir.iterdir()): z.write(p, p.name)
    with arcpy.EnvManager(processorType='CPU'), staged_model(text_package) as native_text_package:
        arcpy.geoai.ClassifyTextUsingDeepLearning(str(fc), 'GEOL_DESC', str(native_text_package),
            'NativeCode', explain='DISABLE_SHAP', batch_size=4)

aprx = arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in list(aprx.listMaps()): aprx.deleteItem(m)
for layout in list(aprx.listLayouts()): aprx.deleteItem(layout)
for title, code, data in [('BGS interval collar observations', 27700, fc),
                          ('Radiometric inference control', 26909, out/'classified-dlpk.tif')]:
    m = aprx.createMap(title, 'MAP'); m.spatialReference = arcpy.SpatialReference(code)
    for layer in list(m.listLayers()): m.removeLayer(layer)
    m.addDataFromPath(str(data))
aprx.saveACopy(str(out/'geoai.aprx'))
memory = process.memory_info()
manifest = dict(status='native_outputs_created', image=image_metrics, borehole=text_metrics,
    versions=dict(python=sys.version, arcpy=arcpy.GetInstallInfo()['Version'], torch=torch.__version__,
        sklearn=sklearn.__version__, transformers=transformers.__version__), processor='CPU', torchThreads=torch.get_num_threads(),
    processPeakWorkingSetBytes=getattr(memory, 'peak_wset', None), elapsedSeconds=time.perf_counter()-started,
    sourceSHA256=hashlib.sha256(Path(TASK['inputPath']).read_bytes()).hexdigest(),
    inferencePackages=['control.dlpk', 'BoreholeText.dlpk'], project=str(out/'geoai.aprx'),
    geometryContract='Interval points use published collar XY, not a surveyed downhole trajectory')
(out/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
RESULT = manifest; OUTPUTS = [str(out/'manifest.json'), str(out/'geoai.aprx'), str(package), str(text_package)]
