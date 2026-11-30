#!/usr/bin/env python3
"""IPv4 SOCKS5 TCP CONNECT for explicitly started SSH-forwarded web sessions."""
import ipaddress
import json
import os
import re
import select
import socket
import socketserver
import struct
import sys
import threading
import time

PORTS = {80, 443}
MAX_CLIENTS = 16
MAX_BYTES = 64 * 1024 * 1024


def allowed_address(address, context):
    ip = ipaddress.IPv4Address(address)
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    if ip in ipaddress.ip_network('10.42.0.0/24') or str(ip) == context['address']:
        return False
    return ip.is_global or ip in ipaddress.ip_network(context['subnet'])


def resolve(host, port, context, resolver=socket.getaddrinfo):
    if port not in PORTS or not isinstance(host, str) or len(host) > 253:
        raise PermissionError('Destination denied')
    host = host.rstrip('.').encode('idna').decode('ascii').lower()
    if not re.fullmatch(r'[a-z0-9.-]+', host) or host in ('localhost', 'hearth.home.arpa') or host.endswith(('.local', '.localhost', '.home.arpa')):
        raise PermissionError('Destination denied')
    addresses = list(dict.fromkeys(item[4][0] for item in resolver(host, port, socket.AF_INET, socket.SOCK_STREAM)))[:8]
    if not addresses or not all(allowed_address(a, context) for a in addresses):
        raise PermissionError('Destination denied')
    return addresses


def read_exact(stream, count):
    result = bytearray()
    while len(result) < count:
        chunk = stream.recv(count - len(result))
        if not chunk:
            raise EOFError()
        result.extend(chunk)
    return bytes(result)


class Proxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, address, context, deadline, *, peer='169.254.232.1', connector=None, resolver=socket.getaddrinfo):
        self.context, self.deadline, self.peer = context, deadline, peer
        self.connector, self.resolver = connector, resolver
        self.slots = threading.BoundedSemaphore(MAX_CLIENTS)
        self.lock = threading.Lock()
        self.clients = set()
        self.bytes = 0
        self.stopped = threading.Event()
        super().__init__(address, Handler)
        self.timeout = 0.2

    def process_request(self, request, address):
        if (self.peer is not None and address[0] != self.peer) or self.stopped.is_set() or time.monotonic() >= self.deadline or not self.slots.acquire(False):
            request.close()
            return
        with self.lock:
            self.clients.add(request)
        try:
            super().process_request(request, address)
        except Exception:
            with self.lock:
                self.clients.discard(request)
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self.lock:
                self.clients.discard(request)
            self.slots.release()

    def close_all(self):
        self.stopped.set()
        with self.lock:
            for client in list(self.clients):
                try: client.shutdown(socket.SHUT_RDWR)
                except OSError: pass
                client.close()
        self.server_close()

    def run(self):
        try:
            while not self.stopped.is_set() and time.monotonic() < self.deadline and self.bytes < MAX_BYTES:
                self.handle_request()
        finally:
            self.close_all()


class UnixProxy(Proxy):
    address_family = socket.AF_UNIX

    def __init__(self, address, context, deadline, allowed_uids):
        self.allowed_uids = set(allowed_uids)
        super().__init__(address, context, deadline, peer=None)
        os.chmod(address, 0o666)  # Kernel peer UID is checked before reading any SOCKS bytes.

    def process_request(self, request, address):
        _, uid, _ = struct.unpack('3i', request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in self.allowed_uids:
            request.close()
            return
        # The base class performs all remaining deadline/concurrency accounting.
        super().process_request(request, None)


class Handler(socketserver.BaseRequestHandler):
    def reply(self, code, address=('0.0.0.0', 0)):
        self.request.sendall(bytes([5, code, 0, 1]) + socket.inet_aton(address[0]) + struct.pack('!H', address[1]))

    def handle(self):
        upstream = None
        replied = False
        self.request.settimeout(5)
        try:
            version, methods = read_exact(self.request, 2)
            if version != 5 or not methods:
                return
            offered = read_exact(self.request, methods)
            if 0 not in offered:
                self.request.sendall(b'\x05\xff')
                return
            self.request.sendall(b'\x05\x00')  # SSH authenticates access; no separate SOCKS credentials.
            version, command, reserved, kind = read_exact(self.request, 4)
            if version != 5 or reserved != 0:
                return
            if command != 1:
                self.reply(7)
                return
            if kind == 1:
                host = socket.inet_ntoa(read_exact(self.request, 4))
            elif kind == 3:
                length = read_exact(self.request, 1)[0]
                if not length: raise PermissionError()
                host = read_exact(self.request, length).decode('ascii')
            else:
                self.reply(8)
                return
            port = struct.unpack('!H', read_exact(self.request, 2))[0]
            addresses = resolve(host, port, self.server.context, self.server.resolver)
            if self.server.stopped.is_set() or time.monotonic() >= self.server.deadline:
                return
            for address in addresses[:4]:
                try:
                    upstream = self.server.connector(address, port) if self.server.connector else socket.create_connection((address, port), timeout=5)
                    break
                except OSError: pass
            if upstream is None:
                self.reply(4)
                return
            self.reply(0, upstream.getsockname())
            replied = True
            self.relay(upstream)
        except PermissionError:
            if not replied:
                try: self.reply(2)
                except OSError: pass
        except (OSError, EOFError, UnicodeError, ValueError):
            if not replied:
                try: self.reply(1)
                except OSError: pass
        finally:
            if upstream:
                upstream.close()

    def relay(self, upstream):
        downstream = self.request
        peers = {downstream: upstream, upstream: downstream}
        buffers = {downstream: bytearray(), upstream: bytearray()}
        readers = set(peers)
        last_io = time.monotonic()
        for stream in peers: stream.setblocking(False)
        while (readers or any(buffers.values())) and not self.server.stopped.is_set() and time.monotonic() < min(self.server.deadline, last_io + 60):
            readable, writable, _ = select.select([s for s in readers if len(buffers[peers[s]]) < 65536], [s for s,b in buffers.items() if b], [], 0.2)
            for stream in readable:
                try: data = stream.recv(16384)
                except BlockingIOError: continue
                if not data:
                    readers.remove(stream)
                    if not buffers[peers[stream]]:
                        try: peers[stream].shutdown(socket.SHUT_WR)
                        except OSError: pass
                    continue
                with self.server.lock:
                    self.server.bytes += len(data)
                    if self.server.bytes > MAX_BYTES:
                        self.server.stopped.set()
                        return
                buffers[peers[stream]].extend(data)
                last_io = time.monotonic()
            for stream in writable:
                try: sent = stream.send(buffers[stream])
                except BlockingIOError: continue
                del buffers[stream][:sent]
                last_io = time.monotonic()
                if not buffers[stream] and peers[stream] not in readers:
                    try: stream.shutdown(socket.SHUT_WR)
                    except OSError: pass


if __name__ == '__main__':
    try:
        assert os.geteuid() != 0
        assert set(os.listdir('/sys/class/net')) == {'lo', 'uplink'}
        job = json.loads(sys.stdin.buffer.read(8193))
        if job.get('mode') == 'verify':
            from worker import verify
            print(json.dumps(verify(job['context']['subnet'])), flush=True)
        else:
            with UnixProxy('/run/hearth-manual-access/proxy.sock', job['context'], job['deadline'], job['allowed_uids']) as proxy:
                print(json.dumps({'ready': True}), flush=True)
                proxy.run()
    except Exception:
        print(json.dumps({'error': 'Manual session stopped or unavailable'}), flush=True)
        sys.exit(1)
