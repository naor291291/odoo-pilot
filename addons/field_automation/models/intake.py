import base64
import hashlib
import re

from odoo import api, fields, models
from odoo.osv import expression
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.pdf import PdfReaderBase

from ..extraction import decode_pdf, pdf_text, email_key, extract, phone_key, validate_payload, MAX_PDF, MAX_TEXT

OPS = 'field_work_photos.group_field_dispatcher'
MANAGER = 'field_automation.group_automation_manager'
SERVICE = 'field_automation.group_automation_service'
EDITABLE = {'customer_name', 'customer_phone', 'customer_email', 'site_address', 'work_name',
            'work_description', 'partner_id'}


def require_ops(env):
    if not env.user.has_group(OPS):
        raise AccessError('נדרשת הרשאת תפעול לבדיקת הפנייה.')


class AutomationSource(models.Model):
    _name = 'field.automation.source'
    _description = 'מקור אוטומציה'
    _inherit = ['mail.thread']
    _check_company_auto = True

    name = fields.Char('שם אוטומציה', required=True)
    code = fields.Char('מזהה מקור', required=True, copy=False)
    enabled = fields.Boolean('קליטה פעילה', default=False, tracking=True)
    company_id = fields.Many2one('res.company', string='חברה', required=True, default=lambda s: s.env.company)
    service_user_id = fields.Many2one('res.users', string='חשבון שירות', required=True)
    intake_revision = fields.Integer(default=0, readonly=True)
    intake_ids = fields.One2many('field.automation.intake', 'source_id', string='היסטוריית קליטה')
    _sql_constraints = [('source_code_unique', 'unique(code)', 'מזהה המקור כבר קיים.')]

    @api.constrains('service_user_id', 'company_id', 'code')
    def _check_source(self):
        for source in self:
            user = source.service_user_id
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,79}', source.code or ''):
                raise ValidationError('מזהה מקור חייב להכיל אותיות, ספרות, מקף או קו תחתון בלבד.')
            if (not user.active or not user.has_group(SERVICE) or source.company_id not in user.company_ids
                    or any(user.has_group(g) for g in (OPS, 'field_work_photos.group_field_finance', 'base.group_user', 'base.group_portal', 'base.group_system', 'base.group_erp_manager'))):
                raise ValidationError('נדרש חשבון שירות פעיל ומוגבל לאוטומציה, בחברה המתאימה וללא הרשאות תפעול או ניהול.')

    def write(self, vals):
        if set(vals) & {'code', 'company_id', 'service_user_id'} and any(source.intake_ids for source in self):
            raise ValidationError('מקור שכבר קלט הודעות אינו ניתן לשיוך מחדש. השהו אותו והגדירו מקור חדש.')
        return super().write(vals)

    def _serialize_company(self):
        # All channels in one company serialize on one existing source row. An ORM
        # write forces PostgreSQL REPEATABLE READ conflicts to be retried by Odoo;
        # an advisory lock alone would retain a stale snapshot after waiting.
        anchor = self.sudo().search([('company_id', '=', self.company_id.id)], order='id', limit=1)
        super(AutomationSource, anchor).write({'intake_revision': anchor.intake_revision + 1})

    def action_toggle(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError('נדרשת הרשאת ניהול אוטומציות.')
        self.check_access('write')
        for source in self:
            source.enabled = not source.enabled

    def unlink(self):
        raise AccessError('אין למחוק מקור אוטומציה והיסטוריית קליטה; אפשר להשהות אותו.')


class AutomationIntake(models.Model):
    _name = 'field.automation.intake'
    _description = 'קליטת מייל וטיוטת עבודה'
    _inherit = ['mail.thread']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('נושא', required=True, readonly=True)
    source_id = fields.Many2one('field.automation.source', string='מקור קליטה', required=True, readonly=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one(related='source_id.company_id', store=True, index=True)
    event_id = fields.Char('מזהה הודעת מקור', required=True, readonly=True, index=True)
    payload_hash = fields.Char(readonly=True)
    state = fields.Selection([('review', 'ממתין לאישור'), ('error', 'נדרשת השלמה / שגיאה'),
                              ('done', 'נוצרה עבודה'), ('rejected', 'נדחה')], default='review', readonly=True, tracking=True)
    sender = fields.Char('שולח המקור', readonly=True)
    source_text = fields.Text('טקסט המקור', readonly=True)
    original_payload = fields.Json(readonly=True)
    extracted_text = fields.Text('טקסט שחולץ', readonly=True)
    diagnostic = fields.Text('הנחיות ושגיאות', readonly=True)
    attempts = fields.Integer('ניסיונות חילוץ', readonly=True, default=0)
    customer_name = fields.Char('שם לקוח', tracking=True)
    customer_phone = fields.Char('טלפון לקוח', tracking=True)
    customer_email = fields.Char('מייל לקוח', tracking=True)
    site_address = fields.Char('כתובת ביצוע', tracking=True)
    work_name = fields.Char('שם העבודה', tracking=True)
    work_description = fields.Text('תיאור העבודה', tracking=True)
    partner_id = fields.Many2one('res.partner', string='לקוח קיים מאושר', check_company=True, tracking=True)
    lead_id = fields.Many2one('crm.lead', string='כרטיס העבודה', check_company=True, readonly=True)
    pdf_count = fields.Integer(compute='_compute_pdf_count', string='מסמכי מקור')
    pdf_digest = fields.Char(readonly=True, index=True)
    pdf_hashes = fields.Text(readonly=True)
    duplicate_id = fields.Many2one('field.automation.intake', string='חשד למסמך שכבר נקלט', readonly=True, check_company=True)
    approved_by = fields.Many2one('res.users', string='אושר על ידי', readonly=True)
    approved_at = fields.Datetime('מועד אישור', readonly=True)
    _sql_constraints = [('event_unique', 'unique(source_id,event_id)', 'הודעה זו כבר נקלטה.')]

    @api.depends('original_payload')
    def _compute_pdf_count(self):
        for item in self:
            item.pdf_count = len((item.original_payload or {}).get('attachments', []))

    @api.model_create_multi
    def create(self, vals_list):
        # Even a service API key cannot bypass ingestion through generic RPC.
        raise AccessError('פניות אוטומציה נוצרות רק דרך ממשק הקליטה המאומת.')

    def write(self, vals):
        require_ops(self.env)
        self.check_access('write')
        if set(vals) - EDITABLE:
            raise AccessError('אין לשנות מצב, מקור או תוצאות קליטה ישירות.')
        self._lock()
        if any(r.state in ('done', 'rejected') for r in self):
            raise ValidationError('הטיפול הסתיים. ערכו את העבודה מתוך כרטיס העבודה.')
        return super().write(vals)

    def unlink(self):
        raise AccessError('אין למחוק היסטוריית קליטה; אפשר לדחות פנייה.')

    def _lock(self):
        if self:
            self.env.cr.execute('SELECT id FROM field_automation_intake WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()

    def _set(self, vals):
        return super().write(vals)

    @api.model
    def _ingest(self, source, payload):
        # Private entrypoint: the HTTP adapter has resolved the configured service identity.
        if not self.env.user.has_group(SERVICE) or source.service_user_id != self.env.user:
            raise AccessError('חשבון השירות אינו מורשה למקור זה.')
        source.check_access('read')
        if not source.enabled:
            raise ValidationError('האוטומציה מושהית. ההודעה לא נקלטה; נסו לאחר ההפעלה.')
        digest = validate_payload(payload)
        source._serialize_company()
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'intake:{source.id}:{payload["event_id"]}'])
        old = self.search([('source_id', '=', source.id), ('event_id', '=', payload['event_id'])], limit=1)
        if old:
            if old.payload_hash != digest:
                raise ValidationError('מזהה ההודעה קיים עם תוכן אחר; נדרשת בדיקה.')
            return old, True
        # source/company/financial fields are never accepted from the sender.
        item = super(AutomationIntake, self).create({
            'name': payload.get('subject') or 'פנייה ממייל', 'source_id': source.id,
            'event_id': payload['event_id'], 'payload_hash': digest, 'sender': payload.get('sender', ''),
            'source_text': payload.get('text', ''), 'original_payload': payload,
        })
        item._extract_payload(payload)
        return item, False

    def _extract_payload(self, payload):
        self.ensure_one()
        texts, hashes, errors = [payload.get('text', '')], [], []
        total = 0
        for part in payload.get('attachments', []):
            try:
                raw, reader = decode_pdf(part['data'], PdfReaderBase)
                total += len(raw)
                if total > MAX_PDF:
                    raise ValueError('נפח קובצי ה־PDF המצטבר חורג מ־8MB.')
                hashes.append(hashlib.sha256(raw).hexdigest())
                # Keep original bytes with the intake. On approval a separate scoped attachment is created.
                text = pdf_text(raw)
                if not text.strip():
                    errors.append('PDF סרוק או ללא טקסט: יש להשלים את הפרטים ידנית. OCR אינו פעיל ב־MVP.')
                texts.append(text)
            except Exception:
                # Parser errors can contain confidential input; never expose them in UI/logs.
                errors.append('לא ניתן לפענח PDF. בדקו קובץ תקין, ללא סיסמה, עד 20 עמודים ו־8MB בסך הכול.')
        values, warnings = extract('\n'.join(texts)[:MAX_TEXT])
        fingerprint = hashlib.sha256('|'.join(sorted(hashes)).encode()).hexdigest() if hashes else False
        duplicate_domain = expression.AND([[('company_id', '=', self.company_id.id), ('id', '!=', self.id),
            ('state', '!=', 'rejected')], expression.OR([[('pdf_hashes', 'like', h)] for h in hashes])]) if hashes else []
        duplicate = self.search(duplicate_domain, order='id', limit=1) if hashes else self.browse()
        # No candidate/customer search is performed with the service user's identity.
        cleared = {key: False for key in EDITABLE}
        cleared.update(values)
        self._set(dict(cleared, extracted_text='\n'.join(texts)[:MAX_TEXT], pdf_digest=fingerprint, pdf_hashes='\n'.join(sorted(hashes)),
                       duplicate_id=duplicate.id, diagnostic='\n'.join(errors + warnings),
                       state='error' if errors or warnings else 'review', attempts=self.attempts + 1))

    def action_retry(self):
        require_ops(self.env)
        self.check_access('write')
        self._lock()
        for item in self:
            if item.state in ('done', 'rejected'):
                raise ValidationError('אי אפשר לחלץ מחדש פנייה שטופלה.')
            if not item.source_id.enabled:
                raise ValidationError('האוטומציה מושהית.')
            # sudo only reads the protected immutable payload of an already-authorized record.
            payload = item.sudo().original_payload
            item._extract_payload(payload)

    def action_reject(self):
        require_ops(self.env)
        self.check_access('write')
        self._lock()
        if any(item.state == 'done' for item in self):
            raise ValidationError('אי אפשר לדחות פנייה שכבר יצרה עבודה.')
        self._set({'state': 'rejected'})

    def _candidates(self):
        self.ensure_one()
        # Normalization in Python is deliberate for the small pilot, bounded before materializing data.
        partners = self.env['res.partner'].search([('company_id', 'in', [False, self.company_id.id]),
                                                   ('active', '=', True)], limit=2001)
        if len(partners) > 2000:
            raise ValidationError('נדרשת בחירת לקוח ידנית; מאגר הלקוחות חורג ממגבלת הפיילוט.')
        phone, email = phone_key(self.customer_phone), email_key(self.customer_email)
        return partners.filtered(lambda p: (phone and phone in (phone_key(p.phone), phone_key(p.mobile)))
                                 or (email and email_key(p.email) == email))

    def action_find_customer(self):
        require_ops(self.env)
        self.check_access('write')
        self._lock()
        for item in self:
            if item.state in ('done', 'rejected'):
                raise ValidationError('הטיפול בפנייה הסתיים.')
            candidates = item._candidates()
            item._set({'partner_id': candidates.id if len(candidates) == 1 else False,
                       'diagnostic': 'נמצא לקוח קיים.' if len(candidates) == 1 else
                       ('כמה לקוחות מתאימים — בחרו ידנית.' if candidates else 'לא נמצא לקוח; ייווצר לקוח חדש באישור.')})

    def action_approve(self):
        require_ops(self.env)
        self.check_access('write')
        self.ensure_one()
        self._lock()
        if self.state == 'done':
            return self.action_open_work()
        if self.state == 'rejected' or not self.source_id.enabled:
            raise ValidationError('הפנייה נדחתה או שהאוטומציה מושהית.')
        if self.duplicate_id:
            raise ValidationError('מסמך זה כבר נקלט. פתחו את הפנייה הקודמת ובדקו אותה; אין ליצור עבודה כפולה.')
        if not (self.customer_name and self.site_address and self.work_description):
            raise ValidationError('יש להשלים שם לקוח, כתובת ביצוע ותיאור עבודה.')
        phone, email = phone_key(self.customer_phone), email_key(self.customer_email)
        if not (phone or email):
            raise ValidationError('נדרש טלפון עם קידומת תקינה או מייל תקין.')
        self.source_id._serialize_company()
        # Serializes matching + customer creation within a company, including phone/email intersections.
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'intake-partner:{self.company_id.id}'])
        partner = self.partner_id
        if not partner:
            candidates = self._candidates()
            if len(candidates) > 1:
                raise ValidationError('כמה לקוחות מתאימים. בחרו את הלקוח הקיים במפורש.')
            partner = candidates
        if partner:
            partner.check_access('read')
            if partner.company_id and partner.company_id != self.company_id:
                raise AccessError('הלקוח שייך לחברה אחרת.')
        # Validate every original attachment again BEFORE any business record is created.
        payload = self.sudo().original_payload
        raw_files, total = [], 0
        for part in payload.get('attachments', []):
            try:
                raw, _ = decode_pdf(part['data'], PdfReaderBase)
                total += len(raw)
                if total > MAX_PDF:
                    raise ValueError()
                raw_files.append((part['name'], raw))
            except Exception as exc:
                raise ValidationError('קובץ PDF לא תקין חוסם אישור; אין ליצור עבודה ממנו.') from exc
        if not partner:
            partner = self.env['res.partner'].create({'name': self.customer_name, 'phone': phone or False,
                        'email': email or False, 'company_id': self.company_id.id, 'lang': self.env.user.lang})
        lead = self.env['crm.lead'].with_company(self.company_id).create({
            'name': self.work_name or self.work_description[:120], 'partner_id': partner.id,
            'company_id': self.company_id.id, 'is_field_service': True, 'phone': phone or partner.phone,
            'field_site_address': self.site_address, 'field_work_description': self.work_description,
        })
        for name, raw in raw_files:
            self.env['ir.attachment'].create({'name': name, 'type': 'binary', 'datas': base64.b64encode(raw),
                'mimetype': 'application/pdf', 'res_model': 'crm.lead', 'res_id': lead.id, 'public': False})
        lead.message_post(body='נוצר ממייל שנבדק ואושר. הקבצים המצורפים הם מסמכי מקור, לא מסמכי חיוב.',
                          subtype_xmlid='mail.mt_note')
        self._set({'state': 'done', 'partner_id': partner.id, 'lead_id': lead.id,
                   'approved_by': self.env.uid, 'approved_at': fields.Datetime.now()})
        return self.action_open_work()

    def action_source_pdf(self):
        require_ops(self.env)
        self.ensure_one()
        self.check_access('read')
        index = int(self.env.context.get('source_pdf_index', 0))
        if not 0 <= index < self.pdf_count:
            raise ValidationError('קובץ המקור לא נמצא.')
        return {'type': 'ir.actions.act_url', 'url': f'/field-automation/intake/{self.id}/pdf/{index}', 'target': 'new'}

    def action_open_work(self):
        require_ops(self.env)
        self.ensure_one()
        self.check_access('read')
        self.lead_id.check_access('read')
        return self.lead_id.action_open_field_workspace()
