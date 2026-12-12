"""Synthetic-only acceptance: real n8n nodes -> Odoo HTTP -> human approval.

Run against a freshly installed automation_mvp_tests DB, never a pilot database.
Gmail/OAuth is a fixture boundary; no external email or AI provider is contacted.
"""
import base64
import copy
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import time
from email.message import EmailMessage

import requests
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = 'http://127.0.0.1:18069'
DB = 'automation_mvp_tests'
OUTPUT = ROOT / '.local-data/automation-evidence'


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    odoo = json.loads(os.environ['AUTOMATION_TEST_ODOO_COMMAND'])
    conf = os.environ['AUTOMATION_TEST_CONFIG']
    # Guard against accidental reuse with a real database/host.
    config = Path(conf).read_text()
    assert 'db_name = automation_mvp_tests' in config and 'http_port = 18069' in config
    assert 'dbfilter = ^automation_mvp_tests$' in config
    token, password = secrets.token_urlsafe(36), secrets.token_urlsafe(24)
    secret = secrets.token_hex(32)
    env = dict(os.environ, FIELD_AUTOMATION_TOKEN_PILOT_MAIL=token, FIELD_AUTOMATION_TOKEN_PILOT_WHATSAPP=token, FIELD_WORK_DELIVERY_DB=DB, FIELD_WORK_DELIVERY_COMPANY='1', FIELD_WORK_WHATSAPP_APP_SECRET=secret, FIELD_WORK_WHATSAPP_PHONE_ID='987654000', FIELD_WORK_WHATSAPP_INBOUND='1', FIELD_AUTOMATION_META_VERSION='v25.0', FIELD_AUTOMATION_META_TOKEN_PILOT_WHATSAPP='synthetic-only')
    direct = not os.environ.get('AUTOMATION_TEST_N8N')
    if direct:
        env.update(FIELD_DIRECT_INTAKE='1', FIELD_INTAKE_ONLY_CRON='1', FIELD_GMAIL_SOURCE='pilot-mail', FIELD_META_SOURCE='pilot-whatsapp',
            FIELD_GMAIL_ADDRESS='test@example.invalid',FIELD_GMAIL_LABEL_ID='Label_123',
            FIELD_GMAIL_CLIENT_ID='fixture',FIELD_GMAIL_CLIENT_SECRET='fixture',FIELD_GMAIL_REFRESH_TOKEN='fixture')
    fixture = '''
import os
from odoo import Command
assert env.cr.dbname == 'automation_mvp_tests'
env['res.lang']._activate_lang('he_IL')
ops = env['res.users'].with_context(no_reset_password=True).create({'name':'בודק אוטומציה סינתטי','login':'synthetic.automation.ops','email':'reviewer@example.invalid','password':os.environ['SYNTHETIC_OPS_PASSWORD'],'lang':'he_IL','groups_id':[Command.set([env.ref('base.group_user').id,env.ref('field_automation.group_automation_manager').id])]})
if os.getenv('TEST_COMBINED_CRM') == '1':
    for role in ['group_restricted_operations','group_field_contractor']:
        user=env['res.users'].with_context(no_reset_password=True).create({
            'name':'Synthetic '+role, 'login':'synthetic.'+role, 'password':os.environ['SYNTHETIC_OPS_PASSWORD'],
            'groups_id':[Command.set(env.ref('field_work_photos.'+role).ids)]})
        assert user.has_group('field_work_photos.'+role)
service = env['res.users'].with_context(no_reset_password=True).create({'name':'Synthetic intake service','login':'synthetic.service','groups_id':[Command.set(env.ref('field_automation.group_automation_service').ids)]})
env['field.automation.source'].create({'name':'מייל בדיקה סינתטי','code':'pilot-mail','enabled':True,'service_user_id':service.id,'company_id':env.company.id})
env['field.automation.source'].create({'name':'WhatsApp בדיקה סינתטי','code':'pilot-whatsapp','channel':'whatsapp','phone_number_id':'987654000','enabled':True,'service_user_id':service.id,'company_id':env.company.id})
env.cr.commit()
'''
    with (OUTPUT/'runtime.log').open('w') as log, tempfile.TemporaryDirectory(prefix='n8n-acceptance-') as tmp:
        tmp = Path(tmp)
        subprocess.run(odoo+['shell','-c',conf,'--no-http'], input=fixture, text=True,
            env=dict(env,SYNTHETIC_OPS_PASSWORD=password), stdout=log, stderr=log, check=True)
        (tmp/'meta').mkdir()
        server = subprocess.Popen([odoo[0], str(ROOT/'scripts/automation/synthetic_odoo_server.py'),'-c',conf],env=dict(env, SYNTHETIC_META_MEDIA=str(tmp/'meta')),stdout=log,stderr=log)
        try:
            if os.environ.get('CI_ODOO_LIMIT')=='1':
                subprocess.run(['sudo','tee','/sys/fs/cgroup/odoo-ci/cgroup.procs'],input=str(server.pid)+'\n',text=True,check=True)
            for _ in range(90):
                try:
                    if requests.get(URL+'/web/login',timeout=2).status_code == 200: break
                except requests.RequestException: pass
                time.sleep(.5)
            else: raise AssertionError('Synthetic Odoo did not start')
            # Hebrew fields exist only in PDF, proving PDF text extraction, not body fallback.
            pdfmetrics.registerFont(TTFont('SyntheticHebrew','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
            data = io.BytesIO(); canvas=Canvas(data); canvas.setFont('SyntheticHebrew',12)
            lines=['שם לקוח: לקוח אוטומציה סינתטי','טלפון: 0501234567','מייל: synthetic@example.invalid',
                   'כתובת ביצוע: רחוב בדיקה 1','שם העבודה: בדיקת אוטומציה מקצה לקצה','תיאור העבודה: החלפת ברז לבדיקה בלבד']
            for i,line in enumerate(lines): canvas.drawString(40,750-i*24,line)
            canvas.save(); original=data.getvalue()
            mail=EmailMessage();mail['From']='source@example.invalid';mail['To']='intake@example.invalid'
            mail['Subject']='SYNTHETIC — הצעת מחיר לבדיקה';mail['Message-ID']='<synthetic-mime-001@example.invalid>'
            mail.set_content('מצורפת הצעה סינתטית. אין להפיק מסמך חשבונאי.')
            mail.add_attachment(original,maintype='application',subtype='pdf',filename='synthetic-hebrew.pdf')
            def trigger(channel):
                folder=tmp/'meta'
                (folder/'cmd').write_text(channel)
                (folder/'cmd').rename(folder/'trigger')
                for _ in range(900):
                    if (folder/'done').exists():
                        status=(folder/'done').read_text()
                        if status:
                            (folder/'done').unlink()
                            assert status=='ok', channel
                            return
                    time.sleep(.05)
                raise AssertionError(channel+' timeout')
            if direct:
                n8n=None
                (tmp/'meta'/'mail').write_bytes(mail.as_bytes())
                trigger('email')
            else:
                parsed=subprocess.run(['node',str(ROOT/'scripts/automation/parse_gmail_fixture.cjs')],
                    input=base64.b64encode(mail.as_bytes()).decode(),text=True,capture_output=True,check=True)
                item=json.loads(parsed.stdout)
                # Simulate a lost acknowledgement AFTER a successful Odoo commit. n8n
                # must retry the same event and the CRM must not create a duplicate.
                class FaultOnceProxy(BaseHTTPRequestHandler):
                    calls=0
                    def log_message(self, *args): pass
                    def do_POST(self):
                        FaultOnceProxy.calls += 1
                        response=requests.post(URL+'/field-automation/v1/email/pilot-mail',
                            data=self.rfile.read(int(self.headers['Content-Length'])),
                            headers={'Authorization':self.headers.get('Authorization',''),'Content-Type':'application/json'},timeout=30)
                        first=FaultOnceProxy.calls==1
                        self.send_response(503 if first else response.status_code)
                        self.send_header('Content-Type','application/json');self.end_headers()
                        self.wfile.write(b'{"error":"synthetic_lost_ack"}' if first else response.content)
                proxy=ThreadingHTTPServer(('127.0.0.1',18070),FaultOnceProxy)
                proxy_thread=threading.Thread(target=proxy.serve_forever,daemon=True);proxy_thread.start()
                workflow=json.loads((ROOT/'automations/n8n/workflows/mail-intake.json').read_text())
                normalize=copy.deepcopy(workflow['nodes'][2]); post=copy.deepcopy(workflow['nodes'][3])
                post['parameters']['url']='http://127.0.0.1:18070/field-automation/v1/email/pilot-mail'
                post['credentials']['httpHeaderAuth']['id']='synthetic-intake-token'
                nodes=[{'id':'start','name':'Synthetic manual start','type':'n8n-nodes-base.manualTrigger','typeVersion':1,'position':[0,0],'parameters':{}},
                       {'id':'fixture','name':'Synthetic MIME fixture','type':'n8n-nodes-base.code','typeVersion':2,'position':[200,0],
                        'parameters':{'jsCode':'return '+json.dumps([item],ensure_ascii=False)+';'}},normalize,post]
                testflow={'id':'synthetic-intake-e2e','name':'Synthetic only - no Gmail connection','active':False,'nodes':nodes,
                          'connections':{a['name']:{'main':[[{'node':b['name'],'type':'main','index':0}]]} for a,b in zip(nodes,nodes[1:])},'settings':{'executionOrder':'v1'}}
                (tmp/'workflow.json').write_text(json.dumps(testflow,ensure_ascii=False))
                credentials=[{'id':'synthetic-intake-token','name':'Synthetic Odoo token','type':'httpHeaderAuth',
                              'data':{'name':'Authorization','value':'Bearer '+token}}]
                credential_file=tmp/'credentials.json';credential_file.write_text(json.dumps(credentials));credential_file.chmod(0o600)
                nenv=dict(os.environ,N8N_USER_FOLDER=str(tmp/'user'),N8N_ENCRYPTION_KEY=secrets.token_hex(32),
                    N8N_DIAGNOSTICS_ENABLED='false',N8N_VERSION_NOTIFICATIONS_ENABLED='false',N8N_TEMPLATES_ENABLED='false',
                    NODES_INCLUDE=json.dumps(['n8n-nodes-base.scheduleTrigger','n8n-nodes-base.manualTrigger','n8n-nodes-base.gmail','n8n-nodes-base.code','n8n-nodes-base.httpRequest']),N8N_RUNNERS_ENABLED='false',N8N_LOG_LEVEL='warn',N8N_BLOCK_ENV_ACCESS_IN_NODE='true')
                binary=os.environ['AUTOMATION_TEST_N8N']
                def n8n(args):
                    r=subprocess.run([binary]+args,env=nenv,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
                    # Log synthetic-only node outputs locally, never credentials or to console.
                    with (OUTPUT/'n8n.log').open('a') as f:f.write(r.stdout.replace(token,'[REDACTED]'))
                    if r.returncode: raise AssertionError('n8n CLI failed; inspect private synthetic log')
                n8n(['import:credentials','--input='+str(credential_file)]);credential_file.unlink()
                n8n(['import:workflow','--input='+str(tmp/'workflow.json')])
                n8n(['execute','--id=synthetic-intake-e2e'])
                n8n(['execute','--id=synthetic-intake-e2e'])
                assert FaultOnceProxy.calls==3, 'Expected one lost-ACK retry and one replay'
                proxy.shutdown();proxy.server_close()
            session=requests.Session()
            def rpc(path,params):
                response=session.post(URL+path,json={'jsonrpc':'2.0','method':'call','params':params,'id':1},timeout=60)
                result=response.json()
                if 'error' in result:raise AssertionError('Synthetic RPC failed: '+result['error'].get('message','error'))
                return result.get('result')
            rpc('/web/session/authenticate',{'db':DB,'login':'synthetic.automation.ops','email':'reviewer@example.invalid','password':password})
            def call(model,method,args,kwargs=None):return rpc('/web/dataset/call_kw/'+model+'/'+method,{'model':model,'method':method,'args':args,'kwargs':kwargs or {}})
            items=call('field.automation.intake','search_read',[[['event_id','=','synthetic-provider-001']]],{'fields':['id','state','customer_name','site_address','work_description']})
            assert len(items)==1, 'Repeated delivery created duplicate intake'
            item=items[0];assert item['customer_name']=='לקוח אוטומציה סינתטי',item
            assert item['state']=='review',item
            # Browser uses real reviewer identity and clicks approval; no RPC substitution.
            browser_checked = os.environ.get('AUTOMATION_SKIP_BROWSER') != '1'
            if browser_checked:
                with sync_playwright() as p:
                    browser=p.chromium.launch(executable_path=os.environ.get('CHROME_BIN'),headless=True,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(URL+'/web/login');page.locator('#login').fill('synthetic.automation.ops');page.locator('#password').fill(password)
                    page.get_by_role('button',name='Log in',exact=True).click()
                    page.wait_for_url('**/odoo**',timeout=60000)
                    page.goto(URL+f'/odoo/field.automation.intake/{item["id"]}')
                    page.get_by_role('button',name='אשר ופתח עבודה',exact=True).wait_for(timeout=60000)
                    assert page.locator('.o_field_automation').evaluate('(e) => getComputedStyle(e).direction')=='rtl'
                    page.screenshot(path=str(OUTPUT/'01-hebrew-review.png'),full_page=True)
                    page.get_by_role('button',name='אשר ופתח עבודה',exact=True).click()
                    page.locator('.o_field_central_workcard').wait_for(timeout=30000)
                    # The setup group is hidden on an existing workcard. Consent must
                    # be visible next to document consent, not in the creation group.
                    for consent in ('field_whatsapp_opt_in', 'field_travel_consent'):
                        page.locator('.o_field_widget[name="'+consent+'"]').wait_for(state='visible',timeout=20000)
                    page.screenshot(path=str(OUTPUT/'02-created-work.png'),full_page=True)
                    if direct:
                        page.set_viewport_size({'width':390,'height':844})
                        page.locator('.o_field_central_workcard').wait_for()
                        page.screenshot(path=str(OUTPUT/'mobile-direct.png'),full_page=True)
                        def measure():
                            times=[]
                            for _ in range(30):
                                start=time.perf_counter()
                                assert page.evaluate("""async id => {
                                    const r=await fetch('/web/dataset/call_kw/field.automation.intake/read',
                                      {method:'POST',headers:{'Content-Type':'application/json'},
                                      body:JSON.stringify({jsonrpc:'2.0',id:1,method:'call',params:{
                                      model:'field.automation.intake',method:'read',args:[[id],['state']],kwargs:{}}})});
                                    return (await r.json()).result[0].state;
                                }""",item['id'])=='done'
                                times.append(round(1000*(time.perf_counter()-start),1))
                                time.sleep(.025)
                            return sorted(times)[28]
                        before=measure()
                        with ThreadPoolExecutor(1) as pool:
                            load=pool.submit(trigger,'load')
                            during=measure()
                            load.result()
                        print('PASS mobile RPC 30+30, p95 ms baseline/24 Gmail PDF intakes + 24 generated PDFs:',before,during)
                        (OUTPUT/'latency.json').write_text(json.dumps(dict(before=before,during=during)))
                    assert not errors,errors
                    browser.close()
            else:
                call('field.automation.intake','action_approve',[[item['id']]])
            item=call('field.automation.intake','read',[[item['id']],['state','lead_id','approved_by']])[0]
            assert item['state']=='done' and item['lead_id'],item
            lead=call('crm.lead','read',[[item['lead_id'][0]],['field_work_queue','field_customer_due','field_site_address','field_document_history_ids','partner_id']])[0]
            assert lead['field_work_queue']=='quote' and lead['field_customer_due']==0 and not lead['field_document_history_ids'],lead
            attachments=call('ir.attachment','search_read',[[['res_model','=','crm.lead'],['res_id','=',lead['id']]]],{'fields':['datas','public','name']})
            assert len(attachments)==1 and base64.b64decode(attachments[0]['datas'])==original and not attachments[0]['public']
            if os.getenv('TEST_COMBINED_CRM') == '1':
                resources=[URL+f'/field-automation/intake/{item["id"]}/pdf/0',
                           URL+f'/web/content/{attachments[0]["id"]}?download=true']
                for resource in resources:
                    assert session.get(resource,timeout=15).content==original
                for role in ('group_restricted_operations','group_field_contractor'):
                    with requests.Session() as limited:
                        auth=limited.post(URL+'/web/session/authenticate',timeout=20,json={
                            'jsonrpc':'2.0','method':'call','id':1,'params':{
                                'db':DB,'login':'synthetic.'+role,'password':password}}).json()
                        assert auth.get('result',{}).get('uid'), 'Test role must be authenticated'
                        for resource in resources:
                            resp=limited.get(resource,timeout=15,allow_redirects=False)
                            assert resp.status_code in (403,404) and original not in resp.content, (role,resp.status_code)
                print('PASS: authorized PDF bytes and four authenticated denied downloads')
            # API authentication and pause/restore do not send anything externally.
            endpoint=URL+'/field-automation/v1/email/pilot-mail'
            assert requests.post(endpoint,json={},timeout=10).status_code==401
            source=call('field.automation.source','search',[[['code','=','pilot-mail']]])
            call('field.automation.source','action_toggle',[source])
            assert requests.post(endpoint,json={},headers={'Authorization':'Bearer '+token},timeout=10).status_code==503
            call('field.automation.source','action_toggle',[source])
            # Different messages for one customer, approved concurrently, must reuse one client.
            customer_text='שם לקוח: לקוח מקביל סינתטי\nטלפון: 0509876543\nכתובת ביצוע: רחוב בדיקה 2\nתיאור העבודה: בדיקת מקביליות'
            def concurrent_intake(index):
                response=requests.post(endpoint,json={'event_id':'parallel-'+str(index),'text':customer_text,
                    'subject':'Synthetic concurrent '+str(index),'attachments':[]},
                    headers={'Authorization':'Bearer '+token},timeout=30)
                assert response.status_code==201,response.status_code
                return response.json()['id']
            with ThreadPoolExecutor(max_workers=2) as pool:
                parallel_ids=list(pool.map(concurrent_intake,[1,2]))
            def concurrent_approve(record_id):
                response=requests.post(URL+'/web/dataset/call_kw/field.automation.intake/action_approve',
                    cookies=session.cookies.get_dict(),json={'jsonrpc':'2.0','method':'call','id':record_id,
                    'params':{'model':'field.automation.intake','method':'action_approve','args':[[record_id]],'kwargs':{}}},timeout=45)
                assert 'error' not in response.json(), 'Concurrent approval failed'
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(concurrent_approve,parallel_ids))
            parallel=call('field.automation.intake','read',[parallel_ids,['state','partner_id','lead_id']])
            assert all(row['state']=='done' for row in parallel)
            assert parallel[0]['partner_id']==parallel[1]['partner_id']
            assert parallel[0]['lead_id']!=parallel[1]['lead_id']
            def approve_whatsapp_in_browser(record_id):
                with sync_playwright() as p:
                    browser=p.chromium.launch(executable_path=os.environ.get('CHROME_BIN'),headless=True,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(URL+'/web/login');page.locator('#login').fill('synthetic.automation.ops');page.locator('#password').fill(password)
                    page.get_by_role('button',name='Log in',exact=True).click()
                    page.wait_for_url('**/odoo**',timeout=60000)
                    page.goto(URL+f'/odoo/field.automation.intake/{record_id}')
                    page.get_by_role('button',name='אשר ופתח עבודה',exact=True).wait_for(timeout=60000)
                    assert page.locator('.o_field_automation').evaluate('(e) => getComputedStyle(e).direction')=='rtl'
                    page.screenshot(path=str(OUTPUT/'03-whatsapp-review.png'),full_page=True)
                    page.get_by_role('button',name='אשר ופתח עבודה',exact=True).click()
                    page.locator('.o_field_central_workcard').wait_for(timeout=30000)
                    page.screenshot(path=str(OUTPUT/'04-whatsapp-created-work.png'),full_page=True)
                    assert not errors,errors
                    browser.close()
            from check_whatsapp_e2e import run as check_whatsapp
            wa_checks=check_whatsapp(root=ROOT,tmp=tmp,url=URL,token=token,secret=secret,original_pdf=original,call=call,n8n=n8n,trigger=trigger,lead=lead,browser_approve=approve_whatsapp_in_browser if browser_checked else None)
            delivery_env=dict(env, SYNTHETIC_ACTION_IDS=str(tmp/'action-ids'), SYNTHETIC_WORK=str(lead['id']), FIELD_WORK_WHATSAPP_MODE='test',
                FIELD_WORK_WHATSAPP_TEST_RECIPIENT='972500000000',FIELD_WORK_WHATSAPP_TOKEN='synthetic-only',
                FIELD_WORK_WHATSAPP_API_VERSION='v25.0',**{'FIELD_WORK_WHATSAPP_'+k.upper()+'_TEMPLATE':'synthetic_'+k
                    for k in ('dispatch','review','travel','invoice','receipt','invoice_receipt')})
            subprocess.run(odoo+['shell','-c',conf,'--no-http'],input=(ROOT/'scripts/automation/full_cycle.py').read_text(),
                text=True,env=delivery_env,stdout=log,stderr=log,check=True)
            if browser_checked:
                with sync_playwright() as p:
                    browser=p.chromium.launch(executable_path=os.environ.get('CHROME_BIN'),headless=True,args=['--no-sandbox'])
                    page=browser.new_page(viewport={'width':1440,'height':1000})
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(URL+'/web/login');page.locator('#login').fill('synthetic.automation.ops');page.locator('#password').fill(password)
                    page.get_by_role('button',name='Log in',exact=True).click()
                    page.wait_for_url('**/odoo**',timeout=60000)
                    rules,history=map(int,(tmp/'action-ids').read_text().splitlines())
                    for action_id,filename,count in [(rules,'05-outbound-rules',4),(history,'06-notice-history',5)]:
                        page.goto(URL+'/odoo/action-'+str(action_id))
                        page.locator('.o_data_row').nth(count-1).wait_for(timeout=40000)
                        page.screenshot(path=str(OUTPUT/(filename+'.png')),full_page=True)
                    assert not errors,errors
                    browser.close()
            result={'outbound':'PASS synthetic provider, real queue and cron, paid closure','whatsapp':wa_checks,'status':'PASS','n8n_version':None if direct else subprocess.check_output([os.environ['AUTOMATION_TEST_N8N'],'--version'],text=True).strip().splitlines()[-1],'tests':['Hebrew PDF extraction','direct Odoo cron' if direct else 'n8n HTTP intake','same event replay', 'competing transaction' if direct else 'lost ACK retry without duplicate', 'native Gmail MIME parser',
                'browser Hebrew login/review/approval' if browser_checked else 'API approval (browser blocked)','work queue quote','zero customer debt','original PDF exact bytes/private',
                'missing token denied','paused source retryable','no browser JavaScript errors' if browser_checked else 'browser JS not tested', 'concurrent intake and approval reuse one client'],
                'browser':'PASS' if browser_checked else 'BLOCKED locally — CI must run browser',
                'external_gmail':'NOT CONNECTED — MIME/provider fixture only','data':'synthetic only'}
            (OUTPUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            print('PASS: intake → Odoo → approval; browser=' + ('PASS' if browser_checked else 'BLOCKED; API approval only'))
        finally:
            server.terminate();server.wait(timeout=30)

if __name__=='__main__':main()
