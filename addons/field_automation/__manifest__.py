{
    'name': 'אוטומציות קליטת פניות',
    'version': '18.0.1.3.0',
    'license': 'LGPL-3',
    'depends': ['field_work_photos'],
    'external_dependencies': {'python': ['pdfminer']},
    'data': ['security/security.xml', 'security/ir.model.access.csv', 'views/intake_views.xml', 'views/notice.xml', 'views/direct.xml'],
    'assets': {'web.assets_backend': ['field_automation/static/src/automation.scss']},
    'installable': True,
    'application': False,
}
