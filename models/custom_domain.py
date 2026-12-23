import datetime
import logging
import socket

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# A request in one of these states holds its domain and its package:
# no other request may use the same domain or the same package meanwhile.
OPEN_STATES = ('pending', 'approved', 'configuring', 'active', 'failed', 'removing')
DEFAULT_BLOCKED = 'brilliantrocket.com,brilliantrocket.cloud,tirzok.com,tplerp.com'
ALLOWED_CHARS = set('abcdefghijklmnopqrstuvwxyz0123456789-.')
# Pilot gets this long to answer a dns-setup / dns-remove before the request is marked failed.
PILOT_TIMEOUT = datetime.timedelta(hours=1)


class CustomDomainError(Exception):
    """A request the customer can fix. ``code`` is shown to the portal page."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class SaasCustomDomain(models.Model):
    _name = 'saas.custom.domain'
    _description = 'Custom Domain Request'
    _inherit = ['mail.thread']
    _order = 'id desc'
    _rec_name = 'domain'

    domain = fields.Char(required=True, index=True, readonly=True, tracking=True)
    service_id = fields.Many2one('saas.provisioned.service', string='Package', required=True,
                                 ondelete='cascade', index=True, readonly=True)
    client_id = fields.Many2one('saas.client', string='Client', required=True,
                                ondelete='cascade', index=True, readonly=True)
    workspace = fields.Char(string='Workspace ID', readonly=True)
    sub_url = fields.Char(related='service_id.full_url', string='Subdomain URL')
    server_id = fields.Many2one(related='service_id.server_config_id', string='Server')
    email = fields.Char(string='Client email', readonly=True)
    state = fields.Selection([
        ('pending', 'Pending approval'),
        ('approved', 'Waiting for DNS'),
        ('configuring', 'Setting up'),
        ('active', 'Active'),
        ('failed', 'Failed'),
        ('removing', 'Removing'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
    ], default='pending', required=True, index=True, tracking=True)
    note = fields.Char(help='Shown to the customer when the request is rejected.')
    expected_ip = fields.Char(compute='_compute_expected_ip', string='Expected IP')
    dns_ips = fields.Char(string='DNS answer', readonly=True,
                          help='IPv4 addresses the domain resolved to at the last check.')
    dns_ok = fields.Boolean(string='DNS correct', readonly=True)
    dns_checked_at = fields.Datetime(string='Last DNS check', readonly=True)
    pilot_sent_at = fields.Datetime(string='Sent to pilot', readonly=True)
    activated_at = fields.Datetime(readonly=True)
    error_message = fields.Text(readonly=True)
    legacy_id = fields.Integer(readonly=True, help='Id in the older x_tzk_domain_req model, if migrated.')

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _param(self, key, default=''):
        return self.env['ir.config_parameter'].sudo().get_param(key) or default

    @api.depends('service_id.server_config_id.custom_domain_ip')
    def _compute_expected_ip(self):
        fallback = self._param('tzk.domain_a_record')
        for rec in self:
            rec.expected_ip = (rec.service_id.server_config_id.custom_domain_ip or fallback or '').strip()

    @api.model
    def _blocked_suffixes(self):
        blocked = {s.strip().lower().lstrip('.') for s in
                   self._param('tzk.domain_blocked_suffixes', DEFAULT_BLOCKED).split(',') if s.strip()}
        for server in self.env['saas.server.config'].sudo().search([]):
            if server.base_url:
                blocked.add(server.base_url.strip().lower().lstrip('.'))
        return blocked

    @api.model
    def _allowed_service_states(self):
        return [s.strip() for s in self._param('tzk.domain_allowed_service_status', 'active').split(',') if s.strip()]

    @api.model
    def _hourly_limit(self):
        try:
            return int(self._param('tzk.domain_requests_per_hour', '5'))
        except ValueError:
            return 5

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @api.model
    def normalize_domain(self, value):
        """'https://ERP.Shop.com/path?x' -> 'erp.shop.com'"""
        d = (value or '').strip().lower()
        for prefix in ('https://', 'http://'):
            if d.startswith(prefix):
                d = d[len(prefix):]
        return d.split('/')[0].split('?')[0].split('#')[0].strip('.')

    @api.model
    def _check_domain_syntax(self, d):
        labels = d.split('.')
        if not d or len(d) > 253 or len(labels) < 2 or not set(d) <= ALLOWED_CHARS:
            return False
        if any(not lb or len(lb) > 63 or lb.startswith('-') or lb.endswith('-') for lb in labels):
            return False
        return labels[-1].isalpha() and len(labels[-1]) >= 2

    @api.constrains('domain', 'state', 'service_id')
    def _check_unique_open(self):
        for rec in self.filtered(lambda r: r.state in OPEN_STATES):
            others = self.search([('id', '!=', rec.id), ('state', 'in', OPEN_STATES), '|',
                                  ('domain', '=', rec.domain), ('service_id', '=', rec.service_id.id)])
            if others.filtered(lambda o: o.domain == rec.domain):
                raise ValidationError(_('The domain %s is already used by another request.') % rec.domain)
            if others:
                raise ValidationError(_('This package already has an open domain request.'))

    # ------------------------------------------------------------------
    # Customer actions (called by the portal controller, already sudo)
    # ------------------------------------------------------------------

    @api.model
    def portal_request(self, client, service, raw_domain, email):
        """Create a request for ``service`` of ``client``. Raises CustomDomainError."""
        d = self.normalize_domain(raw_domain)
        if not self._check_domain_syntax(d):
            raise CustomDomainError('invalid')
        if any(d == b or d.endswith('.' + b) for b in self._blocked_suffixes()):
            raise CustomDomainError('blocked')
        if service.client_id != client or service.status not in self._allowed_service_states():
            raise CustomDomainError('service')
        if self.search_count([('service_id', '=', service.id), ('state', 'in', OPEN_STATES)]):
            raise CustomDomainError('exists')
        if self.search_count([('domain', '=', d), ('state', 'in', OPEN_STATES)]) or \
                self.env['saas.provisioned.service'].sudo().search_count(
                    [('custom_domain', '=', d), ('id', '!=', service.id)]):
            raise CustomDomainError('taken')
        since = fields.Datetime.now() - datetime.timedelta(hours=1)
        if self.search_count([('client_id', '=', client.id), ('create_date', '>=', since)]) >= self._hourly_limit():
            raise CustomDomainError('rate')
        rec = self.create({
            'domain': d,
            'service_id': service.id,
            'client_id': client.id,
            'workspace': getattr(service, 'x_tzk_ws_code', False) or service.subdomain or '',
            'email': email or client.email or '',
        })
        rec._notify_admins()
        return rec

    def portal_cancel(self):
        """Customer withdraws the request (not possible once pilot is working on it)."""
        for rec in self:
            if rec.state not in ('pending', 'approved', 'failed'):
                raise CustomDomainError('notfound')
            rec._clear_service_domain()
            rec.write({'state': 'cancelled'})

    def portal_check(self):
        """Customer pressed Check DNS: check now, and start the setup if it is correct."""
        self.ensure_one()
        if self.state == 'approved':
            self._check_dns_and_configure()
        elif self.state == 'pending':
            self._check_dns()
        # 'failed' is retried by an admin (who is notified), not by the customer
        return self.portal_data()

    def portal_data(self):
        self.ensure_one()
        return {
            'req_id': self.id,
            'domain': self.domain,
            'status': self.state,
            'note': self.note or '' if self.state == 'rejected' else '',
            'error': self.error_message or '' if self.state == 'failed' else '',
            'expected_ip': self.expected_ip,
            'dns_ips': self.dns_ips or '',
            'dns_ok': self.dns_ok,
            'dns_checked': bool(self.dns_checked_at),
        }

    # ------------------------------------------------------------------
    # Admin actions (buttons on the request form)
    # ------------------------------------------------------------------

    def action_approve(self):
        for rec in self:
            if rec.state != 'pending':
                raise UserError(_('Only pending requests can be approved.'))
            if not rec.expected_ip:
                raise UserError(_('Set the custom domain IP on the server (or the system parameter '
                                  'tzk.domain_a_record) before approving.'))
            rec._set_service_domain(rec.domain, 'dns_pending')
            rec.write({'state': 'approved', 'error_message': False})
            rec._send_template('tzk_custom_domain.mail_domain_approved')
            # the record may already be correct: don't wait for the cron
            rec._check_dns_and_configure()

    def action_reject(self):
        for rec in self:
            if rec.state not in ('pending', 'approved', 'failed'):
                raise UserError(_('Only pending, waiting or failed requests can be rejected. '
                                  'Use Remove for an active domain.'))
            rec._clear_service_domain()
            rec.write({'state': 'rejected'})
            rec._send_template('tzk_custom_domain.mail_domain_rejected')

    def action_retry(self):
        for rec in self:
            if rec.state != 'failed':
                raise UserError(_('Only failed requests can be retried.'))
            rec.write({'state': 'approved', 'error_message': False})
            rec._check_dns_and_configure()

    def action_check_dns(self):
        for rec in self:
            if rec.state == 'approved':
                rec._check_dns_and_configure()
            else:
                rec._check_dns()

    def action_remove(self):
        """Take an active domain off the server (pilot action dns-remove)."""
        for rec in self:
            if rec.state != 'active':
                raise UserError(_('Only active domains can be removed.'))
            result = rec._dispatch('dns-remove')
            if result.get('success'):
                rec.write({'state': 'removing', 'pilot_sent_at': fields.Datetime.now(), 'error_message': False})
            else:
                rec.write({'error_message': _('Pilot did not accept the removal: %s') % (result.get('error') or '?')})
                rec.message_post(body=_('Removal not sent to pilot: %s') % (result.get('error') or '?'))

    # ------------------------------------------------------------------
    # DNS check and pilot
    # ------------------------------------------------------------------

    @api.model
    def _resolve_ipv4(self, domain):
        """IPv4 addresses the server's resolver returns for ``domain`` (empty if none)."""
        try:
            infos = socket.getaddrinfo(domain, None, socket.AF_INET, socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError):
            return []
        return sorted({info[4][0] for info in infos})

    def _check_dns(self):
        self.ensure_one()
        ips = self._resolve_ipv4(self.domain)
        ok = bool(self.expected_ip) and self.expected_ip in ips
        self.write({'dns_ips': ', '.join(ips), 'dns_ok': ok, 'dns_checked_at': fields.Datetime.now()})
        return ok

    def _check_dns_and_configure(self):
        """approved/failed + DNS correct -> ask pilot to set the domain up."""
        self.ensure_one()
        if self.state not in ('approved', 'failed'):
            return False
        if not self._check_dns():
            return False
        result = self._dispatch('dns-setup')
        if result.get('success'):
            self.write({'state': 'configuring', 'pilot_sent_at': fields.Datetime.now(), 'error_message': False})
            return True
        # pilot not reachable: stay where we are, the cron tries again
        self.write({'error_message': _('Could not reach pilot: %s') % (result.get('error') or '?')})
        _logger.warning('Custom domain %s: dns-setup not accepted by pilot: %s', self.domain, result)
        return False

    def _dispatch(self, action):
        self.ensure_one()
        service = self.service_id.sudo()
        server = service.server_config_id
        if not server or not service.subdomain:
            return {'success': False, 'error': 'package has no server or subdomain'}
        payload = {
            'company_name': service.subdomain,
            'custom_domain': self.domain,
            'provision_type': server.provision_type,
        }
        try:
            return service._dispatch_to_pilot(action, payload, server_config=server)
        except Exception as ex:  # missing JWT secret, RabbitMQ misconfig, ...
            _logger.exception('Custom domain %s: %s dispatch failed', self.domain, action)
            return {'success': False, 'error': str(ex)}

    def _on_pilot_result(self, success, message=None):
        """Called by the pilot callback (dns-setup / dns-remove)."""
        for rec in self:
            if rec.state == 'configuring':
                if success:
                    rec._set_service_domain(rec.domain, 'verified')
                    rec.write({'state': 'active', 'activated_at': fields.Datetime.now(), 'error_message': False})
                    rec._send_template('tzk_custom_domain.mail_domain_active')
                else:
                    rec._set_service_domain(rec.domain, 'failed')
                    rec.write({'state': 'failed', 'error_message': message or _('Pilot could not configure the domain.')})
                    rec._notify_admins(failed=True)
            elif rec.state == 'removing':
                if success:
                    rec._clear_service_domain()
                    rec.write({'state': 'cancelled', 'error_message': False})
                else:
                    rec.write({'state': 'active', 'error_message': message or _('Pilot could not remove the domain.')})

    @api.model
    def _cron_process(self):
        """Every few minutes: check DNS of approved/failed requests, time out silent pilot jobs."""
        for rec in self.search([('state', '=', 'approved')]):
            try:
                rec._check_dns_and_configure()
                self.env.cr.commit()
            except Exception:
                self.env.cr.rollback()
                _logger.exception('Custom domain cron failed for request %s', rec.id)
        limit = fields.Datetime.now() - PILOT_TIMEOUT
        for rec in self.search([('state', 'in', ('configuring', 'removing')), ('pilot_sent_at', '<', limit)]):
            rec._on_pilot_result(False, _('No answer from pilot within %s.') % PILOT_TIMEOUT)

    # ------------------------------------------------------------------
    # Package fields and mails
    # ------------------------------------------------------------------

    def _set_service_domain(self, domain, status):
        service = self.service_id.sudo()
        vals = {'custom_domain': domain, 'custom_domain_status': status}
        if status == 'verified':
            vals['custom_domain_verified_at'] = fields.Datetime.now()
        if self.dns_ips:
            vals['custom_domain_resolved_ip'] = self.dns_ips.split(',')[0].strip()
        service.write({'custom_domain': domain})
        if service.subdomain_id:
            service.subdomain_id.sudo().write(vals)

    def _clear_service_domain(self):
        service = self.service_id.sudo()
        if service.custom_domain == self.domain:
            service.write({'custom_domain': False})
            if service.subdomain_id:
                service.subdomain_id.sudo().write({'custom_domain': False, 'custom_domain_status': 'unverified'})

    def _send_template(self, xmlid):
        template = self.env.ref(xmlid, raise_if_not_found=False)
        if template and self.email:
            template.sudo().send_mail(self.id, force_send=False)

    def _notify_admins(self, failed=False):
        admins = self.env.ref('base.group_system').sudo().users.filtered('email')
        if not admins:
            return
        xmlid = 'tzk_custom_domain.mail_domain_admin_failed' if failed else 'tzk_custom_domain.mail_domain_admin_new'
        template = self.env.ref(xmlid, raise_if_not_found=False)
        if template:
            template.sudo().send_mail(self.id, force_send=False,
                                      email_values={'email_to': ','.join(admins.mapped('email'))})
