import base64
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .test_intake import pdf_bytes
from ..models import outbound


@tagged('post_install', '-at_install')
class TestNotice(TransactionCase):
    def setUp(self):
        super().setUp()
        self.owner = new_test_user(self.env, login='notice_owner', groups=outbound.FIN)
        self.worker = new_test_user(self.env, login='notice_worker', groups='field_work_photos.group_field_contractor')
        self.ops = new_test_user(self.env, login='notice_ops', groups=outbound.OPS)
        for u in (self.owner, self.worker):
            u.partner_id.mobile = '0500000000'
        self.rules = self.env['field.automation.notice'].create([
            dict(event=kind, enabled=True, owner_id=self.owner.id, opted_users=[Command.set([self.owner.id,self.worker.id])])
            for kind, _ in outbound.EVENTS])
        partner = self.env['res.partner'].create(dict(name='Synthetic', mobile='0500000000'))
        self.lead = self.env['crm.lead'].with_user(self.owner).create(dict(
            is_field_service=True, name='בדיקה', partner_id=partner.id, phone='0500000000',
            field_site_address='בדיקה', field_work_description='בדיקה', field_sale_amount=700,
            field_contractor_id=self.worker.id, field_visit_at=fields.Datetime.now(),
            field_whatsapp_opt_in=True, field_travel_consent=True))
        self.attempts = self.env['field.work.delivery.attempt']
        for key, val in [('company_enabled',True),('channel_mode','test'),('setting','972500000000')]:
            mock = patch.object(outbound.provider,key,return_value=val)
            mock.start()
            self.addCleanup(mock.stop)

    def events(self, kind):
        return self.attempts.search([('lead_id','=',self.lead.id),('notice_event','=',kind)])

    def test_dispatch_review_and_travel(self):
        lead = self.lead
        lead.action_workcard_dispatch()
        lead.action_notify_travel()
        lead.action_notify_travel()
        with patch.object(outbound,'send_event',return_value='wamid.synthetic') as send:
            for kind in ('dispatch','travel'):
                row = self.events(kind)
                self.assertEqual(len(row),1)
                self.assertEqual(row._deliver()[0],'accepted')
            self.assertEqual(send.call_count,2)
        lead.field_travel_consent = False
        self.assertEqual(self.events('travel')._deliver()[0],'superseded')
        buf = BytesIO()
        Image.new('RGB',(8,8),'blue').save(buf,'PNG')
        photo = base64.b64encode(buf.getvalue())
        lead.write(dict(field_report_before_image=photo,field_report_after_image=photo,field_visit_summary='בדיקה'))
        lead.action_submit_field_report()
        self.assertIn(self.owner.id, lead.sudo().activity_ids.user_id.ids)
        with patch.object(outbound,'send_event',side_effect=TimeoutError):
            self.assertEqual(self.events('review')._deliver()[0],'unknown')
        self.rules.filtered(lambda r:r.event=='review').enabled = False
        self.assertEqual(self.events('review')._deliver()[0],'superseded')

    def test_receipt_permissions_and_retry(self):
        doc = self.env['field.work.document'].with_user(self.owner).create(dict(
            lead_id=self.lead.id,kind='receipt',number='TEST-1',amount=50,
            pdf=base64.b64encode(pdf_bytes()),filename='test.pdf'))
        with self.assertRaises(AccessError):
            doc.with_user(self.ops).action_send_billing()
        doc.action_send_billing()
        doc.action_send_billing()
        row = self.events('billing')
        self.assertEqual(len(row),1)
        with patch.object(outbound.provider,'send_whatsapp',return_value='wamid.demo'):
            self.assertEqual(row._deliver()[0],'accepted')
        row.status='unknown'
        with self.assertRaises(ValidationError):
            row.with_user(self.owner).action_retry_delivery()
        row.status='failed'
        row.with_user(self.owner).action_retry_delivery()
        row.with_user(self.owner).action_retry_delivery()
        self.assertEqual(len(self.events('billing')),2)
        with self.assertRaises(AccessError):
            row.with_user(self.worker).check_access('read')
        with self.assertRaises(AccessError):
            self.rules.with_user(self.ops).write({'enabled':False})

    def test_queued_notice_does_not_follow_a_changed_customer(self):
        self.lead.action_workcard_dispatch()
        self.lead.action_notify_travel()
        partner = self.env['res.partner'].create(dict(name='Second synthetic customer', mobile='0500000001'))
        self.lead.write({'partner_id': partner.id})
        self.assertFalse(self.lead.field_travel_consent)
        self.assertFalse(self.lead.field_whatsapp_opt_in)
        with patch.object(outbound, 'send_event') as send:
            self.assertEqual(self.events('travel')._deliver()[0], 'superseded')
            send.assert_not_called()

    def test_restricted_staff_cannot_recover_billing_content(self):
        group = 'field_work_photos.group_restricted_operations'
        if not self.env.ref(group, raise_if_not_found=False):
            self.skipTest('requires business controls')
        clerk = new_test_user(self.env, login='restricted_notice_test', groups=group)
        doc = self.env['field.work.document'].with_user(self.owner).create(dict(
            lead_id=self.lead.id,kind='invoice',number='PRIVATE-1',amount=700,
            pdf=base64.b64encode(pdf_bytes()),filename='private.pdf'))
        doc.action_send_billing()
        row = self.events('billing')
        self.assertEqual(len(row),1)
        for user in (clerk,self.worker):
            with self.assertRaises(AccessError):
                row.with_user(user).read(['document_number','message'])
            with self.assertRaises(AccessError):
                row.with_user(user).action_retry_delivery()
            with self.assertRaises(AccessError):
                doc.with_user(user).action_send_billing()
