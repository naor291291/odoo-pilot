"""Check rendered n8n Compose and report unresolved image findings, without deploying."""
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2] / 'deploy/n8n'
config = json.loads(Path(sys.argv[1]).read_text())
assert set(config['services']) == {'n8n'}, 'Wrong stack: refuse CRM or extra services'
service = config['services']['n8n']
assert Path(service['build']['context']).resolve() == root
assert service['build']['dockerfile'] == 'Dockerfile'
assert set(config['volumes']) == {'n8n-data'}
assert [(v['type'], v['source'], v['target']) for v in service['volumes']] == [
    ('volume', 'n8n-data', '/home/node/.n8n')]
assert not service.get('ports') and not service.get('expose')
assert service['environment']['N8N_LISTEN_ADDRESS']=='127.0.0.1' and service['environment']['N8N_DISABLE_UI']=='true'
env = service['environment']
assert env['DB_TYPE'] == 'sqlite' and not any(k.startswith(('POSTGRES_', 'DB_POSTGRESDB_')) for k in env)
assert env['EXECUTIONS_DATA_SAVE_ON_ERROR'] == env['EXECUTIONS_DATA_SAVE_ON_SUCCESS'] == 'none'
assert service["cap_drop"] == ["ALL"] and "no-new-privileges:true" in service["security_opt"]
assert env["N8N_SSRF_PROTECTION_ENABLED"] == env["N8N_SECURE_COOKIE"] == "true"
assert env['N8N_PUBLIC_API_DISABLED'] == 'true'
allowed = {'n8n-nodes-base.' + n for n in ('scheduleTrigger', 'manualTrigger', 'gmail', 'code', 'httpRequest')}
assert set(json.loads(env['NODES_INCLUDE'])) == allowed
assert env['N8N_COMMUNITY_PACKAGES_ENABLED'] == 'false'
assert not any('mongo' in k.lower() for k in env)
for name in ('mail', 'whatsapp'):
    flow = json.loads((root / 'workflows' / (name + '-intake.json')).read_text())
    assert 'mongodb' not in json.dumps(flow).lower()
    assert not flow['active'] and not flow['settings']['saveExecutionProgress']
    assert flow['settings']['saveDataErrorExecution'] == 'none'
    assert all(n['type'] in json.loads(env['NODES_INCLUDE']) for n in flow['nodes'])
print('PASS: isolated n8n service, named storage, inactive workflows and restricted retention')
if len(sys.argv) == 3:
    report = json.loads(Path(sys.argv[2]).read_text())
    assert any(r.get('Class') == 'lang-pkgs' and r.get('Type') in ('node-pkg', 'npm') for r in report['Results']), 'Missing Node inventory'
    issues = {(v['Severity'], v['VulnerabilityID'], v['PkgName'], v['InstalledVersion'])
              for r in report['Results'] for v in r.get('Vulnerabilities', [])
              if v['Severity'] in ('CRITICAL', 'HIGH')}
    for severity in ('CRITICAL', 'HIGH'):
        rows = sorted(row for row in issues if row[0] == severity)
        print(severity, len(rows), 'distinct advisory/package/version combinations')
        for row in rows:
            print(*row)
    if issues:
        print('::warning::Production blocked. Review image advisories and reachability before live credentials.')
