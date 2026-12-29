import sys

try:
    import twisted.protocols.policies
    original_unregister = twisted.protocols.policies.WrappingFactory.unregisterProtocol
    def patched_unregister(self, p):
        try:
            original_unregister(self, p)
        except KeyError:
            pass
    twisted.protocols.policies.WrappingFactory.unregisterProtocol = patched_unregister

    original_wrapper_connectionLost = twisted.protocols.policies.ProtocolWrapper.connectionLost
    def patched_wrapper_connectionLost(self, reason):
        if getattr(self, '_connection_lost_recursing', False):
            return
        self._connection_lost_recursing = True
        try:
            original_wrapper_connectionLost(self, reason)
        finally:
            self._connection_lost_recursing = False
    twisted.protocols.policies.ProtocolWrapper.connectionLost = patched_wrapper_connectionLost
    print("[PATCH] Twisted policies patch applied successfully.", file=sys.stderr, flush=True)
except Exception as e:
    print(f"[PATCH-ERROR] Failed to patch twisted policies: {e}", file=sys.stderr, flush=True)

try:
    import twisted.internet.tcp
    def patched_logPrefix(self):
        try:
            peer = self.getPeer()
            if hasattr(self, 'protocol') and hasattr(self.protocol, 'getPeer'):
                try:
                    peer = self.protocol.getPeer()
                except Exception:
                    pass
            protocol_name = '-'
            if hasattr(self, 'protocol') and self.protocol:
                protocol_name = self.protocol.__class__.__name__
            session_no = getattr(self, 'sessionno', '-')
            return f"{protocol_name},{session_no},{peer.host}"
        except Exception:
            return getattr(self, 'logstr', '-')

    twisted.internet.tcp.Server.logPrefix = patched_logPrefix
    print("[PATCH] Twisted Server logPrefix patch applied successfully.", file=sys.stderr, flush=True)
except Exception as e:
    print(f"[PATCH-ERROR] Failed to patch logPrefix: {e}", file=sys.stderr, flush=True)

try:
    import twisted.internet.tcp
    import socket
    from twisted.internet.address import IPv4Address, IPv6Address

    original_getPeer = twisted.internet.tcp.Server.getPeer
    original_getHost = twisted.internet.tcp.Server.getHost

    def patched_getPeer(self):
        cached = getattr(self, '_cached_real_peer', None)
        if cached is not None:
            return cached
        try:
            if hasattr(self, 'socket') and self.socket:
                data = self.socket.recv(128, socket.MSG_PEEK)
                if data.startswith(b"PROXY "):
                    line_end = data.find(b"\r\n")
                    if line_end != -1:
                        line = data[:line_end].decode('utf-8', errors='ignore')
                        parts = line.split()
                        if len(parts) >= 6:
                            real_ip = parts[2]
                            real_port = int(parts[4])
                            addr = IPv6Address('TCP', real_ip, real_port) if ":" in real_ip else IPv4Address('TCP', real_ip, real_port)
                            self._cached_real_peer = addr
                            return addr
        except Exception:
            pass
        if hasattr(self, 'socket') and self.socket:
            try:
                peer = original_getPeer(self)
                self._cached_fallback_peer = peer
                return peer
            except Exception:
                pass
        fallback = getattr(self, '_cached_fallback_peer', None)
        if fallback is not None:
            return fallback
        return IPv4Address('TCP', '0.0.0.0', 0)

    def patched_getHost(self):
        if hasattr(self, 'socket') and self.socket:
            try:
                host = original_getHost(self)
                self._cached_host_addr = host
                return host
            except Exception:
                pass
        cached = getattr(self, '_cached_host_addr', None)
        if cached is not None:
            return cached
        return IPv4Address('TCP', '0.0.0.0', 0)

    twisted.internet.tcp.Server.getPeer = patched_getPeer
    twisted.internet.tcp.Server.getHost = patched_getHost
    print("[PATCH] Master-Class Socket MSG_PEEK proxy & safe getHost patch applied successfully.", file=sys.stderr, flush=True)
except Exception as e:
    print(f"[PATCH-ERROR] Failed to patch MSG_PEEK getPeer/getHost: {e}", file=sys.stderr, flush=True)

try:
    import twisted.internet.tcp
    from twisted.internet import reactor
    import weakref
    import threading
    import os
    import time
    import fcntl

    active_connections = weakref.WeakSet()

    original_init = twisted.internet.tcp.Server.__init__
    def patched_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        try:
            active_connections.add(self)
        except Exception:
            pass
        try:
            if hasattr(self, 'socket') and self.socket:
                self._cached_host_addr = original_getHost(self)
                self._cached_fallback_peer = original_getPeer(self)
        except Exception:
            pass

    twisted.internet.tcp.Server.__init__ = patched_init

    def get_real_peer_host(conn):
        cached = getattr(conn, '_cached_real_peer', None)
        if cached and getattr(cached, 'host', None):
            return cached.host
        if hasattr(conn, 'protocol') and hasattr(conn.protocol, 'getPeer'):
            try:
                p = conn.protocol.getPeer()
                if p and getattr(p, 'host', None):
                    return p.host
            except Exception:
                pass
        try:
            p = conn.getPeer()
            if p and getattr(p, 'host', None):
                return p.host
        except Exception:
            pass
        return None

    def abort_conn_on_reactor(conn):
        try:
            if hasattr(conn, 'abortConnection'):
                conn.abortConnection()
            else:
                conn.loseConnection()
        except Exception:
            pass

    def kill_signal_watcher():
        kill_file = "/cowrie/cowrie-git/var/kill_ips.txt"
        while True:
            try:
                time.sleep(0.25)
                if os.path.exists(kill_file) and os.path.getsize(kill_file) > 0:
                    ips_to_kill = []
                    with open(kill_file, "r+") as f:
                        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                        try:
                            ips_to_kill = [line.strip() for line in f if line.strip()]
                            f.seek(0)
                            f.truncate(0)
                        finally:
                            fcntl.flock(f.fileno(), fcntl.LOCK_UN)

                    if ips_to_kill:
                        target_set = set(ips_to_kill)
                        for conn in list(active_connections):
                            try:
                                real_host = get_real_peer_host(conn)
                                if real_host and real_host in target_set:
                                    print(f"[KILL-SIGNAL] 🔒 強制切斷 IP {real_host} 的 TCP 通道...", file=sys.stderr, flush=True)
                                    reactor.callFromThread(abort_conn_on_reactor, conn)
                            except Exception:
                                pass
            except Exception as e:
                print(f"[KILL-SIGNAL-ERROR] Watcher loop exception: {e}", file=sys.stderr, flush=True)

    watcher_thread = threading.Thread(target=kill_signal_watcher, daemon=True)
    watcher_thread.start()
except Exception as e:
    print(f"[PATCH-ERROR] Failed to initialize instant-disconnect patch: {e}", file=sys.stderr, flush=True)
