import json
import logging

from odoo import models

_logger = logging.getLogger(__name__)

# Statuses pilot sends for dns-setup (odoo_pilot app/enums.py DnsConfigureStatus),
# lower-cased by process_callback. 'active'/'running' kept for older pilots.
DNS_OK = {'dns ok', 'active', 'running', 'success'}
DNS_FAILED = {'dns failed', 'failed', 'error'}
DNS_ACTIONS = ('dns-setup', 'dns-remove')


class PilotCallbackService(models.AbstractModel):
    _inherit = 'saas.pilot.callback.service'

    def process_callback(self, sub_domain, status, service_type=None, module_details=None):
        kind = (service_type or '').strip().lower()
        if kind not in DNS_ACTIONS:
            return super().process_callback(sub_domain, status, service_type=service_type,
                                            module_details=module_details)
        if not sub_domain:
            raise ValueError('sub_domain is required')
        status = (status or '').strip().lower()
        registry = self.env['saas.subdomain.registry'].sudo().with_context(active_test=False).search(
            [('subdomain', '=', sub_domain)], limit=1)
        service = registry.provisioned_service_id
        if not service:
            raise ValueError("Subdomain '%s' has no package" % sub_domain)
        waiting = 'configuring' if kind == 'dns-setup' else 'removing'
        req = self.env['saas.custom.domain'].sudo().search(
            [('service_id', '=', service.id), ('state', '=', waiting)], limit=1)
        result = {'type': kind, 'sub_domain': sub_domain, 'status': status,
                  'request_id': req.id or False}
        if not req:
            _logger.warning('%s callback for %s (%s): no request waiting for it, ignored.',
                            kind, sub_domain, status)
            result['ignored'] = True
        elif status in DNS_OK:
            req._on_pilot_result(True)
        elif status in DNS_FAILED:
            req._on_pilot_result(False, 'Pilot: %s' % (_error_from(module_details) or status))
        else:
            # e.g. 'dns initializing': still working
            req.message_post(body='Pilot: %s' % status)
        return result


def _error_from(module_details):
    """Pilot sends the failure reason as module_details {"error": "..."} (dict or JSON text)."""
    details = module_details
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            return details.strip()[:2000] or None
    if isinstance(details, dict) and details.get('error'):
        return str(details['error'])[:2000]
    return None
