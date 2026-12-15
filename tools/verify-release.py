"""Check release integrity without contacting or changing any hardware."""
from pathlib import Path
import ast
import hashlib
import json
import re
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]

def manifest(base):
    count = 0
    for line in (base / 'SHA256SUMS').read_text(encoding='utf8').splitlines():
        digest, name = line.split(maxsplit=1)
        target = (base / name).resolve()
        assert target.is_relative_to(base.resolve()), name
        assert target.is_file(), name
        assert hashlib.sha256(target.read_bytes()).hexdigest() == digest, name
        count += 1
    return count

def main():
    files = [f for f in root.rglob('*') if f.is_file() and '.git' not in f.relative_to(root).parts]
    for file in files:
        path = file.relative_to(root)
        assert not any(x in path.parts for x in ['private', 'backups', '__pycache__']), path
        assert file.name not in ['config.local', '.env'], path
        if file.suffix == '.py':
            ast.parse(file.read_text(encoding='utf8'), filename=str(path))
    links = 0
    for file in [root/'README.md', root/'CONTRIBUTING.md', root/'CHANGELOG.md', *list((root/'docs').glob('*.md')), root/'hardware/wiring/README.md']:
        for raw in re.findall(r'\]\(([^)]+)\)', file.read_text(encoding='utf8')):
            value = raw.strip().strip('<>')
            if urlsplit(value).scheme or value.startswith('#'):
                continue
            relative = unquote(value.split('#', 1)[0])
            assert (file.parent / relative).exists(), (str(file.relative_to(root)), value)
            links += 1
    diagrams = root/'hardware/wiring/generated'
    for name in ['wiring', 'fans', 'touch-controls', 'power-template', 'interfaces-template', 'power-architecture']:
        svg = ET.parse(diagrams/(name+'.svg')).getroot()
        assert len(svg.findall('.//{http://www.w3.org/2000/svg}text')) > 0, name
        for extension in ['png', 'html']:
            assert (diagrams/(name+'.'+extension)).stat().st_size > 0, (name, extension)
    print(json.dumps({'root_manifest_files': manifest(root), 'bootstrap_manifest_files': manifest(root/'software/bootstrap'), 'wiring_sheets': 6, 'local_document_links': links, 'hardware_access': False}, indent=2))

if __name__ == '__main__':
    main()
