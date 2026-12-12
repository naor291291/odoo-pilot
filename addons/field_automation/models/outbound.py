"""Transactional notification requests. Only the existing delivery cron contacts Meta."""
import base64
import hashlib
import re

import requests
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.field_work_photos.models import field_delivery_provider as provider

FIN = 'field_work_photos.group_field_finance'
OPS = 'field_work_photos.group_field_dispatcher'
EVENTS = [('dispatch', 'אישור שיבוץ לקבלן'), ('review', 'דיווח לאישור הבעלים'),
          ('travel', 'הטכנאי בדרך'), ('billing', 'מסמך כספי ללקוח')]
LABELS = dict(EVENTS)


class Rule(models.Model):
    _name = 'field.automation.notice'
    _description = 'כלל שליחת הודעות'
    _rec_name = 'event'
    _inherit = ['mail.thread']

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    event = fields.Selection(EVENTS, required=True, string='אירוע')
    enabled = fields.Boolean('פעיל', tracking=True, default=False)
    owner_id = fields.Many2one('res.users', string='בעלים לקבלת התראה')
    opted_users = fields.Many2many('res.users', string='נמענים פנימיים וקבלנים שאישרו WhatsApp')
    _sql_constraints = [('one_rule', 'unique(company_id,event)', 'כבר קיים כלל לאירוע בחברה זו.')]

    @api.constrains('owner_id', 'company_id', 'event', 'enabled', 'opted_users')
    def _validate_owner(self):
        for rule in self:
            if rule.enabled and rule.event == 'review' and not rule._owner():
                raise ValidationError('בחרו בעלים פעיל בחברה עם הרשאות כספים.')
            if any(rule.company_id not in user.company_ids for user in rule.opted_users):
                raise ValidationError('נמען אינו שייך לחברה.')

    def _owner(self):
        user = self.owner_id
        return user if user.active and self.company_id in user.company_ids and user.has_group(FIN) else self.env['res.users']

    def write(self, vals):
        if {'event', 'company_id'} & vals.keys():
            raise ValidationError('סוג האירוע והחברה קבועים. השהו כלל שאינו נדרש.')
        return super().write(vals)


class Lead(models.Model):
    _inherit = 'crm.lead'
    field_travel_consent = fields.Boolean('הלקוח אישר הודעת יציאה בוואטסאפ', copy=False, groups=OPS)

    def write(self, vals):
        if 'partner_id' in vals and any(l.partner_id.id != vals['partner_id'] for l in self.filtered('is_field_service')):
            vals = dict(vals, field_travel_consent=False, field_whatsapp_opt_in=False)
        return super().write(vals)

    def _notice_rule(self, event):
        self.ensure_one()
        return self.env['field.automation.notice'].sudo().search([
            ('company_id', '=', self.company_id.id), ('event', '=', event), ('enabled', '=', True)], limit=1)

    def _notice_target(self, rule):
        if rule.event == 'billing':
            return self._delivery_recipient('whatsapp')
        if rule.event == 'travel':
            return provider.phone_digits(self.partner_id.mobile or self.partner_id.phone) if self.field_travel_consent else ''
        user = rule._owner() if rule.event == 'review' else self.field_contractor_id
        if not user or not user.active or self.company_id not in user.company_ids or user not in rule.opted_users:
            return ''
        if rule.event == 'dispatch' and not (user.share and user.has_group('field_work_photos.group_field_contractor')):
            return ''
        return provider.phone_digits(user.partner_id.mobile or user.partner_id.phone)

    def _notice_signature(self, event, doc):
        if event == 'billing':
            return hashlib.sha256(base64.b64decode(doc.with_context(bin_size=False).pdf or b'')).hexdigest()
        task = self.field_task_ids
        return hashlib.sha256(str((event, self.partner_id.id, task.id, self.field_contractor_id.id,
                                   self.field_worker_id.id, self.field_visit_at,
                                   task.field_submitted_at if event == 'review' else None)).encode()).hexdigest()

    def _queue_notice(self, event, doc=None, retry=None):
        self.ensure_one()
        rule = self._notice_rule(event)
        if not rule:
            if event in ('billing', 'travel') or retry:
                raise ValidationError('האוטומציה כבויה. פנו למנהל האוטומציות.')
            return
        mode = provider.channel_mode('whatsapp')
        target = self._notice_target(rule)
        digest = self._notice_signature(event, doc)
        kind = doc.kind if doc else event
        number = doc.number if doc else str(self.id)
        key = hashlib.sha256(f'{kind}:whatsapp:{number}:{digest}'.encode()).hexdigest()
        attempts = self.env['field.work.delivery.attempt'].sudo().with_context({})
        if retry:
            if digest != retry.document_digest or retry.delivery_mode not in (False, mode) or (
                    retry.recipient and retry.recipient != target):
                raise ValidationError('הנתונים השתנו. בדקו את הנמען והמסמך לפני שליחה.')
            key = f'retry:{retry.id}'
        existing = attempts.search([('lead_id', '=', self.id), ('delivery_key', '=', key)],limit=1)
        if existing:
            if existing.status == 'superseded' and not existing.notice_event and event == 'billing':
                key = 'manual:' + key
                if attempts.search_count([('lead_id','=',self.id),('delivery_key','=',key)]):
                    return
            else:
                return
        if event == 'review' and not retry and rule._owner():
            self.with_context(mail_activity_quick_update=True).activity_schedule('mail.mail_activity_data_todo', user_id=rule.owner_id.id,
                                   summary='דיווח ביצוע ממתין לאישור')
        ready = target and mode in ('live', 'test') and provider.company_enabled(self.env, self.company_id)
        attempts.create(dict(lead_id=self.id, company_id=self.company_id.id, document_kind=kind,
                             notice_event=event, notice_document_id=doc.id if doc else False,
                             document_number=number, channel='whatsapp', delivery_key=key,
                             document_digest=digest, recipient=target or False,
                             delivery_mode=mode if mode in ('test', 'live') else False,
                             message=LABELS[event], status='queued' if ready else 'failed',
                             result_note=False if ready else 'בדקו הגדרות ספק, מספר והסכמה לשליחה.'))

    def _create_delivery_attempt(self, kind, channel, number, digest, key):
        # A configured billing rule (even paused) owns manual WhatsApp delivery.
        # Retain legacy email, quotations and unconfigured company behaviour.
        if kind == 'invoice' and channel == 'whatsapp' and self.env['field.automation.notice'].sudo().search_count([
                ('company_id','=',self.company_id.id), ('event','=','billing')]):
            return self.env['field.work.delivery.attempt']
        return super()._create_delivery_attempt(kind, channel, number, digest, key)

    def _ensure_field_task(self):
        new = self.filtered(lambda lead: not lead.field_task_ids)
        result = super()._ensure_field_task()
        for lead in new.sudo().filtered('field_contractor_id'):
            lead._queue_notice('dispatch')
        return result

    def action_notify_travel(self):
        self.ensure_one()
        self._require_dispatcher()
        self._lock_collection()
        if not self.field_task_ids or self.field_task_ids.field_review_state not in ('draft', 'changes_requested'):
            raise ValidationError('נדרשת עבודה משובצת שטרם הוגשה.')
        self.sudo()._queue_notice('travel')
        return True


class Task(models.Model):
    _inherit = 'project.task'

    def action_finish_field_work(self):
        result = super().action_finish_field_work()
        for task in self.sudo().filtered('field_service_lead_id'):
            task.field_service_lead_id._queue_notice('review')
        return result


class Document(models.Model):
    _inherit = 'field.work.document'

    def action_send_billing(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group(FIN):
            raise AccessError('שליחת מסמך כספי מחייבת הרשאת כספים.')
        self.lead_id._check_field_document_access('write')
        self.lead_id._lock_collection()
        if self.kind not in ('invoice', 'receipt', 'invoice_receipt') or not self.pdf:
            raise ValidationError('בחרו חשבונית או קבלה עם קובץ PDF.')
        self.lead_id.sudo()._queue_notice('billing', self.sudo())
        return True


def send_event(kind, target, reference):
    setting = provider.setting
    version, phone, token, template = [setting('WHATSAPP_' + key) for key in
                                     ('API_VERSION', 'PHONE_ID', 'TOKEN', kind.upper() + '_TEMPLATE')]
    if not (re.fullmatch(r'v[0-9]+\.[0-9]+', version) and phone.isdecimal()
            and token and re.fullmatch('[a-z0-9_]+', template)):
        raise provider.DeliveryRejected('הגדרות ספק או תבנית חסרות.')
    response = requests.post(f'https://graph.facebook.com/{version}/{phone}/messages',
        headers={'Authorization': 'Bearer ' + token}, timeout=(5, 20), allow_redirects=False,
        json={'messaging_product': 'whatsapp', 'to': target, 'type': 'template',
              'template': {'name': template, 'language': {'code': setting('WHATSAPP_LANGUAGE') or 'he'},
                           'components': [{'type': 'body', 'parameters': [{'type': 'text', 'text': reference}]}]}})
    if 400 <= response.status_code < 500:
        raise provider.DeliveryRejected('הספק דחה את ההודעה.')
    if response.status_code == 200:
        ref = response.json()['messages'][0]['id']
        if isinstance(ref, str) and ref.startswith('wamid.') and len(ref) <= 255:
            return ref
    raise RuntimeError('Missing provider acknowledgement')


class Attempt(models.Model):
    _inherit = 'field.work.delivery.attempt'
    document_kind = fields.Selection(selection_add=EVENTS[:3] + [('receipt', 'קבלה'), ('invoice_receipt', 'חשבונית מס קבלה')],
                                     ondelete={key: 'cascade' for key in ('dispatch','review','travel','receipt','invoice_receipt')})
    notice_event = fields.Selection(EVENTS, string='אוטומציה')
    notice_document_id = fields.Many2one('field.work.document', ondelete='restrict', groups=FIN)

    def action_retry_delivery(self):
        self.ensure_one()
        self.check_access('read')
        if not self.notice_event:
            return super().action_retry_delivery()
        if not self.env.user.has_group(FIN if self.notice_event == 'billing' else OPS):
            raise AccessError('אין הרשאה לניסיון נוסף.')
        self.lead_id._lock_collection()
        self.invalidate_recordset()
        if self.status != 'failed':
            raise ValidationError('אפשר לנסות שוב רק לאחר כשל ודאי.')
        self.lead_id.sudo()._queue_notice(self.notice_event, self.sudo().notice_document_id, self.sudo())
        return True

    def _deliver(self):
        if not self.notice_event:
            if self.channel == 'whatsapp' and self.document_kind == 'invoice' and self.env['field.automation.notice'].sudo().search_count([
                    ('company_id','=',self.company_id.id), ('event','=','billing')]):
                return 'superseded', 'שליחת חשבוניות עברה לבקרה ידנית. יש לוודא סטטוס לפני שליחה.', ''
            return super()._deliver()
        lead = self.lead_id
        doc = self.notice_document_id
        event = self.notice_event
        rule = lead._notice_rule(event)
        task = lead.field_task_ids
        if (not rule or not lead.active or lead.company_id != self.company_id
                or not provider.company_enabled(self.env, self.company_id)
                or self.delivery_mode not in ('live', 'test') or provider.channel_mode('whatsapp') != self.delivery_mode
                or not self.recipient or self.recipient != lead._notice_target(rule)
                or (event == 'billing' and (not doc or doc.lead_id != lead or doc.kind != self.document_kind))
                or (event != 'billing' and (not task or not task.active or
                    task.field_review_state not in (('pending',) if event == 'review' else ('draft','changes_requested'))))
                or self.document_digest != lead._notice_signature(event, doc)):
            return 'superseded', 'ההרשאה, ההסכמה או פרטי העבודה השתנו.', ''
        if self.delivery_mode == 'test' and self.recipient != provider.setting('WHATSAPP_TEST_RECIPIENT'):
            return 'failed', 'הנמען אינו נמען הבדיקה.', ''
        try:
            if doc:
                ref = provider.send_whatsapp(doc.kind, self.recipient, doc.number, 'document.pdf',
                                             base64.b64decode(doc.with_context(bin_size=False).pdf))
            else:
                ref = send_event(event, self.recipient, self.document_number)
            return 'accepted', 'התקבל אצל הספק.', ref
        except provider.DeliveryRejected:
            return 'failed', 'בדקו את ההגדרות והתבנית.', ''
        except Exception:
            return 'unknown', 'יש לברר עם הספק לפני כל ניסיון נוסף.', ''
