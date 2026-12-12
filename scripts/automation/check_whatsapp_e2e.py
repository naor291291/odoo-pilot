"""Called within the same disposable runtime as Gmail/n8n/browser acceptance."""
import base64
import copy
import hashlib
import hmac
import io
import json
import zipfile
from PIL import Image
import requests


def run(*, root, tmp, url, token, secret, original_pdf, call, n8n, trigger, lead, browser_approve=None):
    media_dir = tmp/'meta'; media_dir.mkdir(exist_ok=True)
    wa_url = url+'/field-automation/v1/whatsapp/pilot-whatsapp'
    headers = {'Authorization':'Bearer '+token}
    def event(message, signature=True):
        body = json.dumps({'object':'whatsapp_business_account','entry':[{'id':'synthetic-waba','changes':[
            {'field':'messages','value':{'metadata':{'phone_number_id':'987654000'},
             'contacts':[{'wa_id':'972501234567','profile':{'name':'לקוח אוטומציה סינתטי'}}], 'messages':[message]}}]}]},ensure_ascii=False).encode()
        sig='sha256='+hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
        return requests.post(url+'/field-work/whatsapp/webhook',data=body,
            headers={'Content-Type':'application/json','X-Hub-Signature-256':sig if signature else 'sha256=bad'},timeout=30)
    def prepare(raw, mime, media_id):
        digest = base64.b64encode(hashlib.sha256(raw).digest()).decode()
        meta={'id':media_id,'mime_type':mime,'sha256':digest,'file_size':len(raw),
              'url':'https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid='+media_id}
        (media_dir/(media_id+'.json')).write_text(json.dumps(meta));(media_dir/(media_id+'.bin')).write_bytes(raw)
        return {'id':media_id,'mime_type':mime,'sha256':digest}
    if n8n:
        nodes=copy.deepcopy(json.loads((root/'automations/n8n/workflows/whatsapp-intake.json').read_text())['nodes'])
        nodes[0]={'id':'wa-start','name':'Synthetic start','type':'n8n-nodes-base.manualTrigger','typeVersion':1,'position':[0,0],'parameters':{}}
        for node in nodes[1:]:
            node['parameters']['url']=wa_url
            node['credentials']['httpHeaderAuth']['id']='synthetic-intake-token'
        flow={'id':'synthetic-whatsapp-e2e','name':'Synthetic WhatsApp only','active':False,'nodes':nodes,
              'connections':{a['name']:{'main':[[{'node':b['name'],'type':'main','index':0}]]} for a,b in zip(nodes,nodes[1:])},'settings':{'executionOrder':'v1'}}
        path=tmp/'wa-workflow.json';path.write_text(json.dumps(flow,ensure_ascii=False))
        n8n(['import:workflow','--input='+str(path)])
    # Text creates a new work using the existing Gmail client's normalized phone.
    text='שם לקוח: לקוח אוטומציה סינתטי\nטלפון: 0501234567\nכתובת ביצוע: רחוב בדיקה 3\nתיאור העבודה: תיקון נוסף סינתטי'
    msg={'id':'wamid.synthetic-text','from':'972501234567','type':'text','text':{'body':text}}
    assert event(msg,False).status_code==403
    assert event(msg).status_code==200
    assert event(msg).status_code==200
    rows=call('field.automation.intake','search_read',[[['event_id','=',msg['id']]]],{'fields':['state','lead_id']})
    assert len(rows)==1 and rows[0]['state']=='pending' and not rows[0]['lead_id']
    # Same PDF delivered by Gmail and WhatsApp cannot create a duplicate work.
    pdf=prepare(original_pdf,'application/pdf','987654001');pdf['filename']='synthetic-hebrew.pdf'
    assert event({'id':'wamid.synthetic-pdf','from':'972501234567','type':'document','document':pdf}).status_code==200
    image=io.BytesIO();Image.new('RGB',(16,16),'white').save(image,format='PNG')
    photo=prepare(image.getvalue(),'image/png','987654002');photo['caption']=text
    assert event({'id':'wamid.synthetic-image','from':'972501234567','type':'image','image':photo}).status_code==200
    document=io.BytesIO()
    with zipfile.ZipFile(document,'w') as z:
        z.writestr('word/document.xml','<document><p>שם לקוח: לקוח אוטומציה סינתטי</p><p>טלפון: 0501234567</p><p>כתובת ביצוע: רחוב בדיקה 4</p><p>תיאור העבודה: מסמך בדיקה</p></document>')
    doc=prepare(document.getvalue(),'application/vnd.openxmlformats-officedocument.wordprocessingml.document','987654003');doc['filename']='synthetic.docx'
    assert event({'id':'wamid.synthetic-docx','from':'972501234567','type':'document','document':doc}).status_code==200
    if n8n:
        n8n(['execute','--id=synthetic-whatsapp-e2e'])
    else:
        trigger('whatsapp')
    # Original content never leaves Odoo through the processor API.
    assert requests.get(wa_url,headers=headers,timeout=10).json()==[]
    records=call('field.automation.intake','search_read',[[['channel','=','whatsapp']]],{'fields':['event_id','state','duplicate_id','transport_ready','lead_id']})
    assert len(records)==4 and all(r['transport_ready'] for r in records),records
    by_id={r['event_id']:r for r in records}
    item=by_id['wamid.synthetic-text'];call('field.automation.intake','action_approve',[[item['id']]])
    work=call('field.automation.intake','read',[[item['id']],['lead_id']])[0]['lead_id'][0]
    row=call('crm.lead','read',[[work],['partner_id','field_work_queue','field_customer_due']])[0]
    assert row['partner_id']==lead['partner_id'] and row['field_work_queue']=='quote' and row['field_customer_due']==0
    pdfitem=by_id['wamid.synthetic-pdf'];assert pdfitem['duplicate_id']
    call('field.automation.intake','write',[[pdfitem['id']],{'target_lead_id':lead['id']}])
    call('field.automation.intake','action_approve',[[pdfitem['id']]])
    photoitem=by_id['wamid.synthetic-image']
    call('field.automation.intake','write',[[photoitem['id']],{'target_lead_id':work}])
    call('field.automation.intake','action_approve',[[photoitem['id']]])
    files=call('ir.attachment','search_read',[[['res_model','=','crm.lead'],['res_id','=',work]]],{'fields':['datas','public']})
    assert len(files)==1 and base64.b64decode(files[0]['datas'])==image.getvalue() and not files[0]['public']
    doc_id=by_id['wamid.synthetic-docx']['id']
    if browser_approve:
        browser_approve(doc_id)
    else:
        call('field.automation.intake','action_approve',[[doc_id]])
    # Replaying a provider event after approval cannot produce another work.
    assert event(msg).status_code==200
    assert requests.get(wa_url,headers=headers,timeout=10).json()==[]
    source=call('field.automation.source','search',[[['code','=','pilot-whatsapp']]])
    call('field.automation.source','action_toggle',[source]);assert event(msg).status_code==503
    call('field.automation.source','action_toggle',[source])
    return ['signed webhook and replay','durable pending before approval','n8n WhatsApp processing' if n8n else 'Odoo WhatsApp cron',
            'Hebrew text/PDF/image/DOCX','Gmail-to-WhatsApp PDF dedup','existing customer by phone',
            'attach to existing work','original image bytes private','paused webhook retryable','no outbound messages']
