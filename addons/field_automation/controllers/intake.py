import hmac
import json
import os

from odoo import http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request
from ..extraction import MAX_BODY
from ..media import decode_file
from ..models.intake import SERVICE, OPS
from odoo.tools.pdf import PdfReaderBase


class IntakeController(http.Controller):
    @http.route('/field-automation/v1/email/<string:source_code>', type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def ingest_email(self, source_code):
        expected = os.environ.get('FIELD_AUTOMATION_TOKEN_' + source_code.upper().replace('-', '_'), '')
        supplied = request.httprequest.headers.get('Authorization', '')
        if len(expected) < 32 or not hmac.compare_digest(supplied.encode(), ('Bearer ' + expected).encode()):
            return request.make_json_response({'error': 'unauthorized'}, status=401)
        # This sudo only resolves a configured source, never arbitrary target business records.
        source = request.env['field.automation.source'].sudo().search([('code', '=', source_code)], limit=1)
        if not source or source.channel != 'email':
            return request.make_json_response({'error': 'unknown_source'}, status=404)
        user = source.service_user_id
        if (not user.active or not user.has_group(SERVICE) or source.company_id not in user.company_ids
                or any(user.has_group(g) for g in (OPS, 'field_work_photos.group_field_finance', 'base.group_user',
                       'base.group_portal', 'base.group_system', 'base.group_erp_manager'))):
            return request.make_json_response({'error': 'invalid_service_account'}, status=403)
        if not source.enabled:
            return request.make_json_response({'error': 'paused', 'retryable': True}, status=503)
        if request.httprequest.content_length and request.httprequest.content_length > MAX_BODY:
            return request.make_json_response({'error': 'payload_too_large'}, status=413)
        request.httprequest.max_content_length = MAX_BODY
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > MAX_BODY:
            return request.make_json_response({'error': 'payload_too_large'}, status=413)
        try:
            payload = json.loads(raw)
            model = request.env['field.automation.intake'].with_user(user).with_context(
                allowed_company_ids=[source.company_id.id], tracking_disable=True, mail_create_nosubscribe=True)
            # Explicit savepoint: failures returned as JSON must roll back all partial records.
            with request.env.cr.savepoint():
                item, duplicate = model._ingest(source.with_env(model.env), payload)
                result = {'id': item.id, 'state': item.state, 'duplicate': duplicate}
            return request.make_json_response(result, status=200 if duplicate else 201)
        except (ValueError, ValidationError):
            return request.make_json_response({'error': 'invalid_payload_or_conflicting_event', 'retryable': False}, status=422)
        except AccessError:
            return request.make_json_response({'error': 'forbidden'}, status=403)

    @http.route('/field-automation/intake/<int:intake_id>/pdf/<int:index>', type='http', auth='user', methods=['GET'])
    def source_pdf(self, intake_id, index):
        if not request.env.user.has_group(OPS):
            return request.not_found()
        item = request.env['field.automation.intake'].browse(intake_id).exists()
        try:
            item.check_access('read')
            parts = item.original_payload.get('attachments', []) if item else []
            if index < 0 or index >= len(parts):
                return request.not_found()
            part = parts[index]
            raw, mime, _ = decode_file(part)
        except Exception:
            # Invalid original files must never expose parser details.
            return request.not_found()
        return request.make_response(raw, headers=[('Content-Type', mime),
            ('Content-Disposition', http.content_disposition(part['name'])),
            ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')])
