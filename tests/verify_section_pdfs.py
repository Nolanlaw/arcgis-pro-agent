"""Inspect actual PDF pages, searchable labels, embedded fonts and georeferencing."""
import json,sys
from pathlib import Path
from pypdf import PdfReader
atlas=Path(sys.argv[1]).resolve();reports=[]
def embedded(font):
    font=font.get_object();descriptor=font.get('/FontDescriptor')
    if descriptor and any(k in descriptor.get_object() for k in ('/FontFile','/FontFile2','/FontFile3')):return True
    return any(embedded(child) for child in font.get('/DescendantFonts',[]))
def fonts(resources,seen=None):
    seen=set() if seen is None else seen;result={};resources=resources.get_object()
    dereference=lambda value:value.get_object() if hasattr(value,'get_object') else value
    for name,value in dereference(resources.get('/Font',{})).items():result[str(name)]=embedded(value)
    for obj in dereference(resources.get('/XObject',{})).values():
        identity=(getattr(obj,'idnum',None),getattr(obj,'generation',None))
        if identity in seen:continue
        seen.add(identity);item=obj.get_object()
        if '/Resources' in item:result.update(fonts(item['/Resources'],seen))
    return result
for name,pages in [('EW.pdf',1),('NS.pdf',1),('section_atlas.pdf',2)]:
    doc=PdfReader(atlas/name);assert len(doc.pages)==pages
    items=[]
    for index,page in enumerate(doc.pages):
        text=page.extract_text();assert 'Station (m)' in text and 'Elevation (m)' in text
        assert 'unit_id' not in text and 'Geological units' in text
        assert 'White: excluded / no model data.' in text
        assert abs(float(page.mediabox.width)-841.89)<1 and abs(float(page.mediabox.height)-595.28)<1
        values=fonts(page['/Resources']);assert values and all(values.values()),values
        for viewport in page.get('/VP',[]):
            measure=viewport.get_object().get('/Measure',{});measure=measure.get_object() if hasattr(measure,'get_object') else measure;assert measure.get('/Subtype')!='/GEO'
        items.append({'page':index+1,'a4Landscape':True,'axisLabels':True,'fieldNameHidden':True,'fontsEmbedded':values,'geoPdfMetadata':False})
    reports.append({'file':name,'pages':items})
(atlas/'pdf-readback.json').write_text(json.dumps(reports,indent=2),encoding='utf-8')
print(json.dumps(reports))
