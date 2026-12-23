{
    'name': 'SaaS Portal: Custom Domains',
    'version': '15.0.1.0.0',
    'category': 'Services',
    'summary': 'Customers connect their own domain to a package; pilot sets up nginx and HTTPS',
    'description': """
Customer-facing "Domain & URL" flow for the SaaS portal:

* the customer requests a domain for a package (portal page Domain & URL);
* an admin approves or rejects it (SaaS Portal > Operations > Domain Requests);
* after approval the portal checks the domain's DNS from the server (cron and
  the customer's "Check DNS" button) and, once the A record points to the
  server, asks pilot to configure it (pilot action ``dns-setup``);
* pilot's callback marks the request Active or Failed.

Built as a separate add-on so that installing it does not overwrite the
portal module's views (which are edited in place on the live database).
On install it takes over the requests of the older database-only version
(model ``x_tzk_domain_req``) and switches that version off.
""",
    'author': 'Tirzok',
    'website': 'https://tirzokerp.com',
    'depends': ['tzk_oneclick_portal', 'website', 'mail'],
    'data': [
        'security/ir.model.access.csv',
        'data/mail_templates.xml',
        'data/cron.xml',
        'views/custom_domain_views.xml',
        'views/server_config_views.xml',
        'views/portal_templates.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
