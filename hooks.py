import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

LEGACY_MODEL = 'x_tzk_domain_req'
LEGACY_PATH = 'tzk-domain'


def post_init_hook(cr, registry):
    """Take over the database-only version of the feature, if this database has it.

    * copies every x_tzk_domain_req record into saas.custom.domain (legacy_id keeps the link);
    * switches the old version off without deleting anything: the website server action
      tzk-domain is unpublished, the approve/activate/reject actions are unbound, and the
      old Domain Requests menu is archived. The old records stay as they were.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    if LEGACY_MODEL not in env:
        return
    _migrate_requests(env)
    _disable_legacy(env)


def _migrate_requests(env):
    New = env['saas.custom.domain'].with_context(mail_create_nolog=True, tracking_disable=True)
    done = set(New.search([('legacy_id', '!=', 0)]).mapped('legacy_id'))
    copied = skipped = 0
    for old in env[LEGACY_MODEL].search([], order='id'):
        if old.id in done:
            continue
        if not old.x_service_id or not old.x_client_id or not old.x_domain:
            skipped += 1
            continue
        vals = {
            'legacy_id': old.id,
            'domain': New.normalize_domain(old.x_domain),
            'service_id': old.x_service_id.id,
            'client_id': old.x_client_id.id,
            'workspace': old.x_ws_code or '',
            'email': old.x_email or '',
            'note': old.x_note or False,
            'state': old.x_status if old.x_status in dict(New._fields['state'].selection) else 'pending',
        }
        if vals['state'] == 'active':
            vals['activated_at'] = old.write_date
        try:
            with env.cr.savepoint():
                rec = New.create(vals)
                env.cr.execute('UPDATE saas_custom_domain SET create_date=%s WHERE id=%s',
                               (old.create_date, rec.id))
            copied += 1
        except Exception:
            _logger.exception('Domain request %s (%s) not migrated', old.id, old.x_domain)
            skipped += 1
    _logger.info('tzk_custom_domain: migrated %s domain requests, skipped %s', copied, skipped)


def _disable_legacy(env):
    Action = env['ir.actions.server'].with_context(active_test=False)
    portal_action = Action.search([('website_path', '=', LEGACY_PATH)])
    if portal_action:
        portal_action.write({'website_published': False})
    model_actions = Action.search([('model_id.model', '=', LEGACY_MODEL)])
    for action in model_actions:
        if action.binding_model_id:
            action.unlink_action()
    windows = env['ir.actions.act_window'].search([('res_model', '=', LEGACY_MODEL)])
    menus = env['ir.ui.menu'].with_context(active_test=False).search(
        [('action', 'in', ['ir.actions.act_window,%d' % w.id for w in windows])])
    menus.write({'active': False})
    _logger.info('tzk_custom_domain: disabled legacy portal action %s, unbound %s actions, archived %s menus',
                 portal_action.ids, len(model_actions), len(menus))
