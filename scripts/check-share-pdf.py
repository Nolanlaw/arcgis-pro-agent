"""Read back and render the distribution's synthetic PDFs; never edits a project."""
import json
import sys
from pathlib import Path

from pypdf import PdfReader
import pypdfium2

atlas, evidence = map(Path, sys.argv[1:3])
evidence.mkdir(parents=True, exist_ok=True)

def embedded(font):
    font = font.get_object()
    descriptor = font.get('/FontDescriptor')
    if descriptor and any(key in descriptor.get_object() for key in ('/FontFile', '/FontFile2', '/FontFile3')):
        return True
    return any(embedded(child) for child in font.get('/DescendantFonts', []))

def resource_fonts(resources, prefix='', seen=None):
    seen = set() if seen is None else seen
    resources = resources.get_object()
    result = {prefix + str(key): embedded(value) for key, value in resources.get('/Font', {}).get_object().items()} if resources.get('/Font') else {}
    for name, value in resources.get('/XObject', {}).get_object().items() if resources.get('/XObject') else []:
        obj = value.get_object()
        marker = (getattr(value, 'idnum', None), getattr(value, 'generation', None))
        if marker in seen:
            continue
        seen.add(marker)
        if obj.get('/Resources'):
            result.update(resource_fonts(obj['/Resources'], prefix + str(name) + '/', seen))
    return result

receipts = []
for filename in ('overview.pdf', 'drillhole_atlas.pdf'):
    pdf = PdfReader(atlas / filename)
    assert len(pdf.pages) == 1, filename
    page = pdf.pages[0]
    text = page.extract_text()
    assert '钻孔工作流示例（合成数据）' in text
    assert '2 drillholes' in text and '001' in text and '002' in text
    assert 'Synthetic data only.' in text and 'Local synthetic elevations.' in text
    assert abs(float(page.mediabox.width) - 1190.55) < 1
    assert abs(float(page.mediabox.height) - 841.89) < 1
    fonts = resource_fonts(page['/Resources'])
    assert fonts and all(fonts.values()), fonts
    receipts.append({'file': filename, 'pages': 1, 'a3Landscape': True, 'syntheticLabel': True, 'fontsEmbedded': fonts})
document = pypdfium2.PdfDocument(str(atlas / 'overview.pdf'))
document[0].render(scale=1.1).to_pil().save(evidence / 'synthetic-overview.png')
print(json.dumps({'status': 'passed', 'pdfs': receipts}, ensure_ascii=False))
