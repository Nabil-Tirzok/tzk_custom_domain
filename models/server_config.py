from odoo import fields, models


class ServerConfig(models.Model):
    _inherit = 'saas.server.config'

    custom_domain_ip = fields.Char(
        string='Custom domain IP',
        help="Public IPv4 address customers point their own domain to (DNS A record) "
             "for workspaces on this server. Empty: the system parameter "
             "tzk.domain_a_record is used.",
    )
