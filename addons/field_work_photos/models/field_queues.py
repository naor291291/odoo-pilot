"""Derived work queues. Classification never advances the governed workflow."""
from odoo import api, fields, models
from odoo.exceptions import AccessError

OPS = 'field_work_photos.group_field_dispatcher'
QUEUES = [('new', 'להשלמת פרטים'), ('quote', 'ממתינה להצעה'),
          ('schedule', 'ממתינה לתיאום'), ('active', 'מתואמת / בביצוע'),
          ('review', 'דיווח לבדיקה'), ('collection', 'ביצוע אושר — לסגירה'),
          ('paid', 'טופל ושולם')]


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    field_work_queue = fields.Selection(QUEUES, string='תור עבודה',
        compute='_compute_field_work_queue', store=True, index=True, groups=OPS)

    @api.depends('is_field_service', 'partner_id', 'field_site_address',
                 'field_work_description', 'field_quote_number', 'field_customer_due',
                 'field_execution_type', 'field_worker_id', 'field_contractor_id',
                 'field_visit_at', 'field_task_ids.field_review_state', 'field_closed_at')
    def _compute_field_work_queue(self):
        for lead in self:
            task = lead.field_task_ids[:1]
            assigned = (lead.field_contractor_id if lead.field_execution_type == 'subcontractor'
                        else lead.field_worker_id)
            if not lead.is_field_service:
                queue = False
            elif lead.field_closed_at:
                queue = 'paid'
            elif task.field_review_state == 'pending':
                queue = 'review'
            elif task.field_review_state == 'approved':
                queue = 'collection'
            elif task:
                queue = 'active'
            elif not (lead.partner_id and (lead.field_site_address or '').strip()
                      and (lead.field_work_description or '').strip()):
                queue = 'new'
            elif assigned and lead.field_visit_at:
                queue = 'active'
            elif ((lead.field_quote_number or '').strip() or lead.field_customer_due > 0
                  or assigned or lead.field_visit_at):
                queue = 'schedule'
            else:
                queue = 'quote'
            lead.field_work_queue = queue

    @api.model
    def _field_collection_queue_domain(self):
        # A financial projection may overlap an operational queue: billing before
        # execution is explicitly supported. Each query still returns each lead once.
        return [('is_field_service', '=', True), ('field_closed_at', '=', False),
                '|', ('field_customer_due', '>', 0), ('field_work_queue', '=', 'collection')]

    def _field_queue_guidance(self):
        self.ensure_one()
        queue = self.field_work_queue
        if queue == 'new':
            missing = [label for value, label in (
                (self.partner_id, 'לקוח'), ((self.field_site_address or '').strip(), 'כתובת ביצוע'),
                ((self.field_work_description or '').strip(), 'תיאור העבודה')) if not value]
            return 'יש להשלים: ' + ', '.join(missing), 'השלמת פרטים'
        if queue == 'quote':
            return 'הכינו הצעת מחיר והזינו את מספרה בכרטיס העבודה.', 'הכנת הצעה'
        if queue == 'schedule':
            return 'תאמו עם הלקוח, בחרו מבצע וקבעו מועד ביצוע בכרטיס העבודה.', 'תיאום ביצוע'
        if queue == 'review':
            return ('ביקור שלא הושלם — נדרש טיפול. בדקו את הסיבה והחזירו להמשך טיפול.'
                    if self.field_visit_result in ('followup', 'not_done') else
                    'בדקו את הדיווח והתמונות, ואז אשרו או החזירו לתיקון.'), 'בדיקת הדיווח'
        if queue == 'active':
            if self.field_report_state == 'changes_requested':
                return 'הדיווח הוחזר לתיקון. יש להשלים את ההנחיות בכרטיס העבודה.', 'מעקב אחר תיקון'
            if not self.field_task_ids:
                missing = self._field_progress_missing('field')
                if missing:
                    return 'לפני אישור השיבוץ יש להשלים: ' + ', '.join(missing), 'השלמת שיבוץ'
                return 'המבצע והמועד הוזנו. אשרו את השיבוץ כדי לפתוח משימה למבצע.', 'אישור שיבוץ'
            return 'השיבוץ אושר. יש לעקוב אחר הביצוע והדיווח בכרטיס העבודה.', 'מעקב אחר הביצוע'
        if queue == 'collection':
            if self.field_collection_status == 'unset':
                return 'הביצוע אושר. רשמו מסמך חיוב וסכום לגבייה.', 'רישום חיוב'
            if self.field_collection_status == 'paid':
                receipt = self.field_document_history_ids.filtered(lambda d: d.kind in ('receipt', 'invoice_receipt'))
                if not receipt:
                    return 'מלוא התשלום התקבל. יש לרשום מספר קבלה או חשבונית מס קבלה לפני הסגירה.', 'רישום קבלה'
                return 'הביצוע אושר, מלוא התשלום התקבל והקבלה נרשמה. אפשר לסגור את העבודה.', 'סגירת עבודה'
            return 'הביצוע אושר. יש להשלים את יתרת הגבייה ולתעד קבלה לפני הסגירה.', 'טיפול בגבייה'
        if queue == 'paid':
            return 'העבודה נסגרה. המסמכים והתשלומים נשמרו בכרטיס לעיון.', 'עיון בכרטיס'
        return '', 'המשך טיפול'

    @api.depends('name', 'phone', 'field_contractor_id.active', 'field_worker_id.active', 'partner_id.name', 'field_site_address', 'field_work_description',
                 'field_work_queue', 'field_report_state', 'field_visit_result',
                 'field_collection_status', 'field_task_ids', 'field_document_history_ids.kind')
    def _compute_workspace_context(self):
        super()._compute_workspace_context()
        for lead in self:
            lead.field_next_step, lead.field_hub_action = lead._field_queue_guidance()

    @api.depends('field_next_step')
    def _compute_field_attention(self):
        for lead in self:
            lead.field_attention_label = ('ממתינה לבדיקת דיווח'
                if lead.field_work_queue == 'review' and lead.field_visit_result in (False, 'completed')
                else lead.field_next_step)

    @api.model_create_multi
    def create(self, values_list):
        if any('field_work_queue' in vals for vals in values_list):
            raise AccessError('תור העבודה מחושב אוטומטית ואינו ניתן להזנה ידנית.')
        return super().create(values_list)

    def write(self, vals):
        if 'field_work_queue' in vals:
            raise AccessError('תור העבודה מחושב אוטומטית ואינו ניתן להזנה ידנית.')
        return super().write(vals)
