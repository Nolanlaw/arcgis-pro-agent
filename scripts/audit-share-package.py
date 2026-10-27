"""Audit the exact ZIP, its nested add-in and its restored file allowlist."""
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath

archive, restored = map(Path, sys.argv[1:3])
private_markers = tuple(sys.argv[3:])  # Supply recipient-specific markers on the command line.
checked = []
def inspect(name, data):
    for marker in private_markers:
        for encoding in ('utf-8', 'utf-16-le'):
            assert marker.encode(encoding).lower() not in data.lower(), (name, marker, encoding)
    checked.append(name)

with zipfile.ZipFile(archive) as package:
    assert package.testzip() is None
    names = {entry.filename for entry in package.infolist() if not entry.is_dir()}
    manifest = json.loads(package.read('manifest.json'))
    allowed = {entry['path'] for entry in manifest['files']} | {'manifest.json'}
    metadata = names - allowed
    assert metadata == set(), metadata
    for name in names:
        relative = PurePosixPath(name)
        assert not relative.is_absolute() and '..' not in relative.parts
        assert not set(relative.parts) & {'state', 'workspace', 'work', 'evidence', 'node_modules', '__pycache__'}
        assert relative.suffix.lower() not in {'.aprx', '.gdb', '.xlsx', '.sqlite', '.log', '.pdb', '.map'}
        if relative.suffix.lower() == '.csv':
            assert relative.parts[0] == 'python_libs', name
        assert relative.name not in {'config.local.json', 'auth.json', 'config.toml'}
        inspect(name, package.read(name))
    assert set(path.relative_to(restored).as_posix() for path in restored.rglob('*') if path.is_file() and path.relative_to(restored).as_posix() in allowed) == allowed
    for entry in manifest['files']:
        data = package.read(entry['path'])
        assert len(data) == entry['bytes']
        assert hashlib.sha256(data).hexdigest() == entry['sha256']
        assert (restored / entry['path']).read_bytes() == data
    native = package.read('addin/LocalProConnector.esriAddinX')
    with zipfile.ZipFile(io.BytesIO(native)) as addin:
        assert addin.testzip() is None
        assert set(addin.namelist()) == {'Install/ProConnector.dll', 'Config.daml'}
        for name in addin.namelist():
            assert not name.lower().endswith('.pdb'), name
            inspect('addin::' + name, addin.read(name))
        dll_name = next(name for name in addin.namelist() if name.endswith('ProConnector.dll'))
        native_dll_hash = hashlib.sha256(addin.read(dll_name)).hexdigest()
    assert 'licenses/node-LICENSE.txt' in names
    assert any(name.startswith('licenses/openpyxl/') for name in names)
    assert any(name.startswith('licenses/et_xmlfile/') for name in names)
print(json.dumps({'status': 'passed', 'version': manifest['version'], 'payloadFiles': len(manifest['files']), 'archiveMembers': len(names),
                  'nestedAddinMembers': len(checked) - len(names), 'privacyMarkerHits': 0, 'privateFileRoles': 0,
                  'restoredPayloadHashesMatch': True, 'nativeDllSha256': native_dll_hash,
                  'zipBytes': archive.stat().st_size, 'zipSha256': hashlib.sha256(archive.read_bytes()).hexdigest()}, ensure_ascii=False))
