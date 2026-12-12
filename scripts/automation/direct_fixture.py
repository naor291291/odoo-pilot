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
    def fixture(self, method, url, **kw):
        if url == 'https://oauth2.googleapis.com/token':
            body = dict(access_token='mock', token_type='Bearer', scope='https://www.googleapis.com/auth/gmail.readonly')
        elif url.startswith('https://gmail.googleapis.com/gmail/v1/users/me/'):
            assert self.headers['Authorization'] == 'Bearer mock' and method == 'GET'
            if url.endswith('/profile'):
                body = {'emailAddress':'test@example.invalid'}
            elif url.endswith('/messages'):
                assert kw['params']['labelIds']=='Label_123'
                body = {'messages':[{'id':'synthetic-provider-001'}]}
            else:
                assert url.endswith('/messages/synthetic-provider-001')
                body = dict(id='synthetic-provider-001',labelIds=['Label_123'],
                            raw=base64.urlsafe_b64encode((folder/'mail').read_bytes()).decode())
        else:
            return original(self,method,url,**kw)
        res=requests.Response()
        res.status_code=200
        res.raw=io.BytesIO(json.dumps(body).encode())
        return res
    requests.Session.request=fixture

    def run():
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
                        trigger('email')
                        out=io.BytesIO()
                        pdf=Canvas(out)
                        for j in range(5):
                            pdf.drawString(60,700,'Synthetic document only')
                            pdf.showPage()
                        pdf.save()
                        assert out.getvalue().startswith(b'%PDF')
                        time.sleep(.06)
                elif channel=='email':
                    with registry.cursor() as cr:
                        env=odoo.api.Environment(cr,odoo.SUPERUSER_ID,{})
                        env['field.automation.source']._cron_direct('email')
                        assert env['field.automation.intake'].search_count([])==1
                        # Another independent transaction must skip the locked row.
                        trigger('email')
                        cr.commit()
                    trigger('email')
                else:
                    for _ in range(4):
                        trigger('whatsapp')
                (folder/'done').write_text('ok')
            except Exception:
                traceback.print_exc()
                (folder/'done').write_text('error')
    threading.Thread(target=run,daemon=True).start()
