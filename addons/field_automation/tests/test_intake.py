import base64
import io
from reportlab.pdfgen.canvas import Canvas

from odoo import Command
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests import TransactionCase, tagged, new_test_user


def pdf_bytes():
    out = io.BytesIO()
    canvas = Canvas(out)
    canvas.drawString(40, 750, 'SYNTHETIC TEST QUOTE - NOT AN INVOICE')
    canvas.save()
    return out.getvalue()


def payload(event='synthetic-001'):
    return {'event_id': event, 'subject': 'בדיקה סינתטית — הצעת מחיר', 'sender': 'source@example.invalid',
            'text': 'שם לקוח: לקוח סינתטי\nטלפון: 0501234567\nמייל: synthetic@example.invalid\nכתובת ביצוע: רחוב בדיקה 1\nשם העבודה: תיקון בדיקה\nתיאור העבודה: החלפת ברז לבדיקה בלבד',
            'attachments': [{'name': 'synthetic.pdf', 'data': base64.b64encode(pdf_bytes()).decode()}]}


@tagged('post_install', '-at_install', 'automation_mvp')
class TestAutomationIntake(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ops = new_test_user(cls.env, login='intake_ops', groups='field_work_photos.group_field_dispatcher')
        cls.service = new_test_user(cls.env, login='intake_service', groups='field_automation.group_automation_service')
        # Service is not an interactive internal or portal account.
        cls.service.groups_id = [Command.set(cls.env.ref('field_automation.group_automation_service').ids)]
        cls.source = cls.env['field.automation.source'].create({'name': 'מקור סינתטי', 'code': 'test-mail',
                          'enabled': True, 'service_user_id': cls.service.id, 'company_id': cls.env.company.id})
        cls.Intake = cls.env['field.automation.intake'].with_user(cls.service).with_context(tracking_disable=True)

    def ingest(self, data=None):
        return self.Intake._ingest(self.source.with_env(self.Intake.env), data or payload())[0].with_user(self.ops)

    def test_end_to_end_creates_work_and_original_without_debt(self):
        data = payload()
        item = self.ingest(data)
        self.assertEqual(item.customer_name, 'לקוח סינתטי')
        self.assertEqual(item.state, 'review')
        action = item.action_approve()
        self.assertEqual(action['views'][0][0], self.env.ref('field_work_photos.view_field_workcard').id)
        lead = item.lead_id
        self.assertEqual(lead.field_work_queue, 'quote')
        self.assertEqual(lead.field_customer_due, 0)
        self.assertFalse(lead.field_document_history_ids)
        self.assertEqual(lead.partner_id.phone, '+972501234567')
        self.assertEqual(lead.field_site_address, 'רחוב בדיקה 1')
        attachment = self.env['ir.attachment'].search([('res_model', '=', 'crm.lead'), ('res_id', '=', lead.id)])
        self.assertEqual(len(attachment), 1)
        self.assertEqual(attachment.datas.decode(), data['attachments'][0]['data'])
        self.assertFalse(attachment.public)

    def test_event_replay_is_idempotent_and_conflict_rejected(self):
        data = payload()
        first = self.ingest(data)
        self.assertEqual(first.id, self.ingest(data).id)
        data['text'] += '\nchanged'
        with self.assertRaises(ValidationError):
            self.ingest(data)

    def test_approval_replay_creates_one_work(self):
        item = self.ingest()
        item.action_approve()
        lead = item.lead_id
        item.action_approve()
        self.assertEqual(item.lead_id, lead)

    def test_existing_customer_is_not_overwritten(self):
        customer = self.env['res.partner'].create({'name': 'שם קיים', 'phone': '+972501234567', 'street': 'כתובת קיימת'})
        item = self.ingest()
        item.action_approve()
        self.assertEqual(item.lead_id.partner_id, customer)
        self.assertEqual(customer.name, 'שם קיים')
        self.assertEqual(customer.street, 'כתובת קיימת')

    def test_ambiguous_customer_requires_choice(self):
        for name in ('לקוח א', 'לקוח ב'):
            self.env['res.partner'].create({'name': name, 'phone': '0501234567'})
        item = self.ingest()
        with self.assertRaises(ValidationError):
            item.action_approve()
        self.assertFalse(item.lead_id)

    def test_duplicate_pdf_different_email_cannot_duplicate_work(self):
        data = payload()
        first = self.ingest(data)
        data['event_id'] = 'synthetic-copy'
        second = self.ingest(data)
        self.assertEqual(second.duplicate_id, first)
        with self.assertRaises(ValidationError):
            second.action_approve()

    def test_missing_data_is_reviewed_then_completed(self):
        data = payload()
        data['text'] = 'שלום, נדרשת הצעה'
        item = self.ingest(data)
        self.assertEqual(item.state, 'error')
        with self.assertRaises(ValidationError):
            item.action_approve()
        item.write({'customer_name': 'השלמה', 'customer_phone': '0501234567',
                    'site_address': 'כתובת בדיקה', 'work_description': 'תיאור בדיקה'})
        item.action_approve()
        self.assertEqual(item.state, 'done')

    def test_invalid_pdf_never_creates_business_records(self):
        data = payload()
        data['attachments'][0]['data'] = base64.b64encode(b'not a pdf').decode()
        item = self.ingest(data)
        self.assertEqual(item.state, 'error')
        with self.assertRaises(ValidationError):
            item.action_approve()
        self.assertFalse(item.lead_id)

    def test_pause_blocks_ingest_and_pending_approval(self):
        item = self.ingest()
        self.source.enabled = False
        with self.assertRaises(ValidationError):
            self.ingest(payload('paused'))
        with self.assertRaises(ValidationError):
            item.action_approve()

    def test_service_cannot_approve_or_bypass_rpc(self):
        item = self.ingest().with_user(self.service)
        with self.assertRaises(AccessError):
            item.action_approve()
        with self.assertRaises(AccessError):
            item.write({'state': 'done'})
        with self.assertRaises(AccessError):
            self.Intake.create({'name': 'bypass', 'source_id': self.source.id, 'event_id': 'bypass'})
        for model in ('crm.lead', 'field.work.payment', 'res.users'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.service).check_access('create')

    def test_cross_company_and_other_source_are_isolated(self):
        item = self.ingest()
        other = new_test_user(self.env, login='other_service', groups='field_automation.group_automation_service')
        other.groups_id = [Command.set(self.env.ref('field_automation.group_automation_service').ids)]
        with self.assertRaises(AccessError):
            item.with_user(other).check_access('read')
        company = self.env['res.company'].create({'name': 'Synthetic other company'})
        stranger = self.env['res.partner'].create({'name': 'Other company client', 'company_id': company.id})
        with self.assertRaises(UserError):
            item.write({'partner_id': stranger.id})

    def test_portal_cannot_read_intake(self):
        item = self.ingest()
        portal = new_test_user(self.env, login='synthetic_intake_portal', groups='base.group_portal')
        with self.assertRaises(AccessError):
            item.with_user(portal).check_access('read')

    def test_edit_completed_and_delete_history_are_denied(self):
        item = self.ingest()
        item.action_approve()
        with self.assertRaises(ValidationError):
            item.write({'customer_name': 'changed'})
        with self.assertRaises(AccessError):
            item.unlink()

    def test_payload_rejects_financial_and_company_fields(self):
        data = payload()
        data['field_customer_due'] = 700
        with self.assertRaises(ValueError):
            self.ingest(data)

    def test_conflicting_hebrew_fields_are_not_selected(self):
        data = payload()
        data['text'] += '\nשם לקוח: לקוח אחר'
        item = self.ingest(data)
        self.assertFalse(item.customer_name)
        self.assertIn('סותרים', item.diagnostic)

    def test_used_source_cannot_be_reassigned(self):
        self.ingest()
        with self.assertRaises(ValidationError):
            self.source.write({'code': 'other-mail'})

    def test_privileged_service_is_rejected(self):
        self.service.groups_id = [Command.link(self.env.ref('field_work_photos.group_field_finance').id)]
        with self.assertRaises(ValidationError):
            self.source._check_source()

    def test_repeated_pdf_with_an_extra_attachment_is_flagged(self):
        data = payload('first-set')
        first = self.ingest(data)
        data['event_id'] = 'extended-set'
        data['attachments'].append({'name': 'extra.pdf', 'data': base64.b64encode(pdf_bytes()).decode()})
        second = self.ingest(data)
        self.assertEqual(second.duplicate_id, first)
        with self.assertRaises(ValidationError):
            second.action_approve()

    def test_automation_source_boundaries(self):
        item = self.ingest()
        item.action_approve()
        lead = item.lead_id
        original = self.env['ir.attachment'].search([('automation_origin_id', '=', item.id),
                                                      ('res_model', '=', 'crm.lead')])
        self.assertEqual(len(original), 1)
        self.assertTrue(lead.action_automation_originals())
        self.assertTrue(original.with_user(self.ops).validate_access(None))
        self.assertNotIn(item.source_text, ' '.join(str(m.body) for m in lead.sudo().message_ids))
        with self.assertRaises(AccessError):
            original.with_user(self.ops).write({'public': True})
        for role in ('group_field_contractor', 'group_restricted_operations'):
            group = 'field_work_photos.' + role
            if not self.env.ref(group, raise_if_not_found=False):
                continue
            user = new_test_user(self.env, login='isolation_' + role, groups=group)
            for record in (item, original, self.source):
                with self.assertRaises(AccessError), self.cr.savepoint():
                    record.with_user(user).check_access('read')
            with self.assertRaises(AccessError):
                original.with_user(user).validate_access(None)
            with self.assertRaises(AccessError):
                item.with_user(user).action_source_pdf()
            with self.assertRaises(AccessError):
                lead.with_user(user).action_automation_originals()

    def test_private_gmail_adapter_reuses_ingest_and_approval(self):
        from email.message import EmailMessage
        msg = EmailMessage()
        msg['From'] = 'sender@example.invalid'
        msg['Subject'] = 'הצעה'
        msg.set_content(payload()['text'])
        pdf = pdf_bytes()
        msg.add_attachment(pdf, maintype='application', subtype='pdf', filename='test.pdf')
        source = self.source.with_env(self.Intake.env)
        raw = msg.as_bytes()
        item, duplicate = source._process_mail_bytes('gmail-1',raw)
        self.assertFalse(duplicate)
        self.assertTrue(source._process_mail_bytes('gmail-1',raw)[1])
        item = item.with_user(self.ops)
        item.action_approve()
        self.assertEqual(item.lead_id.field_customer_due,0)
        self.assertEqual(item.lead_id.field_work_queue,'quote')
        self.assertEqual(base64.b64decode(item.original_payload['attachments'][0]['data']),pdf)
        with self.assertRaises(AccessError):
            self.source.with_user(self.ops)._process_mail_bytes('gmail-2',raw)
        msg.add_attachment(b'test',maintype='application',subtype='zip',filename='test.zip')
        with self.assertRaises(ValidationError):
            source._process_mail_bytes('gmail-3',msg.as_bytes())
