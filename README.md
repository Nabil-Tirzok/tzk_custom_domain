# tzk_custom_domain

Customers connect their own domain (e.g. `erp.theirshop.com`) to a package of the SaaS
portal. Add-on to `tzk_oneclick_portal`; Odoo 15.

It is a separate module on purpose: updating `tzk_oneclick_portal` on live would overwrite
the portal views that were edited in place on the live database. Installing this module
only adds to them.

## Flow

| Status | Meaning | Next |
|---|---|---|
| Pending approval | Customer requested it on **Domain & URL** | Admin: Approve / Reject |
| Waiting for DNS | Approved; customer emailed the A record | Portal checks DNS every 5 min (cron) and on the customer's **Check DNS**; once the A record equals the expected IP it sends `dns-setup` to pilot |
| Setting up | Pilot is configuring nginx + HTTPS | Pilot's callback: `DNS OK` -> Active, `DNS failed` -> Failed. No answer within 1 h -> Failed |
| Active | Live; customer emailed | Admin: **Remove domain** sends `dns-remove` -> Removing -> Cancelled |
| Failed | Admins emailed | Admin: **Retry** (or Reject) |
| Rejected / Cancelled | Closed | Customer can request another domain |

Admin screen: SaaS Portal > Operations > Domain Requests.

## Settings

| Where | What |
|---|---|
| Server configuration > **Custom domain IP** | IP customers point their A record to, per server |
| `tzk.domain_a_record` (system parameter) | Fallback IP if the server has none |
| `tzk.domain_blocked_suffixes` | Comma list of domains customers may not use (plus every server's base URL) |
| `tzk.domain_allowed_service_status` | Package statuses that may have a domain (default `active`) |
| `tzk.domain_requests_per_hour` | Requests per client per hour (default 5) |

## Pilot contract

Sent through the portal's `_dispatch_to_pilot()` (HTTP or RabbitMQ, per server config):

```
POST /dns-setup   {company_name: <workspace subdomain>, custom_domain, provision_type, callback_url}
POST /dns-remove  {same fields}
```

Pilot calls back `/api/pilot/callback` with `service_type` `dns-setup` / `dns-remove` and
`status` `DNS Initializing`, then `DNS OK` or `DNS failed` (pilot's `DnsConfigureStatus`).
On failure the reason comes in `module_details` `{"error": "..."}` and is shown on the request.

Pilot's side (bare-metal only; branch `feature/custom-domain-https`, file
`app/provision_policy/baremetal_provisioning/custom_domain.py`) copies the workspace's
own nginx config for the domain, gets a Let's Encrypt certificate (certbot, webroot),
keeps the subdomain working, and sets `web.base.url`. Removal deletes the config
(also `tzk-dom-<domain>.conf` from the older domain_auto.py) and the certificate.

## Taking over the old version on live

Live has a database-only version of this feature (model `x_tzk_domain_req`, server actions
819-823, view 2659). On install, `hooks.post_init_hook`:

* copies every `x_tzk_domain_req` record into `saas.custom.domain` (`legacy_id` = old id);
* unpublishes the website action `tzk-domain`, unbinds the old approve/activate/reject
  actions and archives the old Domain Requests menu. Nothing is deleted.

Old requests that were activated by hand arrive as Active. **Remove domain** removes their
config if it is named `<domain>.conf` or `tzk-dom-<domain>.conf`; anything else must be
removed by hand.

## Local test

See `oneclick update/local-setup/`: `fake_pilot.sh` answers `dns-setup` / `dns-remove`
(a domain containing `fail` fails, `silent` never answers), and test domains like
`erp.localhost` resolve to 127.0.0.1, the local test server's custom domain IP.
