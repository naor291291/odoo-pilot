"""Private, opt-in adapter for a trusted Gmail reader and an Odoo scheduled worker.

Only the existing scoped service user may call these Python methods. No RPC,
OAuth enrollment, scheduler or public route is enabled on installation.
"""
import base64
from email import policy
from email.parser import BytesParser

from odoo import models
from odoo.exceptions import AccessError, ValidationError
from ..extraction import MAX_PDF
from .intake import SERVICE


class LocalSource(models.Model):
    _inherit = 'field.automation.source'

    def _local_intake(self, channel):
        self.ensure_one()
        self.check_access('read')
        if (self.channel != channel or not self.enabled or self.env.user != self.service_user_id
                or not self.env.user.has_group(SERVICE)):
            raise AccessError('מקור הקליטה לא פעיל או חסרה הרשאה.')
        self.sudo()._check_source()
        return self.env['field.automation.intake'].with_context(tracking_disable=True, mail_create_nosubscribe=True)

    def _process_mail_bytes(self, provider_id, raw):
        model = self._local_intake('email')
        if not isinstance(raw, bytes) or len(raw) > 12 * 1024 * 1024:
            raise ValidationError('ההודעה חורגת ממגבלת הקליטה.')
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        files, size, text = [], 0, ''
        for index, part in enumerate(msg.walk()):
            if index > 32 or part.get_content_maintype() == 'message' or part.defects:
                raise ValidationError('יש לבדוק את מבנה ההודעה ידנית.')
            name = part.get_filename() or ''
            if not name and part.get_content_type() == 'application/pdf':
                name = 'attachment-%d.pdf' % index
            if name.lower().endswith('.pdf'):
                data = part.get_payload(decode=True)
                if not data or part.defects:
                    raise ValidationError('יש לבדוק את קובץ המקור.')
                size += len(data)
                if size > MAX_PDF or len(files) >= 3:
                    raise ValidationError('חריגה ממגבלת מסמכי המקור.')
                files.append(dict(name=name, data=base64.b64encode(data).decode()))
            elif part.get_content_disposition() == 'attachment':
                raise ValidationError('קובץ מצורף מחייב בדיקה ידנית.')
            elif not text and part.get_content_type() == 'text/plain':
                text = part.get_content().rstrip('\r\n')
        if '\x00' in text or not files and not text.strip():
            raise ValidationError('לא נמצא תוכן מתאים לקליטה.')
        sender = msg.get('From')
        return model._ingest(self.with_env(model.env), dict(
            event_id=provider_id, sender=sender.addresses[0].addr_spec if sender and sender.addresses else '',
            subject=str(msg.get('Subject', '')), text=text, attachments=files))

    def _process_next_whatsapp(self):
        model = self._local_intake('whatsapp')
        item = model.search([('source_id', '=', self.id), ('transport_ready', '=', False),
                             ('state', 'in', ['pending','error']), ('processing_attempts', '<', 3)],
                            order='id', limit=1)
        if item:
            item._process_whatsapp()
        return item
