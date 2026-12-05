"""Disposable database only. Existing pilot databases/configuration are never used."""
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pilot

DATABASE = 'automation_mvp_tests'
with tempfile.TemporaryDirectory(prefix='automation-mvp-') as folder:
    folder = Path(folder)
    config = folder / 'odoo.conf'
    pilot.config(config, folder / 'data', secrets.token_urlsafe(24), DATABASE)
    result = subprocess.run(['odoo', '-c', str(config), '-d', DATABASE, '-i', 'field_automation',
        '--without-demo=all', '--test-enable', '--test-tags=/field_automation', '--stop-after-init', '--log-level=test'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = pilot.ROOT / '.local-data/automation-tests.log'
    out.parent.mkdir(exist_ok=True)
    out.write_text(result.stdout)
    count = len(re.findall(r'Starting TestAutomationIntake\.test_', result.stdout))
    if result.returncode or count != 18 or not re.search(r'0 failed, 0 error\(s\)', result.stdout):
        print(result.stdout[-18000:])
        raise SystemExit(f'Failed: exit={result.returncode}, observed tests={count}')
    print(f'PASS: {count} focused automation tests, 0 failures.')
