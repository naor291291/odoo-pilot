"""Official Meta Cloud API media GETs only. No outbound messages or arbitrary URLs."""
import base64
import hashlib
import hmac
import re
import time
from urllib.parse import urlsplit
import requests
from .extraction import MAX_PDF


def _read(url, token, limit):
    # Proxy environment cannot redirect credentials through an untrusted proxy.
    with requests.Session() as session:
        session.trust_env = False
        with session.get(url, headers={'Authorization': 'Bearer ' + token}, timeout=(5, 20),
                         stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError('הורדת המדיה נכשלה. ניתן לנסות שוב לאחר בדיקת ההרשאות.')
            chunks, size, deadline = [], 0, time.monotonic() + 20
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > limit or time.monotonic() > deadline:
                    raise ValueError('קובץ המקור גדול מהמותר.')
                chunks.append(chunk)
            return b''.join(chunks)


def fetch_media(media, token, version, phone_id):
    import json
    if not re.fullmatch(r'\d{1,80}', phone_id or '') or not token or not re.fullmatch(r'v\d{1,2}\.0', version or '') or not re.fullmatch(r'\d{1,80}', media.get('id', '')):
        raise ValueError('חסרה הגדרת Cloud API תקינה.')
    metadata = json.loads(_read('https://graph.facebook.com/' + version + '/' + media['id'] + '?phone_number_id=' + phone_id, token, 32768))
    url = metadata.get('url', '')
    parts = urlsplit(url)
    # Meta's documented Cloud API media endpoint. No arbitrary webhook-provided URLs,
    # ports, userinfo or redirects; reject new CDN hosts until explicitly reviewed.
    if parts.scheme != 'https' or parts.hostname != 'lookaside.fbsbx.com' or parts.port not in (None, 443) or parts.username or parts.password:
        raise ValueError('כתובת המדיה אינה מאושרת.')
    if metadata.get('id') != media['id'] or not 0 < int(metadata.get('file_size', 0)) <= MAX_PDF:
        raise ValueError('מזהה או גודל מדיה אינו תקין.')
    raw = _read(url, token, MAX_PDF)
    digest = hashlib.sha256(raw).digest()
    def matches(value):
        if not isinstance(value, str):
            return False
        try:
            actual = bytes.fromhex(value) if re.fullmatch(r'[0-9a-fA-F]{64}', value) else base64.b64decode(value, validate=True)
            return hmac.compare_digest(digest, actual)
        except ValueError:
            return False
    if not all(matches(value) for value in (media.get('sha256'), metadata.get('sha256'))):
        raise ValueError('חתימת קובץ המקור אינה תואמת.')
    if len(raw) != int(metadata['file_size']) or metadata.get('mime_type') != media.get('mime_type'):
        raise ValueError('גודל או סוג קובץ המקור אינו תואם.')
    return raw
