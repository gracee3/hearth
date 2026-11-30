#!/usr/bin/env python3
"""Bounded unprivileged worker; only this process visits untrusted provider pages."""
import http.client
import json
import os
import re
from pathlib import Path
import socket
import ssl
import sys
import time
from urllib.parse import parse_qsl, urljoin, urlsplit

from model import origin, propose, safe_url

HTTP_PROBE = 'http://connectivitycheck.gstatic.com/generate_204'
HTTPS_PROBES = [('https://cp.cloudflare.com/generate_204', 204, b''),
                ('https://detectportal.firefox.com/success.txt', 200, b'success\n')]
ROOT = Path(__file__).resolve().parent


def fetch(url, network, limit=65536):
    safe_url(url, network)
    parsed = urlsplit(url)
    cls = http.client.HTTPSConnection if parsed.scheme == 'https' else http.client.HTTPConnection
    connection = cls(parsed.hostname, timeout=4)
    try:
        connection.request('GET', (parsed.path or '/') + ('?' + parsed.query if parsed.query else ''),
                           headers={'User-Agent': 'Hearth-Connectivity/1', 'Accept': '*/*', 'Connection': 'close'})
        response = connection.getresponse()
        body = response.read(limit + 1)
        if len(body) > limit:
            return {'error': 'response_limit'}
        return {'status': response.status, 'body': body, 'location': response.getheader('Location'),
                'content_type': response.getheader('Content-Type', '')}
    except socket.gaierror:
        return {'error': 'dns_failed'}
    except ssl.SSLError:
        return {'error': 'tls_failed'}
    except (OSError, http.client.HTTPException):
        return {'error': 'unreachable'}
    finally:
        connection.close()


def verify(network, request=fetch):
    checks = []
    for url, status, body in HTTPS_PROBES:
        response = request(url, network, limit=512)
        checks.append({'endpoint': origin(url), 'verified': response.get('status') == status and response.get('body') == body,
                       'error': response.get('error', '')})
    return {'verified': all(item['verified'] for item in checks), 'checks': checks}


def detect(context, request=fetch):
    network = context['subnet']
    verified = verify(network, request)
    if verified['verified']:
        return {'state': 'online', 'connectivity': verified}
    capport = context.get('capport_url')
    if capport:
        try:
            if urlsplit(capport).scheme != 'https':
                raise ValueError('CAPPORT API requires HTTPS')
            response = request(capport, network, limit=16384)
            if response.get('status') == 200 and response.get('content_type', '').split(';')[0].strip() == 'application/captive+json':
                info = json.loads(response['body'])
                if info.get('captive') is True and isinstance(info.get('user-portal-url'), str):
                    return {'state': 'captive', 'url': safe_url(info['user-portal-url'], network), 'source': 'capport', 'connectivity': verified}
        except (ValueError, TypeError, KeyError):
            pass
    url = HTTP_PROBE
    for _ in range(4):
        response = request(url, network)
        if response.get('status') in (301, 302, 303, 307, 308) and response.get('location'):
            try:
                target = safe_url(urljoin(url, response['location']), network)
            except ValueError:
                return {'state': 'uncertain', 'reason': 'Portal redirect targets a forbidden address', 'connectivity': verified}
            if origin(target) != origin(HTTP_PROBE) or urlsplit(target).path != urlsplit(HTTP_PROBE).path:
                return {'state': 'captive', 'url': target, 'source': 'http_redirect', 'connectivity': verified}
            url = target
            continue
        if response.get('status') == 200 and response.get('body', b'').strip():
            return {'state': 'captive', 'url': url, 'source': 'http_interception', 'connectivity': verified}
        if response.get('error') == 'dns_failed' and all(c['error'] == 'dns_failed' for c in verified['checks']):
            state = 'dns_failed'
        elif response.get('error') == 'unreachable' and not any(c['verified'] for c in verified['checks']):
            state = 'offline'
        else:
            state = 'degraded'
        return {'state': state, 'connectivity': verified, 'reason': 'Independent HTTPS connectivity could not be verified'}
    return {'state': 'uncertain', 'reason': 'HTTP redirect limit reached', 'connectivity': verified}


# This is fixed application inspection code, never code loaded from a profile.
DOM_SCRIPT = r'''() => {
 const one = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)];
 const visible = e => !!e && !!(e.getClientRects().length) && getComputedStyle(e).visibility !== 'hidden';
 const f=one('#hsFormId'), t=one('#hsEulaTxtId'), a=one('#hsAcceptCkbId'), b=one('#hsContinueId');
 const text = document.body.innerText || '';
 const inputs=all('input,select,textarea,button');
 const fields=inputs.map(e=>({tag:e.tagName.toLowerCase(),type:(e.type||'').toLowerCase(),name:e.name||'',id:e.id||'',required:!!e.required,form:e.form?.id||'',value:e.type==='hidden'?'':e.value||''}));
 const extras=inputs.filter(e=> !((e===t && e.tagName==='TEXTAREA' && e.readOnly) || (e===a && e.type==='checkbox') || (e===b && ['submit','button'].includes(e.type)) || (e.tagName==='INPUT' && e.type==='hidden' && e.form===f && /^(redirect|redir|url|lang|language|hsRedirect\w*|hsLang\w*)$/i.test(e.name))));
 const action=f ? new URL(f.action,location.href) : null;
 const links=all('a[href]').map(e=>({text:e.innerText.trim(),url:e.href}));
 return {origin:location.origin,title:document.title,terms:t?.innerText||t?.value||'',page_text:text.slice(0,32769),
 oversize:text.length>32768 || (t?.innerText||t?.value||'').length>32768,
 counts:Object.fromEntries(Object.entries({form:'#hsFormId',terms:'#hsEulaTxtId',accept:'#hsAcceptCkbId',submit:'#hsContinueId'}).map(([k,s])=>[k,all(s).length])),
 forms_total:all('form').length,method:f?.method.toUpperCase(), action_origin:action?.origin,action_path:action?.pathname,action_query:action?.search||'',encoding:f?.enctype,button_override:!!b && (b.hasAttribute('formaction') || b.hasAttribute('formmethod')),
 submit_text:(b?.innerText||b?.value||'').trim(),accept_type:a?.type,submit_control:!!b && b.form===f && (b.tagName==='BUTTON' || ['submit','button'].includes(b.type)),
 visible_controls:visible(a)&&visible(b)&&visible(t),fields,blocked_fields:extras.length,
 frames:all('iframe,frame').length,captcha:!!one('[class*="captcha" i],[id*="captcha" i],input[type="password"],input[type="email"],input[type="tel"],input[type="file"]') || /captcha|credit card|payment required/i.test(text),
 payment:/\b(pay\s+now|purchase|checkout|billing|payment|credit\s*card|subscription|subscribe)\b|[$€£]\s*\d/i.test(text),
 external_terms:links.some(l=> /terms|privacy|policy|conditions/i.test(l.text) && l.url!==location.href && !l.url.startsWith(location.href.split('#')[0]+'#')),
 links:links.map(l=>l.text+' '+l.url.split('?')[0].split('#')[0])};
}'''


def inspect_page(page, profile):
    dom = page.evaluate(DOM_SCRIPT)
    return propose(dom, profile)


def permit_submission(token, fingerprint):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect('/run/hearth-captive/permit.sock')
        client.sendall(json.dumps({'token': token, 'fingerprint': fingerprint}).encode() + b'\n')
        with client.makefile('rb') as stream:
            return json.loads(stream.readline(1025)).get('permitted') is True


def browse(url, context, expected=None, fixture=None, permit_token=None):
    from playwright.sync_api import sync_playwright
    profile = json.loads((ROOT / 'watchguard-acceptance-v1.json').read_text())
    safe_url(url, context['subnet'])
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, chromium_sandbox=True, args=['--disable-quic'])
        try:
            browser_context = browser.new_context(service_workers='block', accept_downloads=False)
            browser_context.route_web_socket('**/*', lambda ws: ws.close())
            page = browser_context.new_page()
            page.set_default_timeout(8000)
            allowed_origin = origin(url)
            budget = {'requests': 0, 'bytes': 0, 'armed': False, 'posted': False}
            def route_request(route):
                request = route.request
                budget['requests'] += 1
                try:
                    safe_url(request.url, context['subnet'])
                    same = origin(request.url) == allowed_origin
                    if not same or budget['requests'] > 48 or budget['bytes'] > 2*1024*1024:
                        return route.abort()
                    if request.method not in ('GET', 'HEAD'):
                        if not (budget['armed'] and not budget['posted'] and request.method == 'POST'
                                and urlsplit(request.url).path == profile['action_path'] and not urlsplit(request.url).query and request.is_navigation_request() and request.frame == page.main_frame):
                            return route.abort()
                        if len(request.post_data or '') > 16384 or request.headers.get('content-type', '').split(';')[0] != 'application/x-www-form-urlencoded':
                            return route.abort()
                        fields = parse_qsl(request.post_data or '', keep_blank_values=True, max_num_fields=32)
                        for name, value in fields:
                            if re.fullmatch(r'(redirect|redir|url|lang|language|hsRedirect\w*|hsLang\w*)', name, re.I):
                                continue
                            if name not in approved_values or approved_values[name] != value:
                                return route.abort()
                        if fixture is None and not permit_submission(permit_token, expected['fingerprint']):
                            return route.abort()
                        budget['posted'] = True
                    if request.resource_type in ('image', 'media', 'font'):
                        return route.abort()
                    if fixture is not None:
                        body = '<html><title>Submitted fixture</title></html>' if request.method == 'POST' else fixture
                        return route.fulfill(status=200, content_type='text/html', body=body)
                    # Bound every response before passing bytes to Chromium. No retries/redirect following here.
                    response = route.fetch(timeout=8000, max_redirects=0, max_retries=0)
                    length = response.headers.get('content-length')
                    if length and int(length) > 1024*1024:
                        return route.abort()
                    body = response.body()
                    budget['bytes'] += len(body)
                    if budget['bytes'] > 2*1024*1024:
                        return route.abort()
                    return route.fulfill(response=response, body=body)
                except Exception:
                    return route.abort()
            browser_context.route('**/*', route_request)
            page.on('dialog', lambda dialog: dialog.dismiss())
            page.goto(url, wait_until='domcontentloaded', timeout=15000)
            page.wait_for_timeout(250)
            plan = inspect_page(page, profile)
            if not expected:
                return {'plan': plan, 'submitted': False}
            if not plan['recognized'] or plan['fingerprint'] != expected.get('fingerprint') or plan['portal_origin'] != expected.get('portal_origin') or plan['actions'] != expected.get('actions'):
                return {'state': 'approval_changed', 'plan': plan, 'submitted': False}
            # No profile-provided JavaScript or selectors are executed.
            page.locator('#hsAcceptCkbId').check()
            approved_dom = page.evaluate(DOM_SCRIPT)
            checked = propose(approved_dom, profile)
            if not checked['recognized'] or checked['fingerprint'] != plan['fingerprint'] or not page.locator('#hsContinueId').is_enabled():
                return {'state': 'approval_changed', 'plan': checked, 'submitted': False}
            approved_values = {field['name']: field['value'] for field in approved_dom['fields']
                               if field['form'] == 'hsFormId' and field['name'] and field['type'] != 'hidden'}
            budget['armed'] = True
            try:
                with page.expect_navigation(wait_until='domcontentloaded', timeout=10000):
                    page.locator('#hsContinueId').click()
            except Exception:
                pass  # HTTPS verification, not navigation or button state, decides success.
            return {'state': 'submitted' if budget['posted'] else 'submission_failed', 'plan': plan, 'submitted': budget['posted']}
        finally:
            browser.close()


def dashboard_self_test(plan):
    from playwright.sync_api import sync_playwright
    calls = []
    manual_view = {'state':'stopped','active':False,'verifying':False}
    saved = {'network_key':'a'*64,'ssid_hex':'53504c','portal_origin':'http://portal.example.test','auto_authenticate':True,'approved_utc':'2026-01-01T00:00:00Z','terms':'Synthetic remembered terms'}
    approvals = [saved]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, chromium_sandbox=True)
        try:
            context = browser.new_context(service_workers='block')
            def handle(route):
                path = urlsplit(route.request.url).path
                if path == '/api/status':
                    data = {'adapter_present': True, 'state': 'COMPLETED', 'ssid': 'Synthetic SPL', 'addresses': ['192.0.2.20'], 'wpa3_supported': True, 'connecting': False, 'message': ''}
                    return route.fulfill(json=data)
                if path == '/api/portal/status':
                    return route.fulfill(json={'state': 'awaiting_approval', 'plan': {**plan, 'terms': '<img src=x onerror=alert(1)> Synthetic terms'}, 'review_id': 'fixture-review', 'busy': False})
                if path == '/api/portal/manual':
                    return route.fulfill(json=manual_view)
                if path == '/api/portal/approvals':
                    return route.fulfill(json={'approvals':approvals})
                if path.startswith('/api/portal/manual/'):
                    calls.append((path,route.request.post_data_json))
                    if path.endswith('/start'):
                        manual_view.update(state='active',active=True,remaining_seconds=300,expires_at='2099-01-01T00:00:00Z',ssh_forward='ssh synthetic fixture command')
                    elif path.endswith('/verify'):manual_view['connectivity']={'verified':True}
                    else:manual_view.update(state='stopped',active=False)
                    return route.fulfill(json=manual_view)
                if path.startswith('/api/portal/approvals/'):
                    calls.append((path,route.request.post_data_json))
                    if path.endswith('/view'):return route.fulfill(json=saved)
                    if path.endswith('/disable'):saved['auto_authenticate']=False
                    if path.endswith('/forget'):approvals.clear()
                    return route.fulfill(json={'approvals':approvals})
                if path.startswith('/api/portal/'):
                    calls.append((path, route.request.post_data_json))
                    return route.fulfill(json={'accepted': True})
                assets = {'/': ('index.html','text/html'), '/app.js': ('app.js','text/javascript'), '/style.css': ('style.css','text/css')}
                if path in assets:
                    name, mime = assets[path]
                    return route.fulfill(content_type=mime, body=(ROOT/name).read_text())
                return route.abort()
            context.route('**/*', handle)
            page = context.new_page()
            page.goto('https://hearth.example.test/')
            page.locator('#portal-once').wait_for()
            for button, endpoint in [('portal-once','approve-once'),('portal-remember','approve-remember'),('portal-retry','retry'),('portal-cancel','cancel')]:
                page.locator('#'+button).click()
                page.wait_for_function("document.getElementById('portal-message').textContent.length > 0")
                assert calls[-1][0] == '/api/portal/'+endpoint
                if endpoint.startswith('approve'):
                    assert calls[-1][1] == {'review_id': 'fixture-review', 'fingerprint': plan['fingerprint']}
                page.locator('#portal-message').evaluate("e => e.textContent = ''")
            for button, endpoint in [('proxy-start','start'),('proxy-verify','verify'),('proxy-stop','stop')]:
                page.locator('#'+button).click()
                page.wait_for_function("document.getElementById('proxy-message').textContent.length > 0")
                assert calls[-1][0] == '/api/portal/manual/'+endpoint
                page.locator('#proxy-message').evaluate("e=>e.textContent=''")
            page.locator('#approvals-list').get_by_role('button',name='View',exact=True).click()
            page.locator('#approval-terms').wait_for()
            assert page.locator('#approval-terms').inner_text()=='Synthetic remembered terms'
            page.locator('#approvals-list').get_by_role('button',name='Disable',exact=True).click()
            page.wait_for_function("document.getElementById('approvals-message').textContent.includes('disabled')")
            page.locator('#approvals-list').get_by_role('button',name='Forget',exact=True).click()
            page.wait_for_function("document.getElementById('approvals-list').textContent.includes('No remembered')")
            assert page.locator('#portal-terms img').count() == 0
            assert '<img' in page.locator('#portal-terms').inner_text()
            return True
        finally:
            browser.close()


def self_test(fixture_path):
    html = Path(fixture_path).read_text()
    context = {'subnet': '192.0.2.0/24'}
    url = 'http://portal.example.test/'
    plan = browse(url, context, fixture=html)['plan']
    assert plan['recognized'], plan['reasons']
    assert browse(url, context, expected=plan, fixture=html)['submitted']
    changed = browse(url, context, expected=plan, fixture=html.replace('Acceptable use', 'Changed policy: acceptable use'))
    assert changed['state'] == 'approval_changed' and not changed['submitted']
    for alteration in [html.replace('</form>', '<input type="password" name="password"></form>'),
                       html.replace('</form>', '<div class="captcha">Human challenge</div></form>'),
                       html.replace('</form>', '<p>Payment required: $5</p></form>'),
                       html.replace('action="/wgcgi.cgi"', 'action="http://wrong.example.test/wgcgi.cgi"')]:
        result = browse(url, context, expected=plan, fixture=alteration)
        assert not result['submitted'] and not result['plan']['recognized']
    changed_after_check = html.replace('this.checked">', "this.checked;document.body.appendChild(document.createElement('iframe'))\">")
    guarded = browse(url, context, expected=plan, fixture=changed_after_check)
    assert guarded['state'] == 'approval_changed' and not guarded['submitted'] and not guarded['plan']['recognized']
    wrong = browse('http://changed.example.test/', context, expected=plan, fixture=html)
    assert not wrong['submitted'] and wrong['state'] == 'approval_changed'
    no_submit = html.replace('method="post"', 'onsubmit="event.preventDefault()" method="post"')
    failed_plan = browse(url, context, fixture=no_submit)['plan']
    failed = browse(url, context, expected=failed_plan, fixture=no_submit)
    assert not failed['submitted'] and failed['state'] == 'submission_failed'
    assert dashboard_self_test(plan)
    return {'offline_fixture': 'passed', 'cases': ['recognition', 'checkbox_and_submission', 'changed_terms', 'password', 'captcha', 'payment', 'wrong_form_origin', 'unsupported_change_after_checkbox', 'changed_portal_origin', 'submission_failure', 'dashboard_controls', 'untrusted_text_rendering']}


def main(job):
    assert os.geteuid() != 0, 'Worker must never run as root'
    if job.get('mode') == 'self-test':
        assert set(os.listdir('/sys/class/net')) == {'lo'}, 'Offline fixture unit must have no external network'
        return self_test(job['fixture'])
    assert set(os.listdir('/sys/class/net')) == {'lo', 'uplink'}, 'Unexpected network namespace'
    context = job['context']
    detected = detect(context)
    if detected['state'] != 'captive':
        return detected
    try:
        result = browse(detected['url'], context, job.get('approval'), permit_token=job.get('permit_token'))
    except Exception:
        return {'state': 'uncertain', 'reason': 'Portal could not be inspected safely; retry or use manual assistance', 'connectivity': detected['connectivity']}
    if result.get('submitted'):
        for delay in (1, 3):
            time.sleep(delay)
            connected = verify(context['subnet'])
            if connected['verified']:
                return {'state': 'online', 'submitted': True, 'connectivity': connected, 'plan': result['plan']}
        return {'state': 'authentication_failed', 'submitted': True, 'plan': result['plan'], 'connectivity': connected,
                'reason': 'Acceptance was submitted, but independent HTTPS connectivity failed'}
    return {'state': result.get('state', 'awaiting_approval'), 'plan': result['plan'],
            'connectivity': detected['connectivity'], 'submitted': False}


if __name__ == '__main__':
    try:
        job = json.loads(sys.stdin.buffer.read(131073))
        result = main(job)
    except Exception:
        result = {'state': 'error', 'reason': 'Isolated worker failed; no connectivity success is assumed'}
        if isinstance(locals().get('job'), dict) and job.get('mode') == 'self-test':
            import traceback
            result['offline_error'] = traceback.format_exc()[-8000:]
    print(json.dumps(result, ensure_ascii=True))
