"""Record the minimal source modification against the observed pristine digest."""
import difflib,hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
relative='python_libs/LoopStructural/modelling/features/_geological_feature.py';current=(root/relative).read_bytes()
original=current.replace(b'fault_values = (',b'v = (').replace(b'np.all(fault_values > 0, axis=1), np.all(fault_values < 0, axis=1)',b'np.all(v > 0, axis=1), np.all(v < 0, axis=1)')
sha=lambda data:hashlib.sha256(data).hexdigest()
expected='cf516c6b2523d780b8cd75213c073efed2c900cba0182de6e35ad9a9ed958e4e'
if sha(original)!=expected:raise ValueError('Upstream source differs: review the patch before publication')
destination=root/'patches';destination.mkdir(exist_ok=True)
patch='LoopStructural-1.9.0-fault-gradient.patch'
(destination/patch).write_text(''.join(difflib.unified_diff(original.decode().splitlines(keepends=True),current.decode().splitlines(keepends=True),fromfile='a/'+relative,tofile='b/'+relative)),encoding='utf-8',newline='')
manifest={'dependency':'LoopStructural','version':'1.9.0','file':relative,'upstreamSha256':expected,'patchedSha256':sha(current),'patch':patch,'reason':'Keep Nx3 gradient output separate from Nx4 fault-side samples in evaluate_gradient.'}
(destination/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps(manifest))
