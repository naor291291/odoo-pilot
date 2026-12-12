import base64
import hashlib
import re


from odoo import api, fields, models
from odoo.osv import expression
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.pdf import PdfReaderBase

from ..extraction import decode_pdf, pdf_text, email_key, extract, phone_key, validate_payload, MAX_PDF, MAX_TEXT

from ..media import decode_file

OPS = 'field_work_photos.group_field_dispatcher'
MANAGER = 'field_automation.group_automation_manager'
SERVICE = 'field_automation.group_automation_service'
EDITABLE = {'customer_name', 'customer_phone', 'customer_email', 'site_address', 'work_name',
            'work_description', 'partner_id', 'target_lead_id'}


def require_ops(env):
    if not env.user.has_group(OPS) or env.user.has_group('field_work_photos.group_restricted_operations'):
        raise AccessError('נדרשת הרשאת תפעול לבדיקת הפנייה.')


class AutomationSource(models.Model):
    _name = 'field.automation.source'
    _description = 'מקור אוטומציה'
    _inherit = ['mail.thread']
    _check_company_auto = True

    name = fields.Char('שם אוטומציה', required=True)
    code = fields.Char('מזהה מקור', required=True, copy=False)
    channel = fields.Selection([('email', 'Gmail'), ('whatsapp', 'WhatsApp')], string='ערוץ קליטה', default='email', required=True)
    phone_number_id = fields.Char('מזהה מספר Meta', copy=False)
    enabled = fields.Boolean('קליטה פעילה', default=False, tracking=True)
    company_id = fields.Many2one('res.company', string='חברה', required=True, default=lambda s: s.env.company)
    service_user_id = fields.Many2one('res.users', string='חשבון שירות', required=True)
    intake_revision = fields.Integer(default=0, readonly=True)
    intake_ids = fields.One2many('field.automation.intake', 'source_id', string='היסטוריית קליטה')
    _sql_constraints = [('source_code_unique', 'unique(code)', 'מזהה המקור כבר קיים.'), ('source_phone_unique', 'unique(phone_number_id)', 'מספר Meta כבר משויך למקור.')]

    @api.constrains('service_user_id', 'company_id', 'code', 'channel', 'phone_number_id')
    def _check_source(self):
        for source in self:
            if source.channel == 'whatsapp' and not re.fullmatch(r'\d{1,80}', source.phone_number_id or ''):
                raise ValidationError('נדרש מזהה מספר Meta תקין.')
            user = source.service_user_id
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,79}', source.code or ''):
                raise ValidationError('מזהה מקור חייב להכיל אותיות, ספרות, מקף או קו תחתון בלבד.')
            if (not user.active or not user.has_group(SERVICE) or source.company_id not in user.company_ids
                    or any(user.has_group(g) for g in (OPS, 'field_work_photos.group_field_finance', 'base.group_user', 'base.group_portal', 'base.group_system', 'base.group_erp_manager'))):
                raise ValidationError('נדרש חשבון שירות פעיל ומוגבל לאוטומציה, בחברה המתאימה וללא הרשאות תפעול או ניהול.')

    def write(self, vals):
        if set(vals) & {'code', 'company_id', 'service_user_id', 'channel', 'phone_number_id'} and any(source.intake_ids for source in self):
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
    _description = 'קליטת הודעות וטיוטות עבודה'
    _inherit = ['mail.thread']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('נושא', required=True, readonly=True)
    source_id = fields.Many2one('field.automation.source', string='מקור קליטה', required=True, readonly=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one(related='source_id.company_id', store=True, index=True)
    event_id = fields.Char('מזהה הודעת מקור', required=True, readonly=True, index=True)
    payload_hash = fields.Char(readonly=True)
    state = fields.Selection([('pending', 'ממתין לעיבוד n8n'), ('review', 'ממתין לאישור'), ('error', 'נדרשת השלמה / שגיאה'),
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
    channel = fields.Selection(related='source_id.channel', store=True)
    target_lead_id = fields.Many2one('crm.lead', string='שייך לעבודה קיימת (במקום חדשה)', check_company=True, tracking=True)
    provider_event = fields.Json(readonly=True)
    processing_attempts = fields.Integer('ניסיונות עיבוד', readonly=True, default=0)
    transport_ready = fields.Boolean(default=True, readonly=True)
    content_key = fields.Char(readonly=True, index=True)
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
                raw, mime, text = decode_file(part, extract_text=True)
                total += len(raw)
                if total > MAX_PDF:
                    raise ValueError('נפח קובצי ה־PDF המצטבר חורג מ־8MB.')
                hashes.append(hashlib.sha256(raw).hexdigest())
                # Keep original bytes with the intake. On approval a separate scoped attachment is created.
                if not text.strip():
                    errors.append('קובץ ללא טקסט שניתן לחלץ: יש להשלים את הפרטים ידנית. OCR אינו פעיל ב־MVP.')
                texts.append(text)
            except Exception:
                # Parser errors can contain confidential input; never expose them in UI/logs.
                errors.append('לא ניתן לפענח קובץ. נדרשים PDF עד 20 עמודים, תמונה, TXT או DOCX תקינים, עד 8MB בסך הכול.')
        values, warnings = extract('\n'.join(texts)[:MAX_TEXT])
        if self.channel == 'whatsapp':
            values.setdefault('customer_phone', payload.get('sender', ''))
            values.setdefault('customer_name', self.customer_name or '')
        identity = phone_key(values.get('customer_phone')) or email_key(values.get('customer_email'))
        material = '|'.join((identity, re.sub(r'\s+', ' ', values.get('site_address', '')).strip(), re.sub(r'\s+', ' ', values.get('work_description', '')).strip()))
        content_key = hashlib.sha256(material.encode()).hexdigest() if identity and values.get('site_address') and values.get('work_description') else False
        fingerprint = hashlib.sha256('|'.join(sorted(hashes)).encode()).hexdigest() if hashes else False
        duplicate_domain = expression.AND([[('company_id', '=', self.company_id.id), ('id', '!=', self.id),
            ('state', '!=', 'rejected')], expression.OR([[('pdf_hashes', 'like', h)] for h in hashes])]) if hashes else []
        duplicate = self.sudo().search(duplicate_domain, order='id', limit=1) if hashes else self.browse()
        if not duplicate and content_key:
            duplicate = self.sudo().search([('company_id', '=', self.company_id.id), ('id', '!=', self.id), ('state', '!=', 'rejected'), ('channel', '!=', self.channel), ('content_key', '=', content_key)], order='id', limit=1)
        # No candidate/customer search is performed with the service user's identity.
        cleared = {key: False for key in EDITABLE}
        cleared.update(values)
        self._set(dict(cleared, content_key=content_key, extracted_text='\n'.join(texts)[:MAX_TEXT], pdf_digest=fingerprint, pdf_hashes='\n'.join(sorted(hashes)),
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
            if item.channel == 'whatsapp' and not item.transport_ready:
                item._set({'state': 'pending', 'diagnostic': 'ממתין לניסיון עיבוד נוסף ב־n8n.', 'processing_attempts': 0})
            else:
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
        if not self.transport_ready or self.state == 'pending':
            raise ValidationError('יש להמתין להשלמת קליטת הקבצים.')
        if self.duplicate_id and not self.target_lead_id:
            raise ValidationError('מסמך זה כבר נקלט. פתחו את הפנייה הקודמת ובדקו אותה; אין ליצור עבודה כפולה.')
        if not self.target_lead_id and not (self.customer_name and self.site_address and self.work_description):
            raise ValidationError('יש להשלים שם לקוח, כתובת ביצוע ותיאור עבודה.')
        phone, email = phone_key(self.customer_phone), email_key(self.customer_email)
        if not (phone or email):
            raise ValidationError('נדרש טלפון עם קידומת תקינה או מייל תקין.')
        self.source_id._serialize_company()
        # Serializes matching + customer creation within a company, including phone/email intersections.
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'intake-partner:{self.company_id.id}'])
        target = self.target_lead_id
        if target:
            target.check_access('write')
            if target.company_id != self.company_id or not target.is_field_service or not target.active or not target.partner_id:
                raise ValidationError('יש לבחור עבודת שטח פעילה באותה חברה עם לקוח.')
            expected = target.partner_id
            if self.partner_id and self.partner_id != expected:
                raise ValidationError('הלקוח שנבחר אינו לקוח העבודה.')
            if not ((phone and phone in (phone_key(expected.phone), phone_key(expected.mobile))) or (email and email_key(expected.email) == email)):
                raise ValidationError('פרטי השולח אינם תואמים ללקוח העבודה; יש לאמת אותם ידנית.')
            if self.duplicate_id and self.duplicate_id.lead_id != target:
                raise ValidationError('מסמך כפול יכול להצטרף רק לעבודה שכבר אושרה בפנייה המקורית.')
        partner = target.partner_id if target else self.partner_id
        if not partner:
            candidates = self._candidates()
            if len(candidates) > 1:
                raise ValidationError('כמה לקוחות מתאימים. בחרו את הלקוח הקיים במפורש.')
            partner = candidates
        if partner:
            partner.check_access('read')
            if partner.company_id and partner.company_id != self.company_id:
                raise AccessError('הלקוח שייך לחברה אחרת.')
        if partner and not target:
            prior = self.search([('company_id', '=', self.company_id.id), ('state', '=', 'done'),
                                 ('partner_id', '=', partner.id), ('channel', '!=', self.channel)], limit=201)
            if len(prior) > 200:
                raise ValidationError('נדרשת בדיקה ידנית ושיוך לעבודה קיימת; יותר מדי פניות קודמות ללקוח.')
            normalize = lambda value: re.sub(r'\s+', ' ', value or '').strip().casefold()
            if any(normalize(row.site_address) == normalize(self.site_address) and
                   normalize(row.work_description) == normalize(self.work_description) for row in prior):
                raise ValidationError('אותה עבודה כבר אושרה בערוץ אחר. בחרו את העבודה הקיימת לשיוך.')
        # Validate every original attachment again BEFORE any business record is created.
        payload = self.sudo().original_payload
        raw_files, total = [], 0
        for part in payload.get('attachments', []):
            try:
                raw, mime, _ = decode_file(part)
                total += len(raw)
                if total > MAX_PDF:
                    raise ValueError()
                raw_files.append((part['name'], raw, mime))
            except Exception as exc:
                raise ValidationError('קובץ לא תקין חוסם אישור; אין ליצור עבודה ממנו.') from exc
        if not partner:
            partner = self.env['res.partner'].create({'name': self.customer_name, 'phone': phone or False,
                        'email': email or False, 'company_id': self.company_id.id, 'lang': self.env.user.lang})
        lead = target or self.env['crm.lead'].with_company(self.company_id).create({
            'name': self.work_name or self.work_description[:120], 'partner_id': partner.id,
            'company_id': self.company_id.id, 'is_field_service': True, 'phone': phone or partner.phone,
            'field_site_address': self.site_address, 'field_work_description': self.work_description,
        })
        for name, raw, mime in raw_files:
            self.env['ir.attachment'].create({'name': name, 'type': 'binary', 'datas': base64.b64encode(raw),
                'mimetype': mime, 'res_model': 'crm.lead', 'res_id': lead.id, 'public': False, 'automation_origin_id': self.id})
        # Chatter can notify followers. The original is available via the scoped intake only.
        lead.message_post(body='נקלטה פנייה מאוטומציה. המקור זמין לבעלי הרשאה בלבד.',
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


class OriginAttachment(models.Model):
    _inherit = 'ir.attachment'

    automation_origin_id = fields.Many2one('field.automation.intake', readonly=True, copy=False,
                                            ondelete='restrict', index=True)

    def validate_access(self, access_token):
        self.ensure_one()
        origin = self.sudo().automation_origin_id
        if origin:
            require_ops(self.env)
            origin.with_env(self.env).check_access('read')
            self.check_access('read')
            return self
        return super().validate_access(access_token)

    def write(self, vals):
        if 'automation_origin_id' in vals or (set(vals) & {
                'public', 'access_token', 'res_id', 'res_model', 'res_field', 'raw', 'datas',
                'db_datas', 'store_fname', 'url', 'type'} and self.sudo().mapped('automation_origin_id')):
            raise AccessError('אין לשנות או לשתף קובץ מקור של אוטומציה.')
        return super().write(vals)


class WorkSource(models.Model):
    _inherit = 'crm.lead'

    def action_automation_originals(self):
        self.ensure_one()
        require_ops(self.env)
        self.check_access('read')
        action = self.env['ir.actions.actions']._for_xml_id('field_automation.action_intakes')
        action.update(domain=[('lead_id', '=', self.id)], context={'create': False})
        return action
