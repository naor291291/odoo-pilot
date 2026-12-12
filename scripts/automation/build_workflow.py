"""Build a reviewable, inactive n8n Community workflow. Contains no credentials."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
NODES = [
 {'id':'poll','name':'בדיקת מייל כל חמש דקות','type':'n8n-nodes-base.scheduleTrigger','typeVersion':1.2,'position':[0,0],
  'parameters':{'rule':{'interval':[{'field':'minutes','minutesInterval':5}]}}},
 {'id':'gmail','name':'מיילים שטרם נקלטו','type':'n8n-nodes-base.gmail','typeVersion':2.1,'position':[240,0],
  'parameters':{'resource':'message','operation':'getAll','returnAll':False,'limit':10,'simple':False,
                'filters':{'q':'label:CRM-Automation -label:CRM-Imported'},'options':{'downloadAttachments':True}},
  'credentials':{'gmailOAuth2':{'id':'CONFIGURE_GMAIL_CREDENTIAL','name':'CRM intake mailbox'}}},
 {'id':'normalize','name':'הכנת הודעה וקובצי מקור','type':'n8n-nodes-base.code','typeVersion':2,'position':[480,0],
  'parameters':{'jsCode':(ROOT/'automations/n8n/normalize-email.js').read_text()}},
 {'id':'odoo','name':'קליטה מאומתת ב־Odoo','type':'n8n-nodes-base.httpRequest','typeVersion':4.2,'position':[720,0],
  'parameters':{'method':'POST','url':'https://CONFIGURE_ODOO_HOST/field-automation/v1/email/pilot-mail',
                'authentication':'genericCredentialType','genericAuthType':'httpHeaderAuth','sendBody':True,
                'specifyBody':'json','jsonBody':'={{ JSON.stringify($json) }}','options':{'timeout':30000}},
  'credentials':{'httpHeaderAuth':{'id':'CONFIGURE_ODOO_CREDENTIAL','name':'Odoo intake bearer'}},
  'retryOnFail':True,'maxTries':3,'waitBetweenTries':5000},
 {'id':'ack','name':'סימון נקלט רק לאחר אישור Odoo','type':'n8n-nodes-base.gmail','typeVersion':2.1,'position':[960,0],
  'parameters':{'resource':'message','operation':'addLabels',
                'messageId':"={{ $('הכנת הודעה וקובצי מקור').item.json.event_id }}",'labelIds':['CONFIGURE_IMPORTED_LABEL_ID']},
  'credentials':{'gmailOAuth2':{'id':'CONFIGURE_GMAIL_CREDENTIAL','name':'CRM intake mailbox'}}},
]
workflow={'id':'field-mail-intake-mvp','name':'קליטת מייל ל־CRM — אישור אנושי','active':False,'nodes':NODES,
 'connections':{a['name']:{'main':[[{'node':b['name'],'type':'main','index':0}]]} for a,b in zip(NODES,NODES[1:])},
 'settings':{'executionOrder':'v1','saveDataSuccessExecution':'none','saveDataErrorExecution':'none','saveExecutionProgress':False,
             'saveManualExecutions':False,'executionTimeout':120},'pinData':{},'tags':[]}
(ROOT/'automations/n8n/workflows/mail-intake.json').write_text(json.dumps(workflow,ensure_ascii=False,indent=2)+'\n')

# Generated deployment bundle; one canonical workflow source, checked for drift in CI.
bundle = ROOT/'deploy/n8n/workflows'
bundle.mkdir(parents=True, exist_ok=True)
(bundle/'mail-intake.json').write_text(json.dumps(workflow,ensure_ascii=False,indent=2)+'\n')

# Meta callbacks terminate at the existing signature-verified Odoo controller.
# n8n sees only intake IDs/states; Graph media credentials and customer content stay in Odoo.
wa_nodes = [
 {'id':'poll-wa','name':'עיבוד WhatsApp כל דקה','type':'n8n-nodes-base.scheduleTrigger','typeVersion':1.2,'position':[0,0],
  'parameters':{'rule':{'interval':[{'field':'minutes','minutesInterval':1}]}}},
 {'id':'pending-wa','name':'הודעות WhatsApp שממתינות לעיבוד','type':'n8n-nodes-base.httpRequest','typeVersion':4.2,'position':[250,0],
  'parameters':{'method':'GET','url':'https://CONFIGURE_ODOO_HOST/field-automation/v1/whatsapp/pilot-whatsapp',
                'authentication':'genericCredentialType','genericAuthType':'httpHeaderAuth','options':{'timeout':30000}},
  'credentials':{'httpHeaderAuth':{'id':'CONFIGURE_WHATSAPP_INTAKE_CREDENTIAL','name':'Odoo WhatsApp intake bearer'}}},
 {'id':'process-wa','name':'חילוץ מאובטח והכנה לאישור','type':'n8n-nodes-base.httpRequest','typeVersion':4.2,'position':[500,0],
  'parameters':{'method':'POST','url':'https://CONFIGURE_ODOO_HOST/field-automation/v1/whatsapp/pilot-whatsapp',
                'authentication':'genericCredentialType','genericAuthType':'httpHeaderAuth','sendBody':True,
                'specifyBody':'json','jsonBody':'={{ JSON.stringify({id: $json.id}) }}','options':{'timeout':60000}},
  'credentials':{'httpHeaderAuth':{'id':'CONFIGURE_WHATSAPP_INTAKE_CREDENTIAL','name':'Odoo WhatsApp intake bearer'}},
  'retryOnFail':True,'maxTries':3,'waitBetweenTries':5000},
]
wa={'id':'field-whatsapp-intake-mvp','name':'קליטת WhatsApp ל־CRM — אישור אנושי','active':False,'nodes':wa_nodes,
 'connections':{a['name']:{'main':[[{'node':b['name'],'type':'main','index':0}]]} for a,b in zip(wa_nodes,wa_nodes[1:])},
 'settings':{'executionOrder':'v1','saveDataSuccessExecution':'none','saveDataErrorExecution':'none','saveExecutionProgress':False,
             'saveManualExecutions':False,'executionTimeout':600},'pinData':{},'tags':[]}
for path in (ROOT/'automations/n8n/workflows/whatsapp-intake.json',bundle/'whatsapp-intake.json'):
    path.write_text(json.dumps(wa,ensure_ascii=False,indent=2)+'\n')
