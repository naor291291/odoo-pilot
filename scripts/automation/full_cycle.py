"""Executed inside an isolated Odoo shell with a synthetic CRM work from Gmail."""
import base64
import os
from io import BytesIO
from unittest.mock import patch
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.addons.field_work_photos.models import field_delivery_provider as provider

assert env.cr.dbname == 'automation_mvp_tests' and os.environ['ALLOW_SYNTHETIC_AUTOMATION_TESTS']=='1'
assert provider.channel_mode('whatsapp') == 'test'
owner = env['res.users'].search([('login','=','synthetic.automation.ops')])
owner.write({'groups_id':[Command.link(env.ref('field_work_photos.group_field_finance').id)]})
worker = env['res.users'].with_context(no_reset_password=True).create({
    'name':'קבלן בדיקה', 'login':'synthetic.contractor',
    'groups_id':[Command.set(env.ref('field_work_photos.group_field_contractor').ids)]})
lead = env['crm.lead'].browse(int(os.environ['SYNTHETIC_WORK'])).with_user(owner)
for partner in [owner.partner_id,worker.partner_id,lead.partner_id.sudo()]:
    partner.mobile='0500000000'
for event in ['review','dispatch','billing','travel']:
    env['field.automation.notice'].create(dict(event=event,enabled=True,owner_id=owner.id,
        opted_users=[Command.set([worker.id,owner.id])]))
lead.write(dict(field_sale_amount=700,field_material_cost=273,field_visit_at=fields.Datetime.now(),
                field_contractor_id=worker.id,field_travel_consent=True,field_whatsapp_opt_in=True))
lead.action_workcard_dispatch()
assert lead.field_commission_amount==277.55
lead.action_notify_travel()
lead.action_notify_travel()
buf=BytesIO()
Image.new('RGB',(16,16),'blue').save(buf,'PNG')
photo=base64.b64encode(buf.getvalue())
lead.write(dict(field_report_before_image=photo,field_report_after_image=photo,field_visit_summary='בדיקת ביצוע'))
Attempts=env['field.work.delivery.attempt']
def deliver():
    env.cr.commit()
    env.invalidate_all()
    Attempts._cron_deliver()
    # Delivery commits through independent cursors. End the repeatable-read snapshot.
    env.cr.commit()
    env.invalidate_all()
def meta(url,**kwargs):
    assert url.startswith('https://graph.facebook.com/v25.0/987654000/')
    class Reply:
        status_code=200
        def json(self):
            if url.endswith('/media'):
                assert kwargs['files']['file'][1].startswith(b'%PDF')
                return {'id':'98765401'}
            assert kwargs['json']['to']=='972500000000'
            return {'messages':[{'id':'wamid.'+kwargs['json']['template']['name']}]}
    return Reply()
with patch('requests.post',side_effect=meta) as transport:
    deliver()
    lead.action_submit_field_report()
    assert owner.id in lead.activity_ids.user_id.ids
    deliver()
    lead.action_approve_field_report()
    pdf=BytesIO()
    canvas=Canvas(pdf)
    canvas.drawString(12,700,'SYNTHETIC ONLY')
    canvas.save()
    docs=env['field.work.document'].with_user(owner)
    def document(kind):
        return docs.create(dict(lead_id=lead.id,kind=kind,number='TEST-'+kind,amount=700,
                                pdf=base64.b64encode(pdf.getvalue()),filename='test.pdf'))
    document('proforma')
    doc=document('invoice')
    assert lead.field_customer_due==700
    doc.action_send_billing()
    doc.action_send_billing()
    deliver()
    for amount in [200,500]:
        env['field.work.payment'].with_user(owner).create(dict(lead_id=lead.id,kind='customer',
            amount=amount,method='transfer',reference='TEST-'+str(amount)))
        assert lead.field_customer_balance==(500 if amount==200 else 0)
    try:
        with env.cr.savepoint():
            lead.action_close_field_work()
    except ValidationError:
        pass
    else:
        raise AssertionError('Missing receipt was not blocked')
    document('receipt').action_send_billing()
    deliver()
    attempts=Attempts.search([('lead_id','=',lead.id),('notice_event','!=',False)])
    assert len(attempts)==5 and all(a.status=='accepted' for a in attempts),[(a.notice_event,a.status,a.result_note) for a in attempts]
    assert transport.call_count==7
    lead.action_close_field_work()
    assert lead.field_work_queue=='paid'
    env.cr.commit()
print('PASS synthetic dispatch, travel, review, owner activity, invoice, receipt, partial payment and closure')

with open(os.environ['SYNTHETIC_ACTION_IDS'],'w') as ids:
    for key in ('notice_action','history_action'):
        print(env.ref('field_automation.'+key).id,file=ids)
