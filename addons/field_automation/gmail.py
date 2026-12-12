"""Read-only Gmail API, using an offline grant provisioned outside Odoo."""
import base64
import json
import os
import re
import time

import requests

SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'
API = 'https://gmail.googleapis.com/gmail/v1/users/me/'
TOKEN = 'https://oauth2.googleapis.com/token'


class MailFailure(Exception):
    """Fixed diagnostic codes only. Never propagate provider response text."""


def read_json(session, method, url, limit=131072, **kw):
    deadline = time.monotonic() + 12
    with session.request(method, url, allow_redirects=False, stream=True, timeout=(3, 7), **kw) as response:
        if response.status_code != 200:
            if response.status_code in (401, 403) or (url == TOKEN and response.status_code == 400):
                raise MailFailure('oauth')
            if response.status_code == 400 and url == API + 'messages':
                raise MailFailure('page')
            if response.status_code == 404:
                raise MailFailure('missing')
            raise MailFailure('network')
        data = bytearray()
        for chunk in response.iter_content(65536):
            if len(data) + len(chunk) > limit:
                raise MailFailure('size')
            if time.monotonic() > deadline:
                raise MailFailure('network')
            data.extend(chunk)
    result = json.loads(data)
    if not isinstance(result, dict):
        raise MailFailure('format')
    return result


def next_mail(known, page):
    """Select a single unseen message. Never modify Gmail labels or read flags."""
    label = os.getenv('FIELD_GMAIL_LABEL_ID', '')
    account = os.getenv('FIELD_GMAIL_ADDRESS', '').strip().casefold()
    grant = {k: os.getenv('FIELD_GMAIL_' + k.upper()) for k in
             ('client_id', 'client_secret', 'refresh_token')}
    if not all(grant.values()) or not account or not re.fullmatch(r'Label_[0-9]+', label):
        raise MailFailure('config')
    with requests.Session() as session:
        session.trust_env = False
        auth = read_json(session, 'POST', TOKEN, data=dict(grant, grant_type='refresh_token'))
        if (auth.get('scope', '').split() != [SCOPE] or not auth.get('access_token')
                or auth.get('token_type', '').lower() != 'bearer'):
            raise MailFailure('oauth')
        session.headers['Authorization'] = 'Bearer ' + auth['access_token']
        if read_json(session, 'GET', API + 'profile').get('emailAddress', '').casefold() != account:
            raise MailFailure('oauth')
        params = {'labelIds': label, 'maxResults': 100, 'q': '-in:sent -in:drafts', 'fields': 'messages/id,nextPageToken'}
        if page:
            params['pageToken'] = page
        data = read_json(session, 'GET', API + 'messages', params=params)
        ids = [row['id'] for row in data.get('messages', [])]
        if any(not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', key) for key in ids):
            raise MailFailure('format')
        seen = known(ids)
        deadline = time.monotonic() + 12
        for key in ids:
            if key in seen:
                continue
            if time.monotonic() > deadline:
                raise MailFailure('network')
            try:
                msg = read_json(session, 'GET', API + 'messages/' + key, 17 * 1024**2,
                                params={'format': 'raw', 'fields': 'id,labelIds,raw'})
            except MailFailure as exc:
                if exc.args[0] == 'missing':
                    continue
                if exc.args[0] == 'size':
                    return key, None, page
                raise
            labels = msg.get('labelIds', [])
            if msg.get('id') != key or label not in labels or {'DRAFT', 'SPAM', 'TRASH', 'SENT'}.intersection(labels):
                continue
            try:
                raw = base64.b64decode(msg['raw'] + '=' * (-len(msg['raw']) % 4), altchars=b'-_', validate=True)
            except (ValueError, TypeError, KeyError):
                raw = None
            return key, raw, page
        return None, None, data.get('nextPageToken') or False
