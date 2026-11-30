"""Synthetic loopback SOCKS protocol tests; no upstream DNS or internet access."""
import json
import os
import tempfile
import socket
import socketserver
import struct
import threading
import time

from socks import Proxy, UnixProxy, read_exact


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            while data := self.request.recv(8192): self.request.sendall(data)
        except OSError: pass


def run_fixture():
    context={'address':'192.0.2.20','subnet':'192.0.2.0/24'}
    dns=[]
    def resolver(host,port,*args):
        dns.append(host)
        return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',port))]
    with socketserver.ThreadingTCPServer(('127.0.0.1',0),Echo) as echo:
        echo.daemon_threads=True
        threading.Thread(target=echo.serve_forever,daemon=True).start()
        connector=lambda address,port:socket.create_connection(echo.server_address,timeout=2)
        proxy=Proxy(('127.0.0.1',0),context,time.monotonic()+15,peer='127.0.0.1',connector=connector,resolver=resolver)
        thread=threading.Thread(target=proxy.run,daemon=True);thread.start()
        def client():
            stream=socket.create_connection(proxy.server_address,timeout=2);stream.settimeout(2)
            stream.sendall(b'\x05\x01\x00');assert read_exact(stream,2)==b'\x05\x00'
            return stream
        try:
            def exercise():
                with client() as stream:
                    name=b'fixture.example.test'
                    # Fragmented frames exercise exact-length parsing.
                    for part in (b'\x05\x01\x00\x03',bytes([len(name)]),name,struct.pack('!H',443)):
                        stream.sendall(part)
                    assert read_exact(stream,10)[1]==0
                    stream.sendall(b'synthetic\x00data');assert read_exact(stream,14)==b'synthetic\x00data'
                    stream.shutdown(socket.SHUT_WR)
                    assert stream.recv(1)==b''
            failures=[]
            def concurrent():
                try:exercise()
                except Exception as error:failures.append(repr(error))
            clients=[threading.Thread(target=concurrent) for _ in range(4)]
            for c in clients:c.start()
            for c in clients:c.join(3)
            assert not failures and all(not c.is_alive() for c in clients),failures
            assert dns==['fixture.example.test']*4
            for request,expected in [(b'\x05\x02\x00\x01',7),(b'\x05\x03\x00\x01',7),(b'\x05\x01\x00\x04',8),
                                      (b'\x05\x01\x00\x01'+socket.inet_aton('127.0.0.1')+struct.pack('!H',22),2)]:
                with client() as stream:
                    stream.sendall(request);assert read_exact(stream,10)[1]==expected
            with socket.create_connection(proxy.server_address,timeout=2) as stream:
                stream.sendall(b'\x05\x01\x02');assert read_exact(stream,2)==b'\x05\xff'
            stalled=socket.create_connection(proxy.server_address,timeout=2)
            proxy.deadline=time.monotonic()+0.1
            thread.join(2);assert not thread.is_alive()
            stalled.settimeout(1);assert stalled.recv(1)==b'';stalled.close()
        finally:
            proxy.close_all();thread.join(2);echo.shutdown()
    with tempfile.TemporaryDirectory() as directory:
        path=directory+'/proxy.sock'
        proxy=UnixProxy(path,context,time.monotonic()+5,[os.getuid()])
        thread=threading.Thread(target=proxy.run,daemon=True);thread.start()
        try:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(2);client.connect(path);client.sendall(b'\x05\x01\x00')
                assert read_exact(client,2)==b'\x05\x00'
            proxy.allowed_uids=set()
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(2);client.connect(path)
                assert client.recv(1)==b''
        finally:
            proxy.close_all();thread.join(2)
        os.unlink(path)
        try:
            with socket.socket(socket.AF_UNIX) as client:client.connect(path)
            raise AssertionError('Stopped Unix endpoint remained accessible')
        except FileNotFoundError:pass
    return {'proxy_fixture':'passed','cases':['remote_hostname_resolution','fragmented_handshake','binary_relay','half_close','concurrent_clients','unsupported_commands','ipv6_rejected','policy_denial','auth_method_rejected','expiry_closes_connections','unix_peer_credentials','missing_endpoint_fails_closed']}


if __name__=='__main__':print(json.dumps(run_fixture()))
