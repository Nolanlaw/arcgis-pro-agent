"""CPU TorchScript adapter for Esri's unmodified raster-function template."""
import numpy as np
import torch
from Templates.TemplateBaseClassifier import TemplateBaseClassifier


class ChildImageClassifier(TemplateBaseClassifier):
    def load_model(self, model_path):
        torch.set_num_threads(2)
        with open(model_path, 'rb') as stream:
            self.model = torch.jit.load(stream, map_location='cpu').eval()

    def getParameterInfo(self, required_parameters):
        return required_parameters

    def inference(self, batch, **scalars):
        with torch.inference_mode():
            logits = self.model(torch.from_numpy(np.asarray(batch, dtype=np.float32)))
            return (logits.argmax(dim=1, keepdim=True) + 1).numpy().astype(np.int32)
