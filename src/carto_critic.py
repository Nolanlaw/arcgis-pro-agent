"""Read used-font and placed-image evidence from a final PDF export."""
import argparse
import json
import math
from pathlib import Path

from pypdf import PdfReader
from pypdf.generic import ContentStream


IDENTITY = (1, 0, 0, 1, 0, 0)
VECTOR_PAINT = {b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*'}
TEXT_PAINT = {b'Tj', b'TJ', b"'", b'"'}


def dereference(value):
    return value.get_object() if hasattr(value, 'get_object') else value


def multiply(m, n):
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return (a*g+b*i, a*h+b*j, c*g+d*i, c*h+d*j, e*g+f*i+k, e*h+f*j+l)


def embedded(font):
    subtype = font.get('/Subtype')
    if subtype == '/Type3':
        return bool(dereference(font.get('/CharProcs')))
    descendants = dereference(font.get('/DescendantFonts'))
    if subtype == '/Type0':
        return bool(descendants) and all(embedded(dereference(child)) for child in descendants)
    descriptor = dereference(font.get('/FontDescriptor'))
    return bool(descriptor) and any(
        hasattr(dereference(descriptor.get(key)), 'get_data')
        for key in ('/FontFile', '/FontFile2', '/FontFile3')
    )


def has_text(operands, operator):
    values = operands[0] if operator == b'TJ' else operands[-1:]
    return any(isinstance(value, (str, bytes)) and value.strip() for value in values)


def inspect_pdf(pdf):
    pdf = Path(pdf)
    if not pdf.is_file() or pdf.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('Stage a PDF no larger than 64 MiB')
    reader = PdfReader(pdf)
    if reader.is_encrypted:
        raise ValueError('PDF font and image inspection requires an unencrypted PDF')
    if len(reader.pages) > 200:
        raise ValueError('Inspect at most 200 PDF pages per request')
    report = {'fonts': [], 'rasters': [], 'vectorMarks': 0, 'textRuns': 0, 'pageCount': len(reader.pages)}
    seen_fonts = set()
    budget = 2_000_000

    def image(width, height, matrix, page, user_unit):
        inches_x = math.hypot(matrix[0], matrix[1]) * user_unit / 72
        inches_y = math.hypot(matrix[2], matrix[3]) * user_unit / 72
        if width and height and inches_x > 0 and inches_y > 0:
            if len(report['rasters']) >= 20_000:
                raise ValueError('PDF contains too many placed images to inspect in one request')
            report['rasters'].append({'page': page, 'id': f'pdf-image-{len(report["rasters"]) + 1}',
                                      'dpiX': int(width) / inches_x, 'dpiY': int(height) / inches_y})

    def scan(stream, resources, matrix, font, page, user_unit, parents):
        nonlocal budget
        if stream is None:
            return
        fonts = dereference(resources.get('/Font')) or {}
        xobjects = dereference(resources.get('/XObject')) or {}
        stack = []
        for operands, operator in ContentStream(stream, reader).operations:
            budget -= 1
            if budget < 0:
                raise ValueError('PDF contains too many drawing instructions to inspect')
            if operator == b'q':
                stack.append((matrix, font))
            elif operator == b'Q' and stack:
                matrix, font = stack.pop()
            elif operator == b'cm':
                matrix = multiply(tuple(map(float, operands)), matrix)
            elif operator == b'Tf':
                alias = operands[0]
                font = (alias, dereference(fonts.get(alias)))
            elif operator in TEXT_PAINT and has_text(operands, operator):
                report['textRuns'] += 1
                alias, definition = font or ('/Unknown', None)
                name = str(definition.get('/BaseFont', alias) if definition else alias).lstrip('/')
                has_program = bool(definition) and embedded(definition)
                key = (page, name, has_program)
                if key not in seen_fonts:
                    if len(seen_fonts) >= 20_000:
                        raise ValueError('PDF uses too many fonts to inspect in one request')
                    seen_fonts.add(key)
                    report['fonts'].append({'page': page, 'name': name, 'embedded': has_program})
            elif operator in VECTOR_PAINT:
                report['vectorMarks'] += 1
            elif operator == b'Do' and operands[0] in xobjects:
                reference = xobjects[operands[0]]
                obj = dereference(reference)
                subtype = obj.get('/Subtype')
                if subtype == '/Image' and not obj.get('/ImageMask', False):
                    image(obj.get('/Width'), obj.get('/Height'), matrix, page, user_unit)
                elif subtype == '/Form':
                    key = (getattr(reference, 'idnum', id(obj)), getattr(reference, 'generation', None))
                    if key in parents or len(parents) >= 32:
                        raise ValueError('Recursive or deeply nested PDF form')
                    transform = tuple(map(float, obj.get('/Matrix', IDENTITY)))
                    scan(obj, dereference(obj.get('/Resources')) or resources, multiply(transform, matrix),
                         font, page, user_unit, parents | {key})
            elif operator == b'INLINE IMAGE':
                settings = operands['settings']
                if not settings.get('/IM', settings.get('/ImageMask', False)):
                    image(settings.get('/W', settings.get('/Width')), settings.get('/H', settings.get('/Height')),
                          matrix, page, user_unit)

    for number, page in enumerate(reader.pages, start=1):
        scan(page.get_contents(), dereference(page.get('/Resources')) or {}, IDENTITY,
             None, number, float(page.user_unit), set())
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf', required=True)
    print(json.dumps(inspect_pdf(parser.parse_args().pdf), allow_nan=False))
