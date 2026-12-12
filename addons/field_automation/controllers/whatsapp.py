"""Reuse the existing exact-byte Meta signature/verification and status controller."""
import hmac
import os
from werkzeug.exceptions import ServiceUnavailable, BadRequest
from odoo import http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request
from odoo.addons.field_work_photos.controllers.field_whatsapp import FieldWorkWhatsApp
from ..models.intake import SERVICE, OPS


class IntakeWhatsApp(FieldWorkWhatsApp):
    def _apply_change(self, company, value):
        # Preserve existing delivery callbacks but NEVER run the legacy direct-lead path
        # while this addon is installed. All incoming work requires human approval.
        super()._apply_change(company, dict(value, messages=[]))
        if not value.get('messages'):
            return
        source = request.env['field.automation.source'].sudo().search([
            ('company_id', '=', company.id), ('channel', '=', 'whatsapp'),
            ('phone_number_id', '=', (value.get('metadata') or {}).get('phone_number_id'))], limit=2)
        if (len(source) != 1 or not source.enabled or os.getenv('FIELD_WORK_WHATSAPP_INBOUND') != '1'
                or (os.getenv('FIELD_DIRECT_INTAKE') == '1' and source.code != os.getenv('FIELD_META_SOURCE'))):
            raise ServiceUnavailable()
        model = request.env['field.automation.intake'].with_user(source.service_user_id).with_context(
            allowed_company_ids=[company.id], tracking_disable=True, mail_create_nosubscribe=True)
        contacts = value.get('contacts') or []
        if not isinstance(contacts, list):
            raise BadRequest()
        for message in value['messages']:
            profile = next(((c.get('profile') or {}).get('name', '') for c in contacts
                            if isinstance(c, dict) and isinstance(c.get('profile', {}), dict) and c.get('wa_id') == message.get('from')), '')
            try:
                model._enqueue_whatsapp(source.with_env(model.env), message, profile)
            except (ValidationError, AccessError) as error:
                raise BadRequest() from error

    @http.route('/field-automation/v1/whatsapp/<string:source_code>', type='http', auth='public',
                methods=['GET', 'POST'], csrf=False, save_session=False)
    def process_pending(self, source_code):
        expected = os.environ.get('FIELD_AUTOMATION_TOKEN_' + source_code.upper().replace('-', '_'), '')
        supplied = request.httprequest.headers.get('Authorization', '')
        if len(expected) < 32 or not hmac.compare_digest(supplied.encode(), ('Bearer ' + expected).encode()):
            return request.make_json_response({'error': 'unauthorized'}, status=401)
        source = request.env['field.automation.source'].sudo().search([('code', '=', source_code), ('channel', '=', 'whatsapp')], limit=1)
        if not source:
            return request.make_json_response({'error': 'unknown_source'}, status=404)
        user = source.service_user_id
        if not user.active or not user.has_group(SERVICE) or source.company_id not in user.company_ids or any(user.has_group(g) for g in (OPS, 'field_work_photos.group_field_finance', 'base.group_user', 'base.group_portal', 'base.group_system', 'base.group_erp_manager')):
            return request.make_json_response({'error': 'invalid_service_account'}, status=403)
        if not source.enabled:
            return request.make_json_response({'error': 'paused', 'retryable': True}, status=503)
        model = request.env['field.automation.intake'].with_user(user).with_context(allowed_company_ids=[source.company_id.id], tracking_disable=True)
        # No client content leaves Odoo: n8n receives only IDs/states and processes one item per request.
        if request.httprequest.method == 'GET':
            rows = model.search([('source_id', '=', source.id), ('transport_ready', '=', False),
                                 ('state', 'in', ['pending', 'error']), ('processing_attempts', '<', 3)], order='id', limit=10)
            return request.make_json_response([{'id': row.id} for row in rows])
        try:
            request.httprequest.max_content_length = 1024
            import json
            data = json.loads(request.httprequest.get_data(cache=True))
            if not isinstance(data, dict) or set(data) != {'id'} or type(data['id']) is not int:
                raise ValueError()
            item = model.search([('id', '=', data['id']), ('source_id', '=', source.id)], limit=1)
            if not item:
                return request.make_json_response({'error': 'not_found'}, status=404)
            with request.env.cr.savepoint():
                item._process_whatsapp()
            return request.make_json_response({'id': item.id, 'state': item.state, 'ready': item.transport_ready})
        except (ValueError, ValidationError, AccessError):
            return request.make_json_response({'error': 'invalid_request'}, status=422)
