"""Test-only Meta media transport fixture. Never used by deployment entrypoints."""
import io
import json
import os
from pathlib import Path
import runpy
import sys
from urllib.parse import urlsplit, parse_qs
import requests

assert os.environ.get('ALLOW_SYNTHETIC_AUTOMATION_TESTS') == '1'
conf = Path(sys.argv[sys.argv.index('-c') + 1]).read_text()
assert 'db_name = automation_mvp_tests' in conf and 'http_interface = 127.0.0.1' in conf
fixture = Path(os.environ['SYNTHETIC_META_MEDIA'])
original_get = requests.Session.get


def get(session, url, **kwargs):
    host = urlsplit(url).hostname
    if host not in ('graph.facebook.com', 'lookaside.fbsbx.com'):
        return original_get(session, url, **kwargs)
    if host == 'graph.facebook.com':
        key = urlsplit(url).path.rsplit('/', 1)[-1]
        suffix = '.json'
    else:
        key = parse_qs(urlsplit(url).query).get('mid', [''])[0]
        suffix = '.bin'
    if not key.isdecimal() or not key.startswith('987654'):
        raise requests.ConnectionError('Only synthetic Meta IDs allowed in acceptance')
    body = (fixture / (key + suffix)).read_bytes()
    response = requests.Response(); response.status_code = 200
    response.raw = io.BytesIO(body); response.headers['Content-Length'] = str(len(body))
    return response

requests.Session.get = get
source = Path(os.environ['ODOO_SOURCE'])
sys.path.insert(0, str(source))
if os.getenv('FIELD_DIRECT_INTAKE')=='1':
    from direct_fixture import start
    start(fixture)
runpy.run_path(str(source / 'odoo-bin'), run_name='__main__')
