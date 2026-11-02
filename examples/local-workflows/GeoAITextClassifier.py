"""Local supervised text model via Esri's documented custom NLP interface."""
from pathlib import Path
import json
import numpy as np
import torch
from sklearn.feature_extraction.text import TfidfVectorizer
from arcgis.features import FeatureSet


class GeoAITextClassifier:
    def __init__(self, **kwargs):
        self.name = 'Borehole lithology code classifier'
        self.description = 'Local TF-IDF, supervised 16-dimensional embeddings and CPU TorchScript.'

    def initialize(self, **kwargs):
        root = Path(kwargs['model']).parent
        info = json.loads(Path(kwargs['model']).read_text(encoding='utf8'))
        vocabulary = json.loads((root/'vocabulary.json').read_text(encoding='utf8'))
        self.classes = vocabulary['classes']; self.output = info['OutputField']
        self.vectorizer = TfidfVectorizer(vocabulary=vocabulary['vocabulary'],
            ngram_range=tuple(vocabulary['ngramRange']), sublinear_tf=vocabulary['sublinearTf'])
        self.vectorizer.idf_ = np.asarray(vocabulary['idf'])
        torch.set_num_threads(2)
        with (root/info['ModelFile']).open('rb') as stream:
            self.model = torch.jit.load(stream, map_location='cpu').eval()

    def getParameterInfo(self):
        return []

    def getConfiguration(self, **kwargs):
        return dict(batch_size=int(kwargs.get('batch_size', 4)))

    def predict(self, feature_set, **kwargs):
        data = feature_set.to_dict()
        field = kwargs['input_field']
        texts = [f['attributes'][field] for f in data['features']]
        x = self.vectorizer.transform(texts).toarray().astype(np.float32)
        with torch.inference_mode():
            probability = self.model(torch.from_numpy(x)).softmax(1).numpy()
        fields = {f['name'] for f in data['fields']}
        for name, kind in [(self.output, 'esriFieldTypeString'), ('GeoAIScore', 'esriFieldTypeDouble')]:
            if name not in fields:
                data['fields'].append(dict(name=name, alias=name, type=kind, length=40))
        for feature, p in zip(data['features'], probability):
            feature['attributes'][self.output] = self.classes[int(p.argmax())]
            feature['attributes']['GeoAIScore'] = float(p.max())
        return FeatureSet.from_dict(data)
