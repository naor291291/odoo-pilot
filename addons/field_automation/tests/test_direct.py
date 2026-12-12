import base64
from email.message import EmailMessage
import json
import os
from unittest.mock import patch
import requests
from odoo import Command
from odoo.tests import TransactionCase, tagged, new_test_user
from ..gmail import API, SCOPE, TOKEN


@tagged('post_install', '-at_install')
class TestDirect(TransactionCase):
    def setUp(self):
        super().setUp()
        service = new_test_user(self.env, login='direct_service', groups='field_automation.group_automation_service')
        service.groups_id = [Command.set(self.env.ref('field_automation.group_automation_service').ids)]
        self.src = self.env['field.automation.source'].create(dict(
            name='direct', code='mail', enabled=True, service_user_id=service.id))
        self.patch_env = patch.dict(os.environ, FIELD_DIRECT_INTAKE='1', FIELD_GMAIL_SOURCE='mail',
            FIELD_WORK_DELIVERY_DB=self.env.cr.dbname, FIELD_WORK_DELIVERY_COMPANY=str(self.src.company_id.id),
            FIELD_GMAIL_CLIENT_ID='fixture', FIELD_GMAIL_CLIENT_SECRET='fixture', FIELD_GMAIL_REFRESH_TOKEN='fixture',
            FIELD_GMAIL_ADDRESS='test@example.invalid', FIELD_GMAIL_LABEL_ID='Label_123')
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)

    def run_mail(self, *responses):
        def send(method, url, **kwargs):
            self.assertFalse(kwargs['allow_redirects'])
            if url == TOKEN:
                self.assertEqual(method, 'POST')
            else:
                self.assertTrue(url.startswith(API))
                self.assertEqual(method, 'GET')
            if url == API+'messages':
                self.assertEqual(kwargs['params']['labelIds'], 'Label_123')
            value = next(queue)
            if isinstance(value, Exception):
                raise value
            res = requests.Response()
            res.status_code = value if isinstance(value, int) else 200
            res._content = json.dumps(value).encode()
            res._content_consumed = True
            return res
        queue = iter(responses)
        with patch('requests.Session.request', side_effect=send):
            self.src._cron_direct('email')
        self.assertFalse(list(queue))

    token = {'scope': SCOPE, 'access_token':'fake', 'token_type':'Bearer'}
    profile = {'emailAddress':'test@example.invalid'}
    page = {'messages':[{'id':'abc123'}]}

    def test_closed_and_scope(self):
        self.assertFalse(self.env.ref('field_automation.cron_direct_email').active)
        self.assertFalse(self.env.ref('field_automation.cron_direct_whatsapp').active)
        with patch.dict(os.environ, FIELD_DIRECT_INTAKE='0'):
            self.run_mail()
        with patch.dict(os.environ, FIELD_GMAIL_LABEL_ID='INBOX'):
            self.run_mail()
        self.assertTrue(self.src.poll_after)
        self.src.write({'poll_after':False})
        self.run_mail(dict(self.token,scope=SCOPE+' extra'))
        self.assertTrue(self.src.poll_error)
        self.src.write({'poll_after':False})
        self.run_mail(self.token, {'emailAddress':'wrong@example.invalid'})
        self.assertTrue(self.src.poll_error)

    def test_disconnect_retry_atomic_ack(self):
        self.run_mail(400)
        self.assertEqual(self.src.poll_attempts, 1)
        self.run_mail()
        self.src.write({'poll_after':False})
        self.run_mail(self.token,self.profile,requests.Timeout('private-secret'))
        self.assertNotIn('private-secret',self.src.poll_error)
        self.assertEqual(self.src.poll_attempts, 2)
        self.src.write({'poll_after':False})
        msg = EmailMessage()
        msg['From']='fake@example.invalid'
        msg.set_content('שם לקוח: לקוח בדיקה')
        record = dict(id='abc123',labelIds=['Label_123'],raw=base64.urlsafe_b64encode(msg.as_bytes()).decode())
        with self.assertRaises(RuntimeError), self.env.cr.savepoint():
            self.run_mail(self.token,self.profile,self.page,record)
            self.assertEqual(len(self.src.intake_ids),1)
            raise RuntimeError('rollback')
        self.assertFalse(self.src.intake_ids)
        self.run_mail(self.token,self.profile,self.page,record)
        self.run_mail(self.token,self.profile,self.page)
        self.assertEqual(self.src.intake_ids.event_id,'abc123')
        self.assertFalse(self.src.poll_error)

    def test_bad_mail_and_pages(self):
        self.run_mail(self.token,self.profile,self.page,dict(id='abc123',labelIds=[],raw='?'))
        self.assertFalse(self.src.poll_failed)
        self.run_mail(self.token,self.profile,self.page,dict(id='abc123',labelIds=['Label_123'],raw='?'))
        self.assertTrue(self.src.poll_failed)
        self.assertFalse(self.src.intake_ids)
        self.run_mail(self.token,self.profile,dict(self.page,nextPageToken='next'))
        self.assertEqual(self.src.poll_page,'next')
        self.run_mail(self.token,self.profile,400)
        self.assertFalse(self.src.poll_page)

    def test_scheduler_only_claims_direct_jobs(self):
        from odoo.addons.base.models.ir_cron import ir_cron as IrCron
        scheduler = self.env.registry['ir.cron']
        with patch.dict(os.environ, FIELD_INTAKE_ONLY_CRON='1'), patch.object(IrCron, '_process_job') as process:
            for name in ('field_work_photos.cron_field_document_delivery',
                         'field_automation.cron_direct_email','field_automation.cron_direct_whatsapp'):
                scheduler._process_job(None, self.env.cr, {'id':self.env.ref(name).id})
            self.assertEqual(process.call_count,2)
            self.assertEqual(process.call_args_list[0].args[-1]['id'], self.env.ref('field_automation.cron_direct_email').id)

    def test_attachment_bounds_and_no_redirect(self):
        msg = EmailMessage()
        msg.set_content('בדיקת חריגה')
        for _ in range(4):
            msg.add_attachment(b'test',maintype='application',subtype='pdf')
        self.run_mail(self.token,self.profile,self.page, dict(id='abc123',labelIds=['Label_123'],
                      raw=base64.urlsafe_b64encode(msg.as_bytes()).decode()))
        self.assertTrue(self.src.poll_failed)
        self.assertFalse(self.src.intake_ids)
        self.run_mail(302)
        self.assertTrue(self.src.poll_after)
