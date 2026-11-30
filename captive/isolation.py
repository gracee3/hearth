"""Root-only, fixed Alfa namespace plumbing. Never moves/reconfigures a LAN/WAN link."""
import ipaddress
import hashlib
import json
from pathlib import Path
import subprocess

NS = 'hearth-captive-wifi'
HOST = 'hc-wifi-host'
SOURCE = '169.254.231.2'
TABLE = '10423'
PREF = '10423'
RUNTIME = Path('/run/hearth-captive')
MARKER = RUNTIME / 'namespace-owned'
NFT_TABLE = 'hearth_captive'
TAG = 'hearth-captive-owned'
JOB_UNIT = 'hearth-captive-job.service'
VERIFY_UNIT = None
LINK_SUBNET = '169.254.231.0/30'
HOST_ADDRESS = '169.254.231.1'


def command(*args, input=None, tolerate=False):
    result = subprocess.run(list(args), input=input, capture_output=True, text=True, timeout=10)
    if result.returncode and not tolerate:
        raise RuntimeError('Isolation operation failed: ' + args[0])
    return result.stdout


def context():
    try:
        data = json.loads(command('/usr/bin/networkctl', '--json=short', 'status', 'wan-wifi'))
        if data.get('AdministrativeState') != 'configured' or data.get('CarrierState') != 'carrier':
            return None
        address = next(a for a in data.get('Addresses', []) if a.get('Family') == 2 and a.get('ConfigSource') == 'DHCPv4')
        route = next(r for r in data.get('Routes', []) if r.get('Family') == 2 and r.get('DestinationPrefixLength') == 0 and r.get('Table') == 254 and r.get('Gateway'))
        ip = str(ipaddress.IPv4Address(bytes(address['Address'])))
        gateway = str(ipaddress.IPv4Address(bytes(route['Gateway'])))
        subnet = str(ipaddress.ip_network(ip + '/' + str(address['PrefixLength']), strict=False))
        dns = [str(ipaddress.IPv4Address(bytes(d['Address']))) for d in data.get('DNS', []) if d.get('Family') == 2][:3]
        if not dns or not data.get('SSID') or '\ufffd' in data['SSID'] or not data.get('BSSID'):
            return None
        # WPA status provides security identity, never credentials.
        status = command('/usr/sbin/wpa_cli', '-p', '/run/hearth-wpa', '-i', 'wan-wifi', 'status')
        values = dict(line.split('=', 1) for line in status.splitlines() if '=' in line)
        if values.get('wpa_state') != 'COMPLETED' or not values.get('key_mgmt'):
            return None
        value = {'wan': 'wan-wifi', 'ifindex': data['Index'], 'address': ip, 'subnet': subnet,
                 'gateway': gateway, 'dns': dns, 'ssid_hex': data['SSID'].encode().hex(),
                 'ssid': data['SSID'], 'bssid': ':'.join(f'{b:02x}' for b in data['BSSID']),
                 'security': values.get('key_mgmt', 'unknown'), 'network_id': values.get('id', '')}
        # systemd versions differ in RFC 8910 exposure. Only explicit advertised or
        # administrator-configured API URLs are consumed; never guess an API URL.
        capport = data.get('CaptivePortal') or data.get('DHCPv4Client', {}).get('CaptivePortal')
        config = Path('/etc/hearth/captive.json')
        if config.exists():
            capport = json.loads(config.read_text()).get('capport_urls', {}).get('wan-wifi', capport)
        if isinstance(capport, str):
            value['capport_url'] = capport
        return value
    except (OSError, ValueError, KeyError, StopIteration, RuntimeError, subprocess.TimeoutExpired):
        return None


def nft_rules(ctx):
    subnet = ipaddress.ip_network(ctx['subnet'])
    gateway = ipaddress.ip_address(ctx['gateway'])
    if gateway not in subnet or subnet.overlaps(ipaddress.ip_network('10.42.0.0/24')) or subnet.overlaps(ipaddress.ip_network(LINK_SUBNET)):
        raise ValueError('WAN addressing overlaps management/isolation network')
    dns = ', '.join(str(ipaddress.IPv4Address(a)) for a in ctx['dns'])
    # The early guard can DROP even when another base chain accepts. Existing
    # router chain needs explicit narrow allows because its default is DROP.
    return f'''table inet {NFT_TABLE} {{
 chain input {{ type filter hook input priority -20; policy accept;
  iifname "{HOST}" drop
 }}
 chain forward {{ type filter hook forward priority -20; policy accept;
  iifname "{HOST}" meta nfproto != ipv4 drop
  oifname "{HOST}" meta nfproto != ipv4 drop
  iifname "{HOST}" ip saddr != {SOURCE} drop
  iifname "{HOST}" fib daddr type local drop
  iifname "{HOST}" ip daddr {{ 0.0.0.0/8, 10.42.0.0/24, 127.0.0.0/8, 169.254.0.0/16, 224.0.0.0/4, 240.0.0.0/4 }} drop
  iifname "{HOST}" oifname != "wan-wifi" drop
  oifname "{HOST}" iifname != "wan-wifi" drop
  oifname "{HOST}" ct state {{ established, related }} accept
  oifname "{HOST}" drop
  iifname "{HOST}" ip daddr {{ {dns} }} udp dport 53 accept
  iifname "{HOST}" ip daddr {{ {dns} }} tcp dport 53 accept
  iifname "{HOST}" ip daddr {{ 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 }} ip daddr != {subnet} drop
  iifname "{HOST}" tcp dport {{ 80, 443 }} accept
  iifname "{HOST}" drop
 }}
 chain nat {{ type nat hook postrouting priority 99; policy accept;
  ip saddr {SOURCE} oifname "wan-wifi" masquerade
 }}
}}
add rule inet hearth forward iifname "{HOST}" oifname "wan-wifi" ip saddr {SOURCE} accept comment "{TAG}"
add rule inet hearth forward iifname "wan-wifi" oifname "{HOST}" ip daddr {SOURCE} ct state established,related accept comment "{TAG}"
'''


def signature():
    rules = json.loads(command('/usr/sbin/nft', '-j', 'list', 'table', 'inet', NFT_TABLE))
    stable = [entry for entry in rules.get('nftables', []) if 'metainfo' not in entry]
    if not stable:
        raise RuntimeError('Isolation firewall is missing')
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def cleanup():
    owned = MARKER.is_file() and not MARKER.is_symlink() and MARKER.stat().st_uid == 0
    if not owned and (Path('/sys/class/net/' + HOST).exists() or Path('/run/netns/' + NS).exists()
                      or command('/usr/sbin/ip', '-4', 'route', 'show', 'table', TABLE, tolerate=True).strip()):
        raise RuntimeError('Reserved isolation resources exist without an ownership marker; refusing to remove them')
    command('/usr/bin/systemctl', 'stop', JOB_UNIT, tolerate=True)
    if VERIFY_UNIT:
        command('/usr/bin/systemctl', 'stop', VERIFY_UNIT, tolerate=True)
    command('/usr/sbin/ip', 'link', 'del', HOST, tolerate=True)
    # Remove only exact names/handles reserved by this feature. No global flush.
    listing = command('/usr/sbin/nft', '-j', '-a', 'list', 'chain', 'inet', 'hearth', 'forward', tolerate=True)
    try:
        for entry in json.loads(listing).get('nftables', []):
            rule = entry.get('rule', {})
            if rule.get('comment') == TAG:
                command('/usr/sbin/nft', 'delete', 'rule', 'inet', 'hearth', 'forward', 'handle', str(int(rule['handle'])), tolerate=True)
    except (ValueError, KeyError):
        pass
    command('/usr/sbin/nft', 'delete', 'table', 'inet', NFT_TABLE, tolerate=True)
    command('/usr/sbin/ip', '-4', 'rule', 'del', 'pref', PREF, 'from', SOURCE + '/32', 'table', TABLE, tolerate=True)
    command('/usr/sbin/ip', '-4', 'route', 'flush', 'table', TABLE, tolerate=True)
    command('/usr/sbin/ip', 'link', 'del', HOST, tolerate=True)
    command('/usr/sbin/ip', 'netns', 'del', NS, tolerate=True)
    MARKER.unlink(missing_ok=True)


def setup(ctx):
    rules = nft_rules(ctx)
    cleanup()
    RUNTIME.mkdir(mode=0o755, parents=True, exist_ok=True)
    MARKER.write_text('hearth-captive-v1\n')
    MARKER.chmod(0o600)
    try:
        # Route table has an unreachable default BEFORE the policy rule exists:
        # missing WAN routes can never fall through to another WAN/main table.
        command('/usr/sbin/ip', '-4', 'route', 'add', 'unreachable', 'default', 'metric', '32767', 'table', TABLE)
        command('/usr/sbin/ip', '-4', 'route', 'add', ctx['subnet'], 'dev', 'wan-wifi', 'scope', 'link', 'table', TABLE)
        command('/usr/sbin/ip', '-4', 'route', 'add', 'default', 'via', ctx['gateway'], 'dev', 'wan-wifi', 'metric', '10', 'table', TABLE)
        command('/usr/sbin/ip', '-4', 'rule', 'add', 'pref', PREF, 'from', SOURCE + '/32', 'table', TABLE)
        command('/usr/sbin/nft', '-c', '-f', '-', input=rules)
        command('/usr/sbin/nft', '-f', '-', input=rules)
        command('/usr/sbin/ip', 'netns', 'add', NS)
        command('/usr/sbin/ip', 'link', 'add', HOST, 'type', 'veth', 'peer', 'name', 'uplink', 'netns', NS)
        command('/usr/sbin/ip', 'addr', 'add', HOST_ADDRESS + '/30', 'dev', HOST)
        command('/usr/sbin/ip', 'link', 'set', HOST, 'up')
        command('/usr/sbin/ip', '-n', NS, 'addr', 'add', SOURCE + '/30', 'dev', 'uplink')
        command('/usr/sbin/ip', '-n', NS, 'link', 'set', 'uplink', 'up')
        command('/usr/sbin/ip', '-n', NS, 'link', 'set', 'lo', 'up')
        command('/usr/sbin/ip', '-n', NS, 'route', 'add', 'default', 'via', HOST_ADDRESS)
        RUNTIME.mkdir(mode=0o755, parents=True, exist_ok=True)
        (RUNTIME / 'resolv.conf').write_text(''.join('nameserver ' + a + '\n' for a in ctx['dns']) + 'options timeout:2 attempts:1\n')
        (RUNTIME / 'resolv.conf').chmod(0o644)
        (RUNTIME / 'nsswitch.conf').write_text('passwd: files\ngroup: files\nhosts: files dns\nnetworks: files\n')
        (RUNTIME / 'nsswitch.conf').chmod(0o644)
        route = json.loads(command('/usr/sbin/ip', '-j', '-4', 'route', 'get', '1.1.1.1', 'from', SOURCE, 'iif', HOST))
        if not route or route[0].get('dev') != 'wan-wifi' or str(route[0].get('table')) != TABLE:
            raise RuntimeError('WAN policy routing could not be verified')
    except Exception:
        cleanup()
        raise
