"""Explicit, shell-only pilot change. No install hook or RPC entry point."""
from odoo import Command
from odoo.exceptions import AccessError, ValidationError

ROLES = {
    'K': ('base.group_system', 'base.group_erp_manager', 'field_work_photos.group_field_finance'),
    'operations': ('field_work_photos.group_restricted_operations',),
    'contractor': ('field_work_photos.group_field_contractor',),
    'dispatcher': ('field_work_photos.group_field_dispatcher',),
}


def prepare(env, company_id, assignments, *, apply=False):
    """Require verified uid, login, partner id and desired role per existing account."""
    if not env.user.has_group('base.group_system') or env.company.id != company_id:
        raise AccessError('נדרש מנהל בחברה המאומתת.')
    if not assignments:
        raise ValidationError('אין חשבונות מאומתים.')
    plan = {}
    for uid, login, partner, role in assignments:
        user = env['res.users'].browse(uid).exists()
        if (not user or not user.active or user.login != login or user.partner_id.id != partner
                or user.company_ids.ids != [company_id] or uid in plan or role not in ROLES
                or uid in (env.uid, env.ref('base.user_root').id)
                or user.share != (role == 'contractor')):
            raise ValidationError('זהות, חברה או סוג חשבון לא תואמים. אין להמיר משתמשים קיימים.')
        if role == 'K' and (login != 'irisline74@gmail.com' or user.name != 'kobiabudi'):
            raise ValidationError('זהות מנהל הפיילוט לא אומתה.')
        if role != 'K' and any(user.has_group(g) for g in ROLES['K']):
            raise AccessError('יש להסדיר הרשאות יתר בנפרד.')
        if role == 'contractor' and not user.has_group('base.group_portal'):
            raise AccessError('נדרש חשבון פורטל מאומת.')
        plan[uid] = {'role': role, 'previous_groups': sorted(user.groups_id.ids),
                     'previous_home':user.action_id.id}
    previous = env.company.name
    if apply:
        with env.cr.savepoint():
            for uid, change in plan.items():
                role = change['role']
                vals = {'groups_id': [Command.link(env.ref(xmlid).id) for xmlid in ROLES[role]]}
                if role == 'operations':
                    vals['action_id'] = env.ref('field_work_photos.action_field_dashboard').id
                env['res.users'].browse(uid).write(vals)
            env.company.name = 'בראשית מקור המים'
    return {'applied':apply, 'accounts':plan, 'previous_company':previous}
