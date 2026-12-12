"""In-process fixture for disposable CI only. No routes and no external calls."""
import base64
import io
import json
import os
import threading
import time
import traceback
import requests


def start(folder):
    assert os.environ.get('ALLOW_SYNTHETIC_AUTOMATION_TESTS') == '1'
    original = requests.Session.request
    key='synthetic-provider-001'
    def fixture(self, method, url, **kw):
        if url == 'https://oauth2.googleapis.com/token':
            body = dict(access_token='mock', token_type='Bearer', scope='https://www.googleapis.com/auth/gmail.readonly')
        elif url.startswith('https://gmail.googleapis.com/gmail/v1/users/me/'):
            assert self.headers['Authorization'] == 'Bearer mock' and method == 'GET'
            if url.endswith('/profile'):
                body = {'emailAddress':'test@example.invalid'}
            elif url.endswith('/messages'):
                assert kw['params']['labelIds']=='Label_123'
                body = {'messages':[{'id':key}]}
            else:
                assert url.endswith('/messages/'+key)
                body = dict(id=key,labelIds=['Label_123'],
                            raw=base64.urlsafe_b64encode((folder/'mail').read_bytes()).decode())
        else:
            return original(self,method,url,**kw)
        res=requests.Response()
        res.status_code=200
        res.raw=io.BytesIO(json.dumps(body).encode())
        return res
    requests.Session.request=fixture

    def run():
        nonlocal key
        while True:
            time.sleep(.02)
            if not (folder/'trigger').exists():
                continue
            try:
                import odoo
                from reportlab.pdfgen.canvas import Canvas
                registry=odoo.registry('automation_mvp_tests')
                channel=(folder/'trigger').read_text()
                (folder/'trigger').unlink()
                def trigger(name):
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        env.ref('field_automation.cron_direct_'+name).method_direct_trigger()
                        cr.commit()
                if channel=='load':
                    for i in range(24):
                        key='synthetic-load-'+str(i)
                        trigger('email')
                        out=io.BytesIO()
                        pdf=Canvas(out)
                        for j in range(5):
                            pdf.drawString(60,700,'Synthetic document only')
                            pdf.showPage()
                        pdf.save()
                        assert out.getvalue().startswith(b'%PDF')
                        time.sleep(.06)
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        assert env['field.automation.intake'].search_count([('event_id','=like','synthetic-load-%'),('pdf_digest','!=',False)])==24
                elif channel=='email':
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        env['field.automation.source']._cron_direct('email')
                        assert env['field.automation.intake'].search_count([])==1
                        # Another independent transaction must skip the locked row.
                        trigger('email')
                        cr.commit()
                    # Release the lock and let the actual Odoo job dispatcher run.
                    from odoo.addons.base.models.ir_cron import ir_cron
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        for xml_id in ('field_automation.cron_direct_email','field_work_photos.cron_field_document_delivery'):
                            env.ref(xml_id).write({'active':True,'nextcall':'2025-01-01 00:00:00'})
                        cr.commit()
                    ir_cron._process_jobs('automation_mvp_tests')
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        assert env.ref('field_automation.cron_direct_email').nextcall.year>2025
                        assert env.ref('field_work_photos.cron_field_document_delivery').nextcall.year==2025
                        assert env['field.automation.intake'].search_count([])==1
                else:
                    for _ in range(4):
                        trigger('whatsapp')
                (folder/'done').write_text('ok')
            except Exception:
                traceback.print_exc()
                (folder/'done').write_text('error')
    threading.Thread(target=run,daemon=True).start()
