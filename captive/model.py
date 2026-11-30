"""Pure consent model. Profiles contain data, never caller-supplied code/selectors."""
import hashlib
import ipaddress
import json
import re
import unicodedata
from urllib.parse import urlsplit

MAX_TERMS = 32768


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def origin(url):
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError('Invalid portal URL')
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Only HTTP(S) portal addresses without embedded credentials are supported')
    port = parsed.port
    if port not in (None, 80 if parsed.scheme == 'http' else 443):
        raise ValueError('Nonstandard portal ports require manual review outside this implementation')
    host = parsed.hostname.encode('idna').decode('ascii').lower()
    if ':' in host:
        raise ValueError('IPv6 portal endpoints are not supported yet')
    if not re.fullmatch(r'[a-z0-9.-]+', host):
        raise ValueError('Invalid portal hostname')
    return parsed.scheme + '://' + host


def safe_url(url, wan_network):
    """DNS is also constrained by the namespace firewall, including rebinding."""
    origin(url)
    host = urlsplit(url).hostname
    if host.lower() in ('localhost', 'hearth.home.arpa', 'rpiiv.local') or host.lower().endswith('.local'):
        raise ValueError('Management/local destinations are forbidden')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return url
    if address.version != 4 or address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified or address in ipaddress.ip_network('10.42.0.0/24'):
        raise ValueError('Management/reserved destinations are forbidden')
    if not address.is_global and address not in ipaddress.ip_network(wan_network):
        raise ValueError('Private portal address is outside the selected WAN subnet')
    return url


def network_key(context):
    return digest({key: context[key] for key in ('wan', 'ssid_hex', 'bssid', 'security', 'gateway')})


def propose(dom, profile):
    """Fail closed on ambiguities; caller displays reasons and plain text only."""
    reasons = []
    terms = normalize(dom.get('terms', ''))
    if not terms or len(terms) > MAX_TERMS or dom.get('oversize'):
        reasons.append('Terms are missing or exceed the review limit')
    for key in ('form', 'terms', 'accept', 'submit'):
        if dom.get('counts', {}).get(key) != 1:
            reasons.append('Required WatchGuard controls are missing or ambiguous')
    if dom.get('forms_total', 1) != 1:
        reasons.append('Additional forms require manual review')
    if dom.get('method') != profile['method'] or dom.get('action_path') != profile['action_path']:
        reasons.append('Unexpected authentication form')
    if dom.get('action_query') or dom.get('button_override') or dom.get('encoding', 'application/x-www-form-urlencoded') != 'application/x-www-form-urlencoded':
        reasons.append('Unexpected form encoding, query or submit override')
    if dom.get('action_origin') != dom.get('origin'):
        reasons.append('Authentication changes portal origin')
    if normalize(dom.get('submit_text', '')).casefold() != profile['submit_text'].casefold():
        reasons.append('Unexpected submit action; only Continue acceptance is supported')
    if dom.get('accept_type') != 'checkbox' or not dom.get('submit_control'):
        reasons.append('Unexpected acceptance controls')
    if dom.get('blocked_fields') or dom.get('frames') or dom.get('captcha') or dom.get('payment') or dom.get('external_terms'):
        reasons.append('Credentials, extra controls, CAPTCHA, payments, frames or external terms require manual review')
    if not dom.get('visible_controls'):
        reasons.append('Acceptance controls or terms are not visible')
    normalized = {'schema': 1, 'template': profile['id'], 'origin': dom.get('origin'),
                  'title': normalize(dom.get('title', '')), 'terms': terms,
                  'page_text': normalize(dom.get('page_text', '')),
                  'form': {'method': dom.get('method'), 'path': dom.get('action_path'),
                           'encoding': dom.get('encoding', 'application/x-www-form-urlencoded'),
                           'fields': sorted(dom.get('fields', []), key=canonical)},
                  'links': sorted(dom.get('links', [])), 'actions': profile['actions']}
    return {'schema': 1, 'recognized': not reasons, 'provider': 'WatchGuard-style acceptance',
            'template': profile['id'], 'portal_origin': dom.get('origin'), 'title': normalized['title'],
            'terms': terms[:MAX_TERMS], 'page_text': normalized['page_text'][:MAX_TERMS],
            'terms_hash': digest(terms), 'requirements_hash': digest(normalized['form']),
            'fingerprint': digest(normalized), 'actions': profile['actions'] if not reasons else [],
            'reasons': reasons, 'transport': 'HTTPS' if str(dom.get('origin', '')).startswith('https:') else 'HTTP (provider terms and acceptance are not encrypted)'}


def approval_matches(approval, context, plan):
    return bool(plan.get('recognized') and approval and approval.get('schema') == 1
                and approval.get('auto_authenticate') is True
                and approval.get('network_key') == network_key(context)
                and approval.get('fingerprint') == plan.get('fingerprint')
                and approval.get('portal_origin') == plan.get('portal_origin')
                and approval.get('actions') == plan.get('actions'))
