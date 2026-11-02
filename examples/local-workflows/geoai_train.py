"""Small reproducible CPU controls; reported scores describe these inputs only."""
from pathlib import Path
import io
import json
import time
import numpy as np
import torch
from torch import nn


def deterministic(seed):
    torch.manual_seed(seed)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)


def save_script(model, example, path):
    # TorchScript's native Windows filename API rejects some Unicode paths.
    # Its documented file-object interface keeps the actual file IO in Python.
    buffer = io.BytesIO()
    torch.jit.save(torch.jit.trace(model, example), buffer)
    Path(path).write_bytes(buffer.getvalue())


def fit_image(image, labels, mask):
    deterministic(481)
    model = nn.Sequential(nn.Conv2d(3, 12, 1), nn.ReLU(), nn.Conv2d(12, 3, 1))
    optimizer = torch.optim.Adam(model.parameters(), lr=.025)
    x = torch.from_numpy(image[None]); y = torch.from_numpy(labels.astype(np.int64)-1)
    selected = torch.from_numpy(mask)
    for _ in range(160):
        optimizer.zero_grad()
        loss = nn.functional.cross_entropy(model(x)[0, :, selected].T, y[selected])
        loss.backward(); optimizer.step()
    return model.eval()


def image_control(out):
    out = Path(out); out.mkdir()
    start = time.perf_counter()
    yy, xx = np.indices((96, 96)); labels = (xx//32+1).astype(np.uint8)
    rng = np.random.default_rng(481)
    image = (np.eye(3, dtype=np.float32)[labels-1].transpose(2, 0, 1) * .8 + .1
             + rng.normal(0, .035, (3, 96, 96))).astype(np.float32)
    valid = (xx > 0) & (xx < 95) & (yy > 0) & (yy < 95)
    train = valid & (yy <= 40); holdout = valid & (yy >= 65)
    assert not np.any(train & holdout)
    model = fit_image(image, labels, train); repeated = fit_image(image, labels, train)
    assert all(torch.equal(v, repeated.state_dict()[k]) for k, v in model.state_dict().items())
    with torch.inference_mode():
        predicted = (model(torch.from_numpy(image[None]))[0].argmax(0)+1).numpy()
    assert np.array_equal(predicted[holdout], labels[holdout]), 'Controlled spatial holdout failed'
    torch.save(model.state_dict(), out/'weights.pt')
    save_script(model, torch.zeros(1, 3, 32, 32), out/'model.pt')
    np.savez_compressed(out/'control.npz', image=image, labels=labels, valid=valid, train=train, holdout=holdout)
    metrics = dict(seed=481, trainingPixels=int(train.sum()), holdoutPixels=int(holdout.sum()),
        spatialGapM=60., holdoutAccuracy=float((predicted[holdout] == labels[holdout]).mean()),
        repeatedParametersEqual=True, cpuThreads=2, elapsedSeconds=time.perf_counter()-start,
        scope='Analytic three-class radiometric control; no field predictive accuracy claim')
    (out/'training.json').write_text(json.dumps(metrics, indent=2), encoding='utf8')
    return metrics


def read_bgs_intervals(ags_path):
    from python_ags4 import AGS4
    tables, _ = AGS4.AGS4_to_dataframe(Path(ags_path), rename_duplicate_headers=False)
    loca = tables['LOCA']; geol = tables['GEOL']
    collars = {r['LOCA_ID']: r for r in loca[loca.HEADING == 'DATA'].to_dict('records')}
    rows = []
    for r in geol[geol.HEADING == 'DATA'].to_dict('records'):
        c = collars[r['LOCA_ID']]; top = float(r['GEOL_TOP']); bottom = float(r['GEOL_BASE'])
        assert bottom > top and r['GEOL_DESC'].strip() and r['GEOL_LEG'].strip()
        rows.append(dict(row=len(rows)+1, hole=r['LOCA_ID'], top=top, bottom=bottom,
            text=r['GEOL_DESC'], label=r['GEOL_LEG'], x=float(c['LOCA_NATE']),
            y=float(c['LOCA_NATN']), collarZ=float(c['LOCA_GL'])))
    assert len(rows) == 278 and len({r['hole'] for r in rows}) == 18
    xs = sorted({r['x'] for r in rows}); boundary = xs[int(len(xs)*.65)]
    for r in rows:
        r['train'] = r['x'] < boundary
    train_holes = {r['hole'] for r in rows if r['train']}
    test_holes = {r['hole'] for r in rows if not r['train']}
    assert train_holes and test_holes and not train_holes & test_holes
    assert max(r['x'] for r in rows if r['train']) < min(r['x'] for r in rows if not r['train'])
    return rows


def fit_text(features, targets, classes):
    deterministic(482)
    model = nn.Sequential(nn.Linear(features.shape[1], 16), nn.Tanh(), nn.Linear(16, classes))
    optimizer = torch.optim.Adam(model.parameters(), lr=.02)
    x = torch.from_numpy(features.astype(np.float32)); y = torch.from_numpy(targets.astype(np.int64))
    for _ in range(200):
        optimizer.zero_grad(); loss = nn.functional.cross_entropy(model(x), y)
        loss.backward(); optimizer.step()
    return model.eval()


def borehole_models(out, ags_path):
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import confusion_matrix
    out = Path(out); out.mkdir(); start = time.perf_counter()
    rows = read_bgs_intervals(ags_path); train = np.array([r['train'] for r in rows])
    texts = [r['text'] for r in rows]; labels = np.array([r['label'] for r in rows])
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), max_features=768, sublinear_tf=True)
    vectorizer.fit([r['text'] for r in rows if r['train']])
    features = vectorizer.transform(texts).toarray().astype(np.float32)
    classes = sorted(set(labels[train])); encoded = np.array([classes.index(v) for v in labels[train]])
    model = fit_text(features[train], encoded, len(classes))
    repeated = fit_text(features[train], encoded, len(classes))
    assert all(torch.equal(v, repeated.state_dict()[k]) for k, v in model.state_dict().items())
    with torch.inference_mode():
        logits = model(torch.from_numpy(features)); embeddings = model[:2](torch.from_numpy(features)).numpy()
        probabilities = logits.softmax(1).numpy()
    neural = np.array(classes)[probabilities.argmax(1)]
    linear = LogisticRegression(C=2., max_iter=500, random_state=482).fit(features[train], labels[train])
    tabular = np.array([[r['top'], r['bottom']-r['top'], r['collarZ'], r['x'], r['y']] for r in rows])
    forest = RandomForestClassifier(n_estimators=64, max_depth=8, random_state=482, n_jobs=1)
    forest.fit(tabular[train], labels[train]); tab_pred = forest.predict(tabular)
    repeated_forest = RandomForestClassifier(n_estimators=64, max_depth=8, random_state=482, n_jobs=1).fit(tabular[train], labels[train])
    assert np.array_equal(forest.predict_proba(tabular), repeated_forest.predict_proba(tabular))
    for i, r in enumerate(rows):
        r.update(neural=str(neural[i]), confidence=float(probabilities[i].max()),
            linear=str(linear.predict(features[i:i+1])[0]), tabular=str(tab_pred[i]), embedding=embeddings[i].tolist())
    torch.save(model.state_dict(), out/'text-weights.pt')
    save_script(model, torch.zeros(1, features.shape[1]), out/'text-model.pt')
    joblib.dump(dict(vectorizer=vectorizer, linear=linear, forest=forest), out/'models.joblib')
    np.savez_compressed(out/'features.npz', text=features, tabular=tabular, embeddings=embeddings, probabilities=probabilities)
    vocabulary = dict(vocabulary={str(k):int(v) for k, v in vectorizer.vocabulary_.items()}, idf=vectorizer.idf_.tolist(), classes=classes,
        ngramRange=[1, 2], sublinearTf=True)
    (out/'vocabulary.json').write_text(json.dumps(vocabulary, indent=2), encoding='utf8')
    (out/'rows.json').write_text(json.dumps(rows, indent=2), encoding='utf8')
    all_classes = sorted(set(labels) | set(neural))
    metrics = dict(rows=len(rows), trainingRows=int(train.sum()), spatialHoldoutRows=int((~train).sum()),
        trainingHoles=sorted({r['hole'] for r in rows if r['train']}),
        holdoutHoles=sorted({r['hole'] for r in rows if not r['train']}),
        unseenHoldoutCodes=sorted(set(labels[~train])-set(classes)),
        neuralHoldoutAccuracy=float((neural[~train] == labels[~train]).mean()),
        linearHoldoutAccuracy=float((linear.predict(features[~train]) == labels[~train]).mean()),
        tabularHoldoutAccuracy=float((tab_pred[~train] == labels[~train]).mean()),
        confusionLabels=all_classes, confusionMatrix=confusion_matrix(labels[~train], neural[~train], labels=all_classes).tolist(),
        embeddingDimensions=16, vocabularyFit='training boreholes only', cpuThreads=2, forestJobs=1,
        repeatedParametersEqual=True, elapsedSeconds=time.perf_counter()-start,
        scope='Original BGS GEOL_LEG codes; trained supervised text embeddings, not a general pretrained language model')
    (out/'training.json').write_text(json.dumps(metrics, indent=2), encoding='utf8')
    return rows, metrics
