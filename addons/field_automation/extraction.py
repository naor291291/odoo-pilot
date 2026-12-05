"""Bounded, deterministic Hebrew extraction. No network, AI, or financial writes."""
import base64
import binascii
import hashlib
import io
import json
import re
import unicodedata

MAX_PDF = 8 * 1024 * 1024
MAX_BODY = 12 * 1024 * 1024
MAX_TEXT = 40000
LABELS = {
    'customer_name': ('שם לקוח', 'שם הלקוח', 'לקוח'),
    'customer_phone': ('טלפון', 'נייד'),
    'customer_email': ('דואר אלקטרוני', 'דוא״ל', 'דוא"ל', 'אימייל', 'מייל'),
    'site_address': ('כתובת ביצוע', 'כתובת העבודה', 'כתובת'),
    'work_name': ('שם העבודה', 'סוג עבודה'),
    'work_description': ('תיאור העבודה', 'תיאור עבודה', 'פרטי העבודה'),
}


def phone_key(value):
    value = re.sub(r'[^0-9+]', '', value or '')
    if value.startswith('00972'):
        value = '+' + value[2:]
    if re.fullmatch(r'0\d{8,9}', value):
        value = '+972' + value[1:]
    return value if re.fullmatch(r'\+\d{8,15}', value) else ''


def email_key(value):
    value = (value or '').strip().casefold()
    return value if re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', value) else ''


def decode_pdf(data, reader_class):
    if not isinstance(data, str) or len(data) > 4 * ((MAX_PDF + 2) // 3):
        raise ValueError('PDF גדול מהמותר (8MB).')
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('קידוד PDF לא תקין.') from exc
    if not raw.startswith(b'%PDF-') or not raw.rstrip().endswith(b'%%EOF'):
        raise ValueError('יש לצרף PDF תקין.')
    reader = reader_class(io.BytesIO(raw), strict=False)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 20:
        raise ValueError('נדרש PDF ללא סיסמה ועד 20 עמודים.')
    return raw, reader


def validate_payload(payload):
    if not isinstance(payload, dict) or set(payload) - {'event_id', 'subject', 'text', 'sender', 'attachments'}:
        raise ValueError('מבנה הודעת הקליטה אינו נתמך.')
    for key, maximum in [('event_id', 512), ('subject', 300), ('text', MAX_TEXT), ('sender', 320)]:
        if not isinstance(payload.get(key, ''), str) or len(payload.get(key, '')) > maximum:
            raise ValueError('שדה הודעה אינו תקין או ארוך מדי.')
    if not payload.get('event_id', '').strip():
        raise ValueError('חסר מזהה הודעה קבוע מהמקור.')
    attachments = payload.get('attachments', [])
    if not isinstance(attachments, list) or len(attachments) > 3:
        raise ValueError('אפשר לצרף עד שלושה קבצים להודעה.')
    for item in attachments:
        if not isinstance(item, dict) or set(item) != {'name', 'data'}:
            raise ValueError('מבנה קובץ לא תקין.')
        if not isinstance(item['name'], str) or not item['name'].lower().endswith(('.pdf', '.png', '.jpg', '.jpeg', '.webp', '.txt', '.docx')) or len(item['name']) > 180 or re.search(r'[\x00-\x1f\x7f]', item['name']) or '/' in item['name'] or '\\' in item['name']:
            raise ValueError('נדרש שם קובץ נתמך ללא נתיב.')
        if not isinstance(item['data'], str):
            raise ValueError('קידוד קובץ לא תקין.')
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    if len(encoded) > MAX_BODY:
        raise ValueError('ההודעה גדולה מהמותר.')
    return hashlib.sha256(encoded).hexdigest()


def extract(text):
    text = unicodedata.normalize('NFKC', text)
    text = re.sub('[\u200e\u200f\u202a-\u202e\u2066-\u2069]', '', text)
    values, warnings = {}, []
    for field, labels in LABELS.items():
        pattern = r'^\s*(?:' + '|'.join(re.escape(label) for label in labels) + r')\s*[:：]\s*(.+?)\s*$'
        matches = set(re.findall(pattern, text, flags=re.M))
        if len(matches) == 1:
            values[field] = matches.pop()[:1000]
        elif len(matches) > 1:
            warnings.append('נמצאו ערכים סותרים לשדה ' + labels[0])
    if values.get('customer_phone') and not phone_key(values['customer_phone']):
        warnings.append('יש לבדוק את מספר הטלפון וקידומת המדינה.')
    if values.get('customer_email') and not email_key(values['customer_email']):
        warnings.append('יש לתקן את כתובת הדואר האלקטרוני.')
    missing = [LABELS[k][0] for k in ('customer_name', 'site_address', 'work_description') if not values.get(k)]
    if missing:
        warnings.append('יש להשלים: ' + ', '.join(missing))
    if not (phone_key(values.get('customer_phone')) or email_key(values.get('customer_email'))):
        warnings.append('חסר טלפון או מייל תקין לזיהוי לקוח.')
    return values, warnings


def pdf_text(raw):
    """Extract logical Unicode locally, with bounded memory/time, no AI or OCR."""
    import os
    from pathlib import Path
    import subprocess
    import sys
    env = {'LANG': 'C.UTF-8', 'PYTHONPATH': os.environ.get('PYTHONPATH', '')}
    result = subprocess.run([sys.executable, str(Path(__file__).with_name('pdf_worker.py'))],
                            input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=env, timeout=10, check=True)
    return result.stdout.decode('utf-8')[:MAX_TEXT]
