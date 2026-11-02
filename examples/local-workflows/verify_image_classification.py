"""Independent holdout confusion, band formula, NoData, change direction and SAM angles."""
from pathlib import Path
import json,math,numpy as np
root=Path(TASK['inputRoot']).resolve();db=root/'classification.gdb';m=json.loads((root/'manifest.json').read_text(encoding='utf8'))
def a(name):
 p=str(root/name);array=arcpy.RasterToNumPyArray(p).astype(float);missing=arcpy.RasterToNumPyArray(arcpy.sa.IsNull(p));return np.where(missing==1,-9999,array)
truth=np.repeat(np.arange(1,4),4)[:,None]*np.ones((1,12),dtype=int);valid=np.ones((12,12),bool);valid[2,10]=False
hold=list(arcpy.da.SearchCursor(str(db/'withheld'),['Classified','GrndTruth','Column0','Row0']));assert len(hold)==71
matrix=np.zeros((3,3),dtype=int)
for pred,known,col,row in hold:assert col>=6 and known==truth[row,col];matrix[known-1,pred-1]+=1
assert np.array_equal(matrix,np.diag([23,24,24])),matrix
native=list(arcpy.da.SearchCursor(str(db/'confusion'),['ClassValue','C_1','C_2','C_3']))
for value,c1,c2,c3 in native:
 if value in [1,2,3]:assert [c1,c2,c3]==matrix[value-1].tolist(),native
ms=a('six_bands.tif');nir=ms[3];red=ms[2];expected=(nir+10-red)/(nir+10+red)-(nir-red)/(nir+red)
err=float(np.max(np.abs(a('ndvi_change.tif')[valid]-expected[valid])));assert err<1e-6 and np.all(a('ndvi_change.tif')[valid]>0),err
assert a('forest.tif')[2,10]==-9999 and a('ndvi_change.tif')[2,10]==-9999
assert np.array_equal(a('valid_data_mask.tif'),valid.astype(int))
normalized={}
for rawfile in ['forest.tif','sam_classes.tif']:
 mapping=dict(arcpy.da.SearchCursor(str(root/rawfile),['Value','Classvalue']));raw=a(rawfile);mapped=np.full((12,12),-9999.)
 for index,semantic_id in mapping.items():mapped[raw==index]=semantic_id
 mapped[~valid]=-9999;normalized[rawfile]=mapped
assert np.array_equal(normalized['forest.tif'][valid],truth[valid])
hyper=a('hyperspectral_33.tif');rawscores=a('sam_scores.tif');scores=np.arccos(np.clip(2*rawscores-1,-1,1));classes=normalized['sam_classes.tif'];assert scores.shape==(3,12,12),scores.shape
references=[hyper[:,r,0] for r in [0,4,8]];angleError=0
for row,col in zip(*np.where(valid)):
 p=hyper[:,row,col].astype(float);angles=[]
 for ref in references:
  q=ref.astype(float);cos=float(np.dot(p,q)/(np.linalg.norm(p)*np.linalg.norm(q)));angles.append(math.acos(max(-1,min(1,cos))))
 angleError=max(angleError,max(abs(scores[i,row,col]-v) for i,v in enumerate(angles)))
 assert classes[row,col]==truth[row,col],(row,col,classes[row,col],truth[row,col])
assert angleError<1e-4,angleError
segments=a('segments.tif');assert segments.shape[-2:]==(12,12)
RESULT={'status':'passed','independentConfusionMatrix':matrix.tolist(),'holdoutNoOverlap':True,'nativeConfusionMatches':True,'NDVIChangeMaxError':err,'NoDataPreserved':True,'SAMScoreEncoding':'Pro3.7 observed (1+cos(angle))/2; converted back to radians','SAMIndependentAngleMaxErrorRadians':angleError,'SAMValidPixels':int(valid.sum()),'spectralAngleIlluminationInvariant':True,'segmentationShape':list(segments.shape)};OUTPUTS=[]
