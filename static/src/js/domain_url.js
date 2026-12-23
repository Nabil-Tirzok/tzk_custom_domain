/* Portal page "Domain & URL" (template tzk_custom_domain.portal_domain_url_page).
 * Talks to the JSON routes in controllers/main.py. */
(function () {
    'use strict';

    var ERR = {
        invalid: 'This domain is not valid. Example: erp.yourshop.com',
        blocked: 'You cannot use this domain.',
        service: 'This package cannot use a custom domain yet.',
        exists: 'This package already has a domain request.',
        taken: 'This domain is already used by another request.',
        rate: 'Too many requests. Please try again later.',
        notfound: 'Request not found.',
        noclient: 'No account found.',
    };
    var BTN = 'padding:8px 14px;border:0;border-radius:8px;background:#2563EB;color:#fff;cursor:pointer;';
    var BTN2 = 'padding:8px 14px;border:1px solid #CBD5E1;border-radius:8px;background:#fff;cursor:pointer;';

    function el(tag, text, style) {
        var e = document.createElement(tag);
        if (text) { e.textContent = text; }
        if (style) { e.setAttribute('style', style); }
        return e;
    }

    function call(path, params) {
        return fetch('/my/custom-domain/' + path, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({jsonrpc: '2.0', method: 'call', params: params || {}}),
        }).then(function (r) { return r.json(); }).then(function (j) {
            return j.result || {ok: false, error: 'server'};
        });
    }

    function errText(j) {
        return (j && ERR[j.error]) || 'Something went wrong. Please try again.';
    }

    function dnsResult(it, box) {
        if (!it.dns_checked) { return; }
        var ip = it.expected_ip;
        if (it.dns_ok) {
            box.appendChild(el('div', 'DNS is correct. Your domain is being set up.', 'margin-top:6px;font-weight:700;color:#16A34A;'));
        } else if (it.dns_ips) {
            box.appendChild(el('div', 'This domain points to ' + it.dns_ips + '. It must point to ' + ip + '.', 'margin-top:6px;font-weight:700;color:#DC2626;'));
        } else {
            box.appendChild(el('div', 'Not found yet. Check the record and try again in a few minutes.', 'margin-top:6px;font-weight:700;color:#B45309;'));
        }
    }

    function dnsBox(it, withCheck, note, reload) {
        var d = el('div', '', 'background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:10px;margin-top:8px;font-size:13px;');
        d.appendChild(el('div', 'Type: A   Host: ' + it.domain + '   Value: ' + (it.expected_ip || '-'), 'font-weight:700;'));
        d.appendChild(el('div', 'Add this record at your domain provider (DNS settings). Once it points to us, your domain is set up automatically with HTTPS. DNS changes can take up to 24 hours.', 'margin-top:6px;color:#64748B;'));
        if (withCheck) {
            var ck = el('button', 'Check DNS', 'margin-top:8px;' + BTN);
            ck.addEventListener('click', function () {
                ck.disabled = true;
                ck.textContent = 'Checking...';
                call('check', {req_id: it.req_id}).then(function (j) {
                    if (j.ok) { reload(); } else { note.textContent = errText(j); ck.disabled = false; ck.textContent = 'Check DNS'; }
                }).catch(function () { note.textContent = 'Could not check now. Try again.'; ck.disabled = false; ck.textContent = 'Check DNS'; });
            });
            d.appendChild(ck);
        }
        dnsResult(it, d);
        return d;
    }

    function cancelButton(it, note, reload) {
        var cb = el('button', 'Cancel request', 'margin-top:10px;' + BTN2);
        cb.addEventListener('click', function () {
            cb.disabled = true;
            call('cancel', {req_id: it.req_id}).then(function (j) {
                if (j.ok) { reload(); } else { note.textContent = errText(j); cb.disabled = false; }
            });
        });
        return cb;
    }

    function requestForm(it, box, note, reload) {
        if (it.status === 'rejected') {
            box.appendChild(el('div', 'Your last request was not approved. ' + (it.note || '') + ' You can try another domain.', 'font-size:12px;color:#DC2626;margin-bottom:8px;'));
        }
        box.appendChild(el('div', 'Use your own domain, for example erp.yourshop.com or yourshop.com.', 'font-size:13px;color:#475569;margin-bottom:8px;'));
        var row = el('div', '', 'display:flex;gap:8px;flex-wrap:wrap;');
        var inp = el('input', '', 'flex:1;min-width:220px;padding:10px;border:1px solid #CBD5E1;border-radius:8px;');
        inp.setAttribute('type', 'text');
        inp.setAttribute('placeholder', 'erp.yourshop.com');
        var rb = el('button', 'Request this domain', 'padding:10px 16px;border:0;border-radius:8px;background:#2563EB;color:#fff;font-weight:700;cursor:pointer;');
        rb.addEventListener('click', function () {
            note.textContent = '';
            rb.disabled = true;
            call('request', {service_id: it.id, domain: inp.value}).then(function (j) {
                if (j.ok) { reload(); } else { note.textContent = errText(j); rb.disabled = false; }
            });
        });
        row.appendChild(inp);
        row.appendChild(rb);
        box.appendChild(row);
    }

    function card(it, reload) {
        var box = el('div', '', 'border:1px solid #E2E8F0;border-radius:12px;padding:14px;margin-bottom:12px;');
        var head = el('div', '', 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;');
        head.appendChild(el('span', it.ws || 'Package', 'font-weight:800;color:#0F172A;'));
        head.appendChild(el('span', it.url, 'font-size:12px;color:#2563EB;'));
        box.appendChild(head);
        var note = el('div', '', 'font-size:12px;margin-top:8px;color:#DC2626;');
        var st = it.status;
        if (st === 'active') {
            box.appendChild(el('div', 'Your domain is active: https://' + it.domain, 'font-weight:700;color:#16A34A;'));
        } else if (st === 'configuring') {
            box.appendChild(el('div', 'Setting up ' + it.domain + ' (server and HTTPS certificate). This usually takes a few minutes.', 'font-weight:700;color:#2563EB;'));
        } else if (st === 'removing') {
            box.appendChild(el('div', 'Removing ' + it.domain + '...', 'font-weight:700;color:#64748B;'));
        } else if (st === 'pending') {
            box.appendChild(el('div', 'Waiting for approval: ' + it.domain, 'font-weight:700;color:#B45309;'));
            box.appendChild(el('div', 'We will review your request. You can already add the DNS record:', 'font-size:13px;color:#475569;margin-top:4px;'));
            box.appendChild(dnsBox(it, false, note, reload));
            box.appendChild(cancelButton(it, note, reload));
        } else if (st === 'approved') {
            box.appendChild(el('div', 'Approved. Waiting for DNS: ' + it.domain, 'font-weight:700;color:#B45309;'));
            box.appendChild(dnsBox(it, true, note, reload));
            box.appendChild(cancelButton(it, note, reload));
        } else if (st === 'failed') {
            box.appendChild(el('div', 'We could not set up ' + it.domain + ' yet. Our team has been notified and will retry. You do not need to do anything.', 'font-weight:700;color:#DC2626;'));
            box.appendChild(cancelButton(it, note, reload));
        } else {
            requestForm(it, box, note, reload);
        }
        box.appendChild(note);
        return box;
    }

    function start() {
        var root = document.getElementById('tzk-dom-list');
        if (!root) { return; }
        function load() {
            call('list').then(function (j) {
                while (root.firstChild) { root.removeChild(root.firstChild); }
                if (!j.ok) { root.appendChild(el('div', 'Please log in again.', 'color:#DC2626;')); return; }
                if (!j.items.length) {
                    root.appendChild(el('div', 'You have no active package yet. After your package is active you can add your own domain here.', 'color:#64748B;'));
                    return;
                }
                var busy = false;
                j.items.forEach(function (it) {
                    root.appendChild(card(it, load));
                    busy = busy || it.status === 'configuring' || it.status === 'removing';
                });
                if (busy) { setTimeout(load, 15000); }
            }).catch(function () { root.textContent = 'Could not load. Please refresh.'; });
        }
        load();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
})();
