import base64
import hashlib
import json
import os
import re
import requests
from pathlib import PurePosixPath
from odoo import fields, models
from odoo.exceptions import AccessError, ValidationError
from ..whatsapp import fetch_media
from ..media import TYPES
from .intake import AutomationIntake, SERVICE


class WhatsAppIntake(models.Model):
    _inherit = 'field.automation.intake'

    def _enqueue_whatsapp(self, source, message, profile=''):
        if not self.env.user.has_group(SERVICE) or source.service_user_id != self.env.user or source.channel != 'whatsapp':
            raise AccessError('מקור WhatsApp אינו מורשה.')
        source.check_access('read')
        # Read-only revalidation of the configured identity; no business sudo.
        source.sudo()._check_source()
        if not source.enabled:
            raise ValidationError('מקור WhatsApp מושהה.')
        event = message.get('id', '')
        sender = message.get('from', '')
        if not isinstance(event, str) or not event.startswith('wamid.') or len(event) > 255 or not re.fullmatch(r'\d{8,15}', sender):
            raise ValidationError('מזהה הודעה או שולח אינם תקינים.')
        # Profile is mutable display metadata, not an event identity or a trusted customer identity.
        digest = hashlib.sha256(json.dumps(message, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        source._serialize_company()
        old = self.search([('source_id', '=', source.id), ('event_id', '=', event)], limit=1)
        if old:
            if old.payload_hash != digest:
                raise ValidationError('מזהה הודעה קיים עם תוכן שונה.')
            return old
        content = message.get(message.get('type', ''), {})
        source_text = (content.get('body') or content.get('caption') or '') if isinstance(content, dict) else ''
        if not isinstance(source_text, str):
            raise ValidationError('תוכן הודעה לא תקין.')
        item = super(AutomationIntake, self).create({'name': 'WhatsApp — פנייה לבדיקה', 'source_id': source.id,
            'event_id': event, 'payload_hash': digest, 'sender': '+' + sender, 'state': 'pending',
            'provider_event': message, 'source_text': source_text[:40000], 'original_payload': {}, 'transport_ready': False,
            'customer_phone': '+' + sender, 'customer_name': profile[:200] if isinstance(profile, str) else ''})
        return item

    def _process_whatsapp(self):
        self.ensure_one()
        if not self.env.user.has_group(SERVICE) or self.source_id.service_user_id != self.env.user or self.channel != 'whatsapp':
            raise AccessError('אין הרשאה לעיבוד המקור.')
        self.check_access('write')
        self._lock()
        if self.transport_ready or self.state in ('done', 'rejected'):
            return
        if not self.source_id.enabled:
            raise ValidationError('האוטומציה מושהית.')
        self.source_id._serialize_company()
        attempts = self.processing_attempts + 1
        if attempts > 3:
            return
        message = self.provider_event
        try:
            kind = message.get('type')
            part = message.get(kind, {})
            if not isinstance(part, dict) or kind not in ('text', 'image', 'document'):
                raise ValueError('סוג הודעה לא נתמך. נדרש טקסט, תמונה או מסמך; אין אישור אוטומטי.')
            text = part.get('body', '') if kind == 'text' else part.get('caption', '')
            if not isinstance(text, str) or len(text) > 40000:
                raise ValueError('טקסט המקור אינו תקין.')
            payload = {'event_id': self.event_id, 'subject': self.name, 'sender': self.sender, 'text': text, 'attachments': []}
            if kind != 'text':
                suffixes = {mime: ext for ext, mime in TYPES.items()}
                suffix = suffixes.get(part.get('mime_type'))
                if not suffix:
                    raise ValueError('סוג המסמך אינו נתמך. PDF, JPG, PNG, WEBP, TXT ו־DOCX בלבד.')
                key = self.source_id.code.upper().replace('-', '_')
                raw = fetch_media(part, os.environ.get('FIELD_AUTOMATION_META_TOKEN_' + key, ''),
                                  os.environ.get('FIELD_AUTOMATION_META_VERSION', ''), self.source_id.phone_number_id)
                name = part.get('filename') or ('whatsapp-' + part['id'] + suffix)
                if not isinstance(name, str) or '/' in name or '\\' in name or len(name) > 180 or PurePosixPath(name.lower()).suffix not in TYPES or TYPES[PurePosixPath(name.lower()).suffix] != part['mime_type']:
                    raise ValueError('שם הקובץ אינו תואם לסוג המדיה.')
                payload['attachments'] = [{'name': name, 'data': base64.b64encode(raw).decode()}]
            from ..extraction import validate_payload
            validate_payload(payload)
            self._set({'original_payload': payload, 'source_text': text, 'transport_ready': True, 'processing_attempts': attempts})
            self._extract_payload(payload)
        except (ValueError, TypeError, KeyError, requests.RequestException):
            # Do not persist exception strings: HTTP exceptions can contain URLs or tokens.
            self._set({'state': 'error', 'processing_attempts': attempts,
                       'diagnostic': 'עיבוד WhatsApp נכשל. בדקו הרשאות מדיה, סוג וגודל קובץ והגדרות חיבור. עד שלושה ניסיונות; לאחר מכן הפעילו חילוץ מחדש.'})
