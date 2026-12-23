import logging

from odoo import http
from odoo.http import request

from ..models.custom_domain import CustomDomainError

_logger = logging.getLogger(__name__)


class CustomDomainPortal(http.Controller):
    """JSON endpoints behind the portal page Domain & URL (static/src/js/domain_url.js)."""

    def _client(self):
        user = request.env.user
        if not user or not user.share:
            return None
        return request.env['saas.client'].sudo().search([('user_id', '=', user.id)], limit=1) or None

    def _services(self, client):
        Req = request.env['saas.custom.domain'].sudo()
        return request.env['saas.provisioned.service'].sudo().search(
            [('client_id', '=', client.id), ('status', 'in', Req._allowed_service_states())])

    def _own_request(self, client, req_id):
        try:
            req_id = int(req_id)
        except (TypeError, ValueError):
            return None
        req = request.env['saas.custom.domain'].sudo().search(
            [('id', '=', req_id), ('client_id', '=', client.id)], limit=1)
        return req or None

    def _run(self, fn):
        client = self._client()
        if not client:
            return {'ok': False, 'error': 'noclient'}
        try:
            return fn(client)
        except CustomDomainError as ex:
            request.env.cr.rollback()
            return {'ok': False, 'error': ex.code}

    @http.route('/my/custom-domain/list', type='json', auth='user', website=True)
    def domain_list(self, **kw):
        def run(client):
            Req = request.env['saas.custom.domain'].sudo()
            items = []
            for svc in self._services(client):
                req = Req.search([('service_id', '=', svc.id), ('state', '!=', 'cancelled')],
                                 order='id desc', limit=1)
                item = {
                    'id': svc.id,
                    'ws': getattr(svc, 'x_tzk_ws_code', False) or svc.subdomain or '',
                    'url': svc.full_url or '',
                    'domain': '', 'status': '', 'req_id': 0,
                    'expected_ip': Req.new({'service_id': svc.id}).expected_ip,
                }
                if req:
                    item.update(req.portal_data())
                items.append(item)
            return {'ok': True, 'items': items}
        return self._run(run)

    @http.route('/my/custom-domain/request', type='json', auth='user', website=True)
    def domain_request(self, service_id=None, domain=None, **kw):
        def run(client):
            svc = self._services(client).filtered(lambda s: str(s.id) == str(service_id))
            if not svc:
                raise CustomDomainError('service')
            req = request.env['saas.custom.domain'].sudo().portal_request(
                client, svc, domain, request.env.user.email)
            return {'ok': True, 'req_id': req.id}
        return self._run(run)

    @http.route('/my/custom-domain/cancel', type='json', auth='user', website=True)
    def domain_cancel(self, req_id=None, **kw):
        def run(client):
            req = self._own_request(client, req_id)
            if not req:
                raise CustomDomainError('notfound')
            req.portal_cancel()
            return {'ok': True}
        return self._run(run)

    @http.route('/my/custom-domain/check', type='json', auth='user', website=True)
    def domain_check(self, req_id=None, **kw):
        def run(client):
            req = self._own_request(client, req_id)
            if not req:
                raise CustomDomainError('notfound')
            return dict(req.portal_check(), ok=True)
        return self._run(run)
