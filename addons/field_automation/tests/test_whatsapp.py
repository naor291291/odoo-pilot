import base64
import hashlib
import io
from unittest.mock import patch
from PIL import Image
from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged, new_test_user
from .test_intake import payload, pdf_bytes
from ..media import decode_file
from ..whatsapp import fetch_media


@tagged('post_install', '-at_install', 'automation_mvp')
class TestAutomationWhatsApp(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ops = new_test_user(cls.env, login='wa_ops', groups='field_work_photos.group_field_dispatcher')
        cls.service = new_test_user(cls.env, login='wa_service', groups='field_automation.group_automation_service')
        cls.service.groups_id = [Command.set(cls.env.ref('field_automation.group_automation_service').ids)]
        cls.source = cls.env['field.automation.source'].create({'name':'WhatsApp synthetic','code':'test-wa',
            'enabled':True,'channel':'whatsapp','phone_number_id':'123456','service_user_id':cls.service.id})
        cls.Intake = cls.env['field.automation.intake'].with_user(cls.service).with_context(tracking_disable=True)

    def enqueue(self, message=None):
        message = message or {'id':'wamid.synthetic','from':'972501234567','type':'text','text':{'body':payload()['text']}}
        return self.Intake._enqueue_whatsapp(self.source.with_env(self.Intake.env), message)

    def test_pending_then_extraction_then_approval(self):
        item = self.enqueue()
        self.assertEqual(item.state, 'pending')
        with self.assertRaises(ValidationError):
            item.with_user(self.ops).action_approve()
        item._process_whatsapp()
        self.assertEqual(item.state, 'review')
        item = item.with_user(self.ops)
        item.action_approve()
        self.assertEqual(item.lead_id.field_work_queue, 'quote')
        self.assertEqual(item.lead_id.field_customer_due, 0)
        note = self.env['mail.message'].search([('model','=','crm.lead'),('res_id','=',item.lead_id.id)],order='id desc',limit=1)
        self.assertNotIn('שם לקוח', note.body)
        self.assertIn('שם לקוח', item.source_text)

    def test_event_replay_and_conflicting_body(self):
        first = self.enqueue()
        self.assertEqual(self.enqueue(), first)
        bad = {'id':'wamid.synthetic','from':'972501234567','type':'text','text':{'body':'changed'}}
        with self.assertRaises(ValidationError): self.enqueue(bad)

    def test_cross_channel_same_text_requires_existing_work(self):
        mail = self.env['field.automation.source'].create({'name':'mail','code':'test-mail-wa','enabled':True,'service_user_id':self.service.id})
        data = payload('mail-wa'); data['attachments'] = []
        first,_ = self.Intake._ingest(mail.with_env(self.Intake.env), data)
        first = first.with_user(self.ops)
        first.action_approve()
        item = self.enqueue(); item._process_whatsapp()
        self.assertEqual(item.duplicate_id, first)
        with self.assertRaises(ValidationError): item.with_user(self.ops).action_approve()
        item.with_user(self.ops).write({'target_lead_id': first.lead_id.id})
        item = item.with_user(self.ops)
        item.action_approve()
        self.assertEqual(item.lead_id, first.lead_id)

    def test_cross_channel_pdf_dedup_with_distinct_service_accounts(self):
        other = new_test_user(self.env, login='mail_service_cross', groups='field_automation.group_automation_service')
        other.groups_id = [Command.set(self.env.ref('field_automation.group_automation_service').ids)]
        mail = self.env['field.automation.source'].create({'name':'mail','code':'test-mail-cross','enabled':True,'service_user_id':other.id})
        data = payload(); raw=base64.b64decode(data['attachments'][0]['data'])
        first,_ = self.env['field.automation.intake'].with_user(other).with_context(tracking_disable=True)._ingest(mail.with_user(other),data)
        item=self.enqueue({'id':'wamid.pdf','from':'972501234567','type':'document','document':{'id':'77','mime_type':'application/pdf','filename':'test.pdf','caption':payload()['text']}})
        with patch('odoo.addons.field_automation.models.whatsapp.fetch_media',return_value=raw): item._process_whatsapp()
        self.assertEqual(item.duplicate_id.id, first.id)

    def test_image_original_and_manual_completion(self):
        output=io.BytesIO();Image.new('RGB',(8,8),'white').save(output,format='PNG');raw=output.getvalue()
        item=self.enqueue({'id':'wamid.image','from':'972501234567','type':'image','image':{'id':'88','mime_type':'image/png','caption':payload()['text']}})
        with patch('odoo.addons.field_automation.models.whatsapp.fetch_media',return_value=raw): item._process_whatsapp()
        self.assertTrue(item.transport_ready)
        item=item.with_user(self.ops)
        item.action_approve()
        file=self.env['ir.attachment'].search([('res_model','=','crm.lead'),('res_id','=',item.lead_id.id)])
        self.assertEqual(base64.b64decode(file.datas),raw)
        self.assertFalse(file.public)

    def test_media_failure_bounded_retry_and_operator_reset(self):
        item=self.enqueue({'id':'wamid.fail','from':'972501234567','type':'document','document':{'id':'77','mime_type':'application/pdf'}})
        with patch('odoo.addons.field_automation.models.whatsapp.fetch_media',side_effect=ValueError('secret URL must not leak')) as fetch:
            for _ in range(5): item._process_whatsapp()
            self.assertEqual(fetch.call_count,3)
        self.assertNotIn('secret', item.diagnostic)
        self.assertFalse(item.transport_ready)
        item.with_user(self.ops).action_retry()
        self.assertEqual(item.processing_attempts,0)
        self.assertEqual(item.state,'pending')

    def test_unsupported_document_no_work(self):
        item=self.enqueue({'id':'wamid.exe','from':'972501234567','type':'document','document':{'id':'77','mime_type':'application/x-msdownload'}})
        item._process_whatsapp()
        self.assertFalse(item.transport_ready)
        with self.assertRaises(ValidationError): item.with_user(self.ops).action_approve()

    def test_existing_work_customer_mismatch_denied(self):
        item=self.enqueue();item._process_whatsapp()
        partner=self.env['res.partner'].create({'name':'Other','phone':'+972509999999'})
        lead=self.env['crm.lead'].create({'name':'Other work','is_field_service':True,'partner_id':partner.id})
        item.with_user(self.ops).write({'target_lead_id':lead.id})
        with self.assertRaises(ValidationError):item.with_user(self.ops).action_approve()

    def test_pause_and_service_cannot_approve(self):
        item=self.enqueue();self.source.enabled=False
        with self.assertRaises(ValidationError):item._process_whatsapp()
        with self.assertRaises(AccessError):item.action_approve()

    def test_media_url_and_hash_validation(self):
        raw=pdf_bytes();digest=base64.b64encode(hashlib.sha256(raw).digest()).decode()
        media={'id':'77','sha256':digest,'mime_type':'application/pdf'}
        import json
        meta={'id':'77','sha256':digest,'mime_type':'application/pdf','file_size':len(raw),'url':'https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=77'}
        with patch('odoo.addons.field_automation.whatsapp._read',side_effect=[json.dumps(meta).encode(),raw]):
            self.assertEqual(fetch_media(media,'synthetic','v25.0','123456'),raw)
        for url in ('http://127.0.0.1/x','https://lookaside.fbsbx.com.evil.invalid/x','https://user:pass@lookaside.fbsbx.com/x'):
            meta['url']=url
            with patch('odoo.addons.field_automation.whatsapp._read',return_value=json.dumps(meta).encode()) as fetch:
                with self.assertRaises(ValueError):fetch_media(media,'synthetic','v25.0','123456')
                self.assertEqual(fetch.call_count,1)

    def test_image_and_text_file_validation(self):
        raw='שם לקוח: בדיקה'.encode()
        self.assertEqual(decode_file({'name':'test.txt','data':base64.b64encode(raw).decode()},True)[2],raw.decode())
        with self.assertRaises(Exception):decode_file({'name':'fake.png','data':base64.b64encode(b'<script>bad</script>').decode()})

    def test_hash_tamper_and_phone_scope(self):
        import json
        raw=pdf_bytes();digest=base64.b64encode(hashlib.sha256(raw).digest()).decode()
        meta={'id':'77','sha256':digest,'mime_type':'application/pdf','file_size':len(raw),'url':'https://lookaside.fbsbx.com/attachment'}
        media={'id':'77','sha256':base64.b64encode(b'x'*32).decode(),'mime_type':'application/pdf'}
        with patch('odoo.addons.field_automation.whatsapp._read',side_effect=[json.dumps(meta).encode(),raw]) as fetch:
            with self.assertRaises(ValueError):fetch_media(media,'synthetic','v25.0','123456')
            self.assertIn('?phone_number_id=123456',fetch.call_args_list[0].args[0])

    def test_docx_external_links_and_zip_bomb_denied(self):
        import zipfile
        for filename,content in [('word/_rels/document.xml.rels','<Relationships><Relationship TargetMode="External" Target="file:///etc/passwd"/></Relationships>'),('word/vbaProject.bin','macro')]:
            out=io.BytesIO()
            with zipfile.ZipFile(out,'w') as archive:
                archive.writestr('word/document.xml','<document>test</document>')
                archive.writestr(filename,content)
            with self.assertRaises(ValueError):decode_file({'name':'blocked.docx','data':base64.b64encode(out.getvalue()).decode()})
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('word/document.xml',b'x'*(8*1024*1024+1))
        with self.assertRaises(ValueError):decode_file({'name':'bomb.docx','data':base64.b64encode(out.getvalue()).decode()})

    def test_service_privilege_escalation_disables_intake(self):
        self.service.groups_id=[Command.link(self.env.ref('field_work_photos.group_field_dispatcher').id)]
        with self.assertRaises(ValidationError):self.enqueue()

    def test_cross_channel_email_vs_phone_customer_match(self):
        partner=self.env['res.partner'].create({'name':'לקוח סינתטי','phone':'+972501234567','email':'synthetic@example.invalid'})
        mail=self.env['field.automation.source'].create({'name':'mail','code':'test-identity-mail','enabled':True,'service_user_id':self.service.id})
        data=payload('email-identity');data['attachments']=[];data['text']=data['text'].replace('טלפון: 0501234567\n','')
        first,_=self.Intake._ingest(mail.with_env(self.Intake.env),data)
        first.with_user(self.ops).action_approve()
        message={'id':'wamid.identity','from':'972501234567','type':'text','text':{'body':payload()['text'].replace('מייל: synthetic@example.invalid\n','')}}
        item=self.enqueue(message);item._process_whatsapp()
        with self.assertRaises(ValidationError):item.with_user(self.ops).action_approve()
        item.with_user(self.ops).write({'target_lead_id':first.with_user(self.ops).lead_id.id})
        item.with_user(self.ops).action_approve()

    def test_new_source_same_phone_rejected(self):
        with self.assertRaises(Exception), self.env.cr.savepoint():
            self.env['field.automation.source'].create({'name':'duplicate','code':'wa-duplicate','enabled':True,
                'channel':'whatsapp','phone_number_id':self.source.phone_number_id,'service_user_id':self.service.id})

    def test_private_odoo_worker_drains_once(self):
        item = self.enqueue()
        source = self.source.with_env(self.Intake.env)
        self.assertEqual(source._process_next_whatsapp(), item)
        self.assertFalse(source._process_next_whatsapp())
        self.assertEqual(item.state, 'review')
        with self.assertRaises(AccessError):
            self.source.with_user(self.ops)._process_next_whatsapp()
