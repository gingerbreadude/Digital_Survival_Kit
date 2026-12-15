#!/usr/bin/env python3
"""Read-only checks for a separately booted Survival Kit review installation.

No packages, GPIO state, media, or configurations are changed. Administrator
checks are optional and read their password from the terminal, never arguments.
"""
import argparse
import base64
from datetime import datetime, timezone
import getpass
import json
from pathlib import Path
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

parser = argparse.ArgumentParser()
parser.add_argument('--admin-user', help='Optionally verify authenticated pages')
args = parser.parse_args()
results = []

def record(name, passed, detail):
    results.append({'check': name, 'passed': bool(passed), 'detail': detail})

def command(*values):
    return subprocess.run(values, text=True, capture_output=True, timeout=20)

def fetch(path, extra_headers=None, port=80):
    req = Request(f'http://127.0.0.1:{port}{path}', headers=extra_headers or {})
    try:
        with urlopen(req, timeout=15) as response:
            return response.status, response.headers, response.read(2_000_000)
    except HTTPError as error:
        return error.code, error.headers, b''
    except (URLError, OSError, TimeoutError):
        return None, {}, b''

root = command('findmnt', '-nro', 'SOURCE', '/')
boot = command('findmnt', '-nro', 'SOURCE', '/boot/firmware')
record('USB root', root.stdout.strip().startswith('/dev/sd'), root.stdout.strip())
record('USB boot', boot.stdout.strip().startswith('/dev/sd'), boot.stdout.strip())
devices = json.loads(command('lsblk', '-J', '-o', 'NAME,TYPE,RO,MOUNTPOINTS').stdout)
nvme = []
def inspect_devices(items):
    for item in items:
        if item['name'].startswith('nvme'):
            nvme.append(item)
        inspect_devices(item.get('children', []))
inspect_devices(devices['blockdevices'])
record('NVMe safeguards', all(d['ro'] and not any(d.get('mountpoints') or []) for d in nvme),
       f'{len(nvme)} NVMe disk/partition entries checked; absence is acceptable on a spare Pi')
for name in ('udisks2.service', 'rpi-eeprom-update.service'):
    value = command('systemctl', 'is-enabled', name).stdout.strip()
    record(name + ' mask', value in ('masked', 'masked-runtime'), value)

services = ('nginx', 'avahi-daemon', 'chrony', 'kit-clock', 'kit-health',
            'kit-map-admin', 'kiwix', 'survival-kit-radio', 'kit-board',
            'kit-video', 'kit-downloads')
for name in services:
    value = command('systemctl', 'is-active', name).stdout.strip()
    record(name, value == 'active', value)

for path in ('/', '/start/', '/wiki/', '/reference/', '/health/', '/clock/',
             '/maps/', '/videos/', '/board/'):
    status, _, body = fetch(path)
    record('GET ' + path, status == 200 and bool(body), f'HTTP {status}')

for path in ('/manager/', '/manager/maps/', '/manager/library/', '/manager/videos/',
             '/manager/downloads/', '/manager/board/'):
    status, _, _ = fetch(path, {'X-Kit-Video-Admin':'1', 'X-Kit-Downloads-Admin':'1',
                              'X-Kit-Board-Admin':'1'})
    record('Guest denied ' + path, status == 401, f'HTTP {status}')

for path, required in (('/clock/status.json', {'time', 'sources', 'gps_zone'}),
                       ('/health/status.json', {'sample', 'free', 'total', 'radio'})):
    status, _, body = fetch(path)
    try:
        value = json.loads(body)
        passed = status == 200 and required <= value.keys()
    except (ValueError, AttributeError):
        passed = False
    # Never print GNSS data, hostnames, clock source addresses, or dataset paths.
    record('JSON ' + path, passed, 'Required schema present' if passed else f'HTTP {status} or schema failure')

status, _, body = fetch('/', port=8092)
record('Browser SDR page', status == 200 and bool(body), f'HTTP {status}')
status, _, body = fetch('/api/status', port=8092)
try:
    value = json.loads(body)
    radio_schema = status == 200 and isinstance(value, dict)
except ValueError:
    radio_schema = False
record('Browser SDR status JSON', radio_schema, 'JSON response only; reception/audio not tested')

if args.admin_user:
    password = getpass.getpass('Test web administrator password: ')
    authorization = base64.b64encode((args.admin_user + ':' + password).encode()).decode()
    for path in ('/manager/', '/manager/maps/', '/manager/library/', '/manager/videos/',
                 '/manager/downloads/', '/manager/board/'):
        status, _, body = fetch(path, {'Authorization': 'Basic ' + authorization})
        record('Administrator GET ' + path, status == 200 and bool(body), f'HTTP {status}')
    del password, authorization

try:
    temperature = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    record('CPU temperature', temperature < 80, f'{temperature:.1f} C; snapshot only')
except (OSError, ValueError):
    record('CPU temperature', False, 'Unavailable')

output = {'tested_utc': datetime.now(timezone.utc).isoformat(), 'checks': results,
          'passed': all(r['passed'] for r in results),
          'not_tested': ['Physical SDR reception/audio', 'GNSS/PPS wiring and synchronization',
                         'Enclosure fan GPIO control', 'Access-point provisioning',
                         'Map rendering/dataset integrity', 'Offline encyclopedia content',
                         'Video playback/download runtime', 'Post-install reboot and power-cycle endurance']}
print(json.dumps(output, indent=2))
raise SystemExit(0 if output['passed'] else 1)
