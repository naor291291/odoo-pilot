"""Cron is only a coordinator. Business processing always runs as the scoped service."""
from datetime import timedelta
from email.errors import MessageError
import os

import requests
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from ..gmail import MailFailure, next_mail
from .intake import MANAGER


class DirectSource(models.Model):
    _inherit = 'field.automation.source'

    poll_page = fields.Char(copy=False, groups='base.group_system')
    poll_failed = fields.Json(copy=False, groups='base.group_system')
    poll_error = fields.Char('שגיאת קליטה אחרונה', copy=False)
    poll_attempts = fields.Integer('כשלי קליטה רצופים', copy=False)
    poll_after = fields.Datetime('ניסיון הבא', copy=False)
    poll_last = fields.Datetime('בדיקה אחרונה', copy=False)

    def action_retry_direct(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group(MANAGER):
            raise AccessError('נדרשת הרשאת ניהול אוטומציות.')
        self.sudo().write(dict(poll_failed={}, poll_page=False, poll_after=False, poll_attempts=0, poll_error=False))

    def _read_one(self, source):
        failed = dict(self.poll_failed or {})
        model = source._local_intake('email')

        def known(ids):
            return set(model.search([('source_id', '=', self.id), ('event_id', 'in', ids)]).mapped('event_id')) | set(failed)

        key, raw, page = next_mail(known, self.poll_page)
        if key:
            try:
                with self.env.cr.savepoint():
                    source._process_mail_bytes(key, raw)
            except (ValidationError, MessageError, ValueError, TypeError, RecursionError, LookupError):
                # Keep failures separate from the committed intake ledger.
                if len(failed) >= 100:
                    raise MailFailure('full') from None
                failed[key] = True
        self.write(dict(poll_page=page, poll_failed=failed))
        return 'נדרשת בדיקה ידנית של %d הודעות בתווית. לאחר תיקון לחצו על ניסיון חוזר.' % len(failed) if failed else False

    @api.model
    def _cron_direct(self, channel):
        if (channel not in ('email', 'whatsapp') or os.getenv('FIELD_DIRECT_INTAKE') != '1'
                or os.getenv('FIELD_WORK_DELIVERY_DB') != self.env.cr.dbname):
            return
        company = os.getenv('FIELD_WORK_DELIVERY_COMPANY', '')
        code = os.getenv('FIELD_GMAIL_SOURCE' if channel == 'email' else 'FIELD_META_SOURCE')
        if not company.isdecimal() or not code:
            return
        row = self.sudo().search([('code', '=', code), ('company_id', '=', int(company)),
                                  ('enabled', '=', True), ('channel', '=', channel)], limit=1)
        now = fields.Datetime.now()
        if not row or (row.poll_after and row.poll_after > now):
            return
        self.env.cr.execute('SELECT id FROM field_automation_source WHERE id=%s FOR UPDATE SKIP LOCKED', [row.id])
        if not self.env.cr.fetchone():
            return
        source = row.with_user(row.service_user_id).with_context(allowed_company_ids=[row.company_id.id])
        try:
            with self.env.cr.savepoint():
                if channel == 'email':
                    warning = row._read_one(source)
                else:
                    if (os.getenv('FIELD_WORK_WHATSAPP_INBOUND') != '1'
                            or row.phone_number_id != os.getenv('FIELD_WORK_WHATSAPP_PHONE_ID')):
                        raise MailFailure('config')
                    item = source._process_next_whatsapp()
                    warning = 'בדקו שגיאת מדיה בהיסטוריית הקליטה.' if item and not item.transport_ready else False
        except (MailFailure, requests.RequestException, ValueError, TypeError, KeyError,
                AttributeError, AccessError, ValidationError) as exc:
            code = exc.args[0] if isinstance(exc, MailFailure) else 'network'
            failures = min(row.poll_attempts + 1, 7)
            row.write(dict(poll_last=now, poll_attempts=failures,
                           poll_after=now + timedelta(minutes=min(60, 2**failures)),
                           poll_page=False if code == 'page' else row.poll_page,
                           poll_error={'oauth': 'בדקו הרשאת קריאה וזהות חשבון Gmail.',
                                       'config': 'בדקו הגדרות מקור ותווית.',
                                       'full': 'נדרשת בדיקה ידנית של הודעות שנכשלו.'}.get(
                                           code, 'הקליטה נכשלה. ניסיון נוסף יתוזמן אוטומטית.')))
        else:
            row.write(dict(poll_last=now, poll_attempts=0, poll_after=False, poll_error=warning))


class IntakeOnlyScheduler(models.Model):
    _inherit = 'ir.cron'

    @classmethod
    def _process_job(cls, db, cron_cr, job):
        # The existing Cloady profile has no cron workers. Enabling inbound
        # polling must not drain unrelated mail queues or run overdue jobs.
        if os.getenv('FIELD_INTAKE_ONLY_CRON') == '1':
            if cron_cr.dbname != os.getenv('FIELD_WORK_DELIVERY_DB'):
                return
            cron_cr.execute("""SELECT 1 FROM ir_model_data WHERE model='ir.cron'
                AND module='field_automation' AND name IN ('cron_direct_email','cron_direct_whatsapp')
                AND res_id=%s""", [job['id']])
            if not cron_cr.fetchone():
                return
        return super()._process_job(db, cron_cr, job)
