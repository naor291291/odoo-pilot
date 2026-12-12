"""Disposable offline Docker test. No host port or provider. Same tag built by CI."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

assert os.environ.get('GITHUB_ACTIONS') == 'true'
compose = json.loads(Path(sys.argv[1]).read_text())['services']['n8n']
image = 'intake-review:ci'
name = 'isolated-' + secrets.token_hex(6)
mount = '/home/node/.n8n'
args = ['--network', 'none', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
        '--memory', '1g', '--cpus', '0.25']
for key, value in compose['environment'].items():
    args.extend(['-e', key + '=' + value])


def docker(*params):
    return subprocess.check_output(['docker', *params], text=True, timeout=140).strip()


def probe(volume):
    docker('run','-d','--name',name,*args,'-v',volume+':'+mount,image)
    try:
        for _ in range(65):
            if docker('inspect','-f','{{.State.Running}}',name) != 'true':
                raise AssertionError('n8n startup failed')
            code = docker('exec',name,'node','-e',
                "fetch('http://127.0.0.1:5678/healthz/readiness').then(r=>console.log(r.status)).catch(()=>console.log(0))")
            if code=='200':
                break
            time.sleep(1)
        else:
            raise AssertionError('Readiness timeout')
        docker('exec',name,'node','-e',"""
        (async()=>{
          const fs = require('node:fs');
          const listeners = ['/proc/net/tcp','/proc/net/tcp6'].filter(p=>fs.existsSync(p))
            .flatMap(p=>fs.readFileSync(p,'utf8').trim().split(String.fromCharCode(10)).slice(1))
            .map(line=>line.trim().split(/ +/)).filter(row=>row[3]==='0A').map(row=>row[1]);
          if(!listeners.includes('0100007F:162E') || listeners.some(addr=>!addr.startsWith('0100007F:') &&
             !addr.startsWith('00000000000000000000000001000000:'))) throw Error('non-private TCP binding');
          const home = await fetch('http://127.0.0.1:5678/',{redirect:'manual'});
          if(home.status===200 && home.headers.get('content-type')?.includes('text/html')) throw Error('UI enabled');
          for (const path of ['/rest/workflows','/rest/credentials','/api/v1/workflows']) {
            const response=await fetch('http://127.0.0.1:5678'+path,{redirect:'manual'});
            if (path.startsWith('/api/') && response.status===200 && response.headers.get('content-type')?.startsWith('text/html')) continue;
            if (![401,403,404].includes(response.status)) throw Error(path+' '+response.status);
          }
        })()
        """)
    finally:
        docker('stop','-t','30',name)
        docker('rm',name)


def offline(volume,code):
    docker('run','--rm',*args,'-v',volume+':'+mount,'--entrypoint','node',image,'-e',code)


# A synthetic workflow and a file must survive both container replacement and restore.
volumes = []
try:
    for suffix in ('source','restore'):
        volumes.append(docker('volume','create',name+'-'+suffix))
    source, restored = volumes
    docker('run','--rm',*args,'-v',source+':'+mount,image,'import:workflow',
           '--input=/opt/field-automation/workflows/mail-intake.json')
    offline(source,"require('fs').writeFileSync('/home/node/.n8n/proof','synthetic')")
    check = """
    const db = new (require('node:sqlite').DatabaseSync)('/home/node/.n8n/database.sqlite',{readOnly:true});
    if(db.prepare('pragma integrity_check').get().integrity_check!=='ok' ||
       db.prepare('select count(*) n from workflow_entity where active=0').get().n!==1 ||
       require('fs').readFileSync('/home/node/.n8n/proof','utf8')!=='synthetic') process.exit(1)
    """
    probe(source)
    probe(source)
    offline(source,check)
    docker('run','--rm',*args,'-v',source+':/backup:ro','-v',restored+':'+mount,
           '--entrypoint','node',image,'-e',"require('fs').cpSync('/backup','/home/node/.n8n',{recursive:true})")
    offline(restored,check)
    probe(restored)
    offline(restored,check)
    print('PASS offline Docker restart + paired SQLite/file recovery + unauthenticated endpoint checks')
finally:
    for volume in volumes:
        if volume.startswith(name+'-'):
            docker('volume','rm',volume)
