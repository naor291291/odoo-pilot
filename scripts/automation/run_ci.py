"""Initialize only a disposable synthetic database, run addon tests and n8n acceptance."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[2]
assert os.environ.get('ALLOW_SYNTHETIC_AUTOMATION_TESTS')=='1', 'Explicit disposable-test opt in required'
assert os.environ.get('PGHOST') in ('127.0.0.1','localhost'), 'CI uses a loopback-only disposable PostgreSQL'
ODOO=Path(os.environ['ODOO_SOURCE'])
command=[sys.executable,str(ODOO/'odoo-bin')]
with tempfile.TemporaryDirectory(prefix='automation-ci-') as folder:
    folder=Path(folder);conf=folder/'odoo.conf'
    conf.write_text('[options]\n'+'\n'.join(f'{k} = {v}' for k,v in {
        'addons_path':','.join(map(str,[ODOO/'addons',ODOO/'odoo/addons',ROOT/'addons'])),
        'data_dir':folder/'filestore','db_host':os.environ['PGHOST'],'db_port':os.environ.get('PGPORT','5432'),
        'db_user':os.environ['PGUSER'],'db_password':os.environ['PGPASSWORD'],
        'db_name':'automation_mvp_tests','dbfilter':'^automation_mvp_tests$','list_db':'False',
        'http_interface':'127.0.0.1','http_port':'18069','workers':0,'max_cron_threads':0,'without_demo':'all',
    }.items())+'\n');conf.chmod(0o600)
    output=ROOT/'.local-data/automation-evidence';output.mkdir(parents=True,exist_ok=True)
    tags = '/field_automation'
    if os.getenv('TEST_COMBINED_CRM') == '1':
        tags += ',/field_work_photos:TestClientWorkcard,/field_work_photos:TestFieldPricing.test_price_required_at_completion_not_scheduling'
    with (output/'model-tests.log').open('w') as log:
        run=subprocess.run(command+['-c',str(conf),'-i','field_automation','--test-enable',
            '--test-tags=' + tags,'--stop-after-init','--log-level=test'],stdout=log,stderr=log)
    result=(output/'model-tests.log').read_text()
    count=len(re.findall(r'Starting Test\w+\.test_',result))
    assert run.returncode==0 and count>=15 and '0 failed, 0 error(s)' in result, 'Focused tests failed; inspect artifact'
    if os.getenv('TEST_COMBINED_CRM') == '1':
        for check in ['test_independent_charges_and_controlled_history','test_price_required_at_completion_not_scheduling',
                      'test_restricted_staff_cannot_recover_billing_content','test_automation_source_boundaries']:
            assert check in result, check
    print(f'PASS: {count} Odoo model/permission tests')
    subprocess.run([sys.executable,str(ROOT/'scripts/automation/check_e2e.py')],check=True,env=dict(os.environ,
        AUTOMATION_TEST_CONFIG=str(conf),AUTOMATION_TEST_ODOO_COMMAND=json.dumps(command)))
