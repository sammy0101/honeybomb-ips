import json, time, os, re, threading, gc, gzip, io, asyncio, ipaddress, urllib.request, urllib.parse, fcntl

api_key = os.getenv('ABUSEIPDB_API_KEY', '').strip()
whitelist_env = os.getenv('WHITELIST_IPS', '')
log_file = '/cowrie-var/log/cowrie/cowrie.json'
nginx_access_log = '/nginx-deny/access.log'
nginx_stream_log = '/nginx-deny/stream_access.log'
block_file = '/nginx-deny/blockips.conf'
whitelist_file = '/nginx-deny/whitelist.conf'
kill_signal_file = '/cowrie-var/kill_ips.txt'

failed_logins = {}
successful_logins = {}
command_triggers = {}
web_triggers = {}
stream_triggers = {}
last_tarpit_log_time = {}
last_kill_sent = {}
reported_proxy_ips = {}
pending_proxy_fp = {}
blocked_ips = set()

write_lock = threading.Lock()
state_lock = threading.Lock()
whitelist_lock = threading.Lock()

MAX_TARPIT_CONNECTIONS = 2000
active_tarpit_connections = 0

custom_whitelist_nets = []
for entry in whitelist_env.split(','):
    entry = entry.strip()
    if not entry:
        continue
    try:
        custom_whitelist_nets.append(ipaddress.ip_network(entry, strict=False))
    except Exception as e:
        print(f"[白名單警告] 無效的 WHITELIST_IPS 項目 '{entry}': {e}", flush=True)

self_public_ip = None

def write_nginx_whitelist():
    with whitelist_lock:
        lines = []
        if self_public_ip:
            lines.append(f"{self_public_ip} 1; # self_public_ip\n")
        for net in custom_whitelist_nets:
            lines.append(f"{net} 1; # env_whitelist\n")
        tmp_path = whitelist_file + '.tmp'
        try:
            with open(tmp_path, 'w') as f:
                f.writelines(lines)
            os.chmod(tmp_path, 0o664)
            os.chown(tmp_path, 101, 101)
            os.replace(tmp_path, whitelist_file)
        except Exception as e:
            print(f"[白名單警告] 無法寫入 {whitelist_file}: {e}", flush=True)

def refresh_self_public_ip_worker():
    global self_public_ip
    while True:
        try:
            detected = urllib.request.urlopen("https://api.ipify.org", timeout=5).read().decode("utf-8").strip()
            ip_obj = ipaddress.ip_address(detected)
            normalized = str(ip_obj)
            if normalized != self_public_ip:
                self_public_ip = normalized
                print(f"[白名單更新] 🛡️ 已將本機公網 IP ({self_public_ip}) 加入 0 誤炸白名單。", flush=True)
                write_nginx_whitelist()
        except Exception:
            if self_public_ip is None:
                write_nginx_whitelist()
        time.sleep(900)

def normalize_ip(ip_str):
    try:
        ip_obj = ipaddress.ip_address(ip_str.strip())
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
            ip_obj = ip_obj.ipv4_mapped
        return ip_obj
    except Exception:
        return None

def is_whitelisted(ip_str):
    ip = normalize_ip(ip_str)
    if ip is None:
        return True
    if ip.is_private or ip.is_loopback or ip.is_multicast or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
        return True
    if self_public_ip and str(ip) == self_public_ip:
        return True
    for net in custom_whitelist_nets:
        if ip in net:
            return True
    return False

def format_seconds(sec_str):
    try:
        return str(round(float(sec_str)))
    except Exception:
        return str(sec_str)

def format_time_str(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    rem_m = minutes % 60
    return f"{hours}h {rem_m}m" if rem_m > 0 else f"{hours}h"

def permission_health_guard():
    while True:
        try:
            time.sleep(30)
            for fpath in [log_file, kill_signal_file]:
                if os.path.exists(fpath):
                    try:
                        os.chmod(fpath, 0o666)
                    except Exception:
                        pass
            dl_dir = '/cowrie-var/lib/cowrie/downloads'
            if os.path.exists(dl_dir):
                try:
                    os.chmod(dl_dir, 0o777)
                except Exception:
                    pass
        except Exception:
            pass

gzip_bomb_member = b''
bomb_path = '/cowrie-var/bomb.gzip'
try:
    if os.path.exists(bomb_path):
        print("[地雷加載] 🕵️ 偵測到實體磁碟快取，正在秒加載 5GB Gzip 地雷...", flush=True)
        with open(bomb_path, 'rb') as f:
            gzip_bomb_member = f.read()
        print(f"[地雷加載] ✅ 加載成功！記憶體佔用: {len(gzip_bomb_member)} 位元組。", flush=True)
    else:
        print("[地雷裝填] 💥 製備單一 5GB Gzip 多重成員地雷包...", flush=True)
        mem_buffer = io.BytesIO()
        with gzip.GzipFile(fileobj=mem_buffer, mode='wb', compresslevel=9) as f:
            zeros_cache = b'\x00' * (16 * 1024 * 1024)
            for _ in range(320):
                f.write(zeros_cache)
            del zeros_cache

        gzip_bomb_member = mem_buffer.getvalue()
        mem_buffer.close()

        with open(bomb_path, 'wb') as f:
            f.write(gzip_bomb_member)
        gc.collect()
        print("[地雷裝填] ✅ 5GB 網頁地雷壓縮成功並寫入磁碟保存！", flush=True)
except Exception as e:
    print(f"[地雷裝填-錯誤] 地雷包製備失敗: {e}", flush=True)

bomb_view = memoryview(gzip_bomb_member)

async def handle_tarpit_http(reader, writer):
    global active_tarpit_connections
    if active_tarpit_connections >= MAX_TARPIT_CONNECTIONS:
        try:
            writer.write(b"HTTP/1.0 503 Service Unavailable\r\nConnection: close\r\n\r\n")
            await asyncio.wait_for(writer.drain(), timeout=5.0)
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except Exception:
                pass
        return

    active_tarpit_connections += 1
    try:
        raw = bytearray()
        while len(raw) < 16384:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=10.0)
            if not chunk:
                break
            raw.extend(chunk)
            if b'\r\n\r\n' in raw or b'\n\n' in raw:
                break

        if not raw:
            return

        first_line = bytes(raw).splitlines()[0].decode('latin-1', errors='ignore')
        parts = first_line.split()
        method = parts[0].upper() if parts else "GET"

        headers = (
            b"HTTP/1.0 200 OK\r\n"
            b"Content-Type: text/html\r\n"
            b"Content-Encoding: gzip\r\n"
            b"X-Tarpit: HoneyBomb-Concatenated-5GB\r\n"
            b"Connection: close\r\n\r\n"
        )
        writer.write(headers)
        await asyncio.wait_for(writer.drain(), timeout=10.0)

        if method == "HEAD":
            return

        member_len = len(bomb_view)
        if member_len == 0:
            return

        chunk_size = 262144
        while True:
            for offset in range(0, member_len, chunk_size):
                writer.write(bomb_view[offset:offset + chunk_size])
                await asyncio.wait_for(writer.drain(), timeout=30.0)
    except (ConnectionResetError, BrokenPipeError, TimeoutError, asyncio.TimeoutError, OSError):
        pass
    except Exception:
        pass
    finally:
        active_tarpit_connections -= 1
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
        except Exception:
            pass

async def serve_endless_http():
    server = await asyncio.start_server(
        handle_tarpit_http, host='0.0.0.0', port=9999,
        backlog=8192, reuse_address=True
    )
    print("[地雷監聽] 網頁 Gzip 串流地雷服務 (Asyncio 零複製 2000 併發版) 已於 Port 9999 啟動...", flush=True)
    async with server:
        await server.serve_forever()

def start_endless_server():
    asyncio.run(serve_endless_http())

def send_kill_signal(ip, force=False):
    now = time.time()
    with state_lock:
        if not force and (now - last_kill_sent.get(ip, 0) < 2.0):
            return
        last_kill_sent[ip] = now
    try:
        with open(kill_signal_file, "a") as kf:
            fcntl.flock(kf.fileno(), fcntl.LOCK_EX)
            try:
                kf.write(f"{ip}\n")
                kf.flush()
            finally:
                fcntl.flock(kf.fileno(), fcntl.LOCK_UN)
        os.chmod(kill_signal_file, 0o666)
    except Exception as ke:
        print(f"Failed to write kill signal for {ip}: {ke}", flush=True)

def block_ip_locally(ip, reason, send_kill=True):
    ip_obj = normalize_ip(ip)
    if ip_obj is None or is_whitelisted(str(ip_obj)):
        return False
    ip = str(ip_obj)
    with write_lock:
        if ip in blocked_ips:
            return False
        try:
            current_timestamp = int(time.time())
            with open(block_file, 'a') as f:
                f.write(f"{ip} 1; # {current_timestamp}\n")
            blocked_ips.add(ip)
            print(f"[本機阻斷] ❌ IP {ip} 已被隔離！原因: {reason}", flush=True)
            if send_kill:
                send_kill_signal(ip, force=True)
            return True
        except Exception as e:
            print(f"Failed to block {ip}: {e}", flush=True)
            return False

def report_ip(ip, comment, categories):
    if is_whitelisted(ip) or not api_key or "YOUR" in api_key or "金鑰" in api_key or "<REDACTED" in api_key:
        return
    url = 'https://api.abuseipdb.com/api/v2/report'
    headers = {
        'Accept': 'application/json',
        'Key': api_key,
        'User-Agent': 'HoneyBomb-IPS/1.0'
    }
    data = urllib.parse.urlencode({
        'ip': ip,
        'categories': categories,
        'comment': comment
    }).encode('utf-8')

    req = urllib.request.Request(url, data=data, headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            status_code = response.getcode()
            print(f"[威脅情報] 📡 IP {ip} 已成功遞交至 AbuseIPDB。狀態碼: {status_code}", flush=True)
    except Exception as e:
        print(f"Failed to report {ip} to AbuseIPDB: {e}", flush=True)

def report_ip_async(ip, comment, categories):
    threading.Thread(target=report_ip, args=(ip, comment, categories), daemon=True).start()

def tail_file(filepath):
    while True:
        try:
            if not os.path.exists(filepath):
                time.sleep(1)
                continue
            with open(filepath, 'r', errors='replace') as f:
                f.seek(0, 2)
                inode = os.fstat(f.fileno()).st_ino
                while True:
                    current_pos = f.tell()
                    line = f.readline()
                    if not line:
                        if not os.path.exists(filepath):
                            break
                        stat = os.stat(filepath)
                        if stat.st_ino != inode or stat.st_size < current_pos:
                            break
                        f.seek(current_pos)
                        time.sleep(0.2)
                        continue
                    if not line.endswith('\n'):
                        f.seek(current_pos)
                        time.sleep(0.1)
                        continue
                    yield line
        except Exception as e:
            print(f"Error reading log file ({filepath}): {e}", flush=True)
            time.sleep(2)

def parse_nginx_line(line):
    match = re.search(
        r'^(?P<ip>\S+).*?"(?P<req>.*?)"\s+(?P<status>\d+)\s+(?P<bytes>\d+)(?:\s+"[^"]*"\s+"(?P<ua>[^"]*)")?',
        line
    )
    if not match:
        return None
    ip_raw = match.group('ip')
    ip_obj = normalize_ip(ip_raw)
    if ip_obj is None:
        return None
    ip = str(ip_obj)
    req = match.group('req').strip()
    status = int(match.group('status'))
    bytes_sent = int(match.group('bytes'))
    ua = (match.group('ua') or '').strip()
    if not req:
        return ip, "", "", status, bytes_sent, "", ua
    parts = req.split()
    method = parts[0] if len(parts) >= 1 else ""
    url = parts[1] if len(parts) >= 2 else ""
    return ip, method, url, status, bytes_sent, req, ua

def monitor_cowrie():
    print("SSH/Telnet 蜜罐監管執行緒已啟動...", flush=True)
    for line in tail_file(log_file):
        try:
            event = json.loads(line)
            eventid = event.get('eventid')
            ip_raw = event.get('src_ip')
            if not ip_raw:
                continue
            ip_obj = normalize_ip(ip_raw)
            if ip_obj is None:
                continue
            ip = str(ip_obj)
            if is_whitelisted(ip):
                continue

            is_fp_event = (
                eventid in ('cowrie.direct-tcpip.ja4', 'cowrie.direct-tcpip.ja4h')
                or 'ja4' in event
                or 'ja4h' in event
            )
            is_proxy_event = (
                eventid in ('cowrie.direct-tcpip.request', 'cowrie.direct-tcpip.data')
                or is_fp_event
            )

            if ip in blocked_ips:
                allow_for_fp = False
                if is_proxy_event:
                    with state_lock:
                        pending = pending_proxy_fp.get(ip)
                        if pending and time.time() <= pending[1]:
                            allow_for_fp = True
                if not allow_for_fp:
                    if eventid != 'cowrie.session.closed':
                        send_kill_signal(ip)
                    continue

            system_info = event.get('system', '')
            is_telnet = "telnet" in system_info.lower()
            proto_label = "Telnet" if is_telnet else "SSH"

            if eventid == 'cowrie.login.failed':
                username = event.get('username', 'unknown')
                password = event.get('password', 'unknown')
                print(f"[入侵刺探] IP {ip} 企圖以 '{username}':'{password}' 進行 {proto_label} 暴力破解", flush=True)

                current_time = time.time()
                with state_lock:
                    lst = [t for t in failed_logins.get(ip, []) if current_time - t <= 86400]
                    lst.append(current_time)
                    failed_logins[ip] = lst
                    attempts = len(lst)
                    oldest_time = lst[0]

                if attempts >= 10:
                    elapsed = max(1, int(current_time - oldest_time))
                    time_str = format_time_str(elapsed)
                    reason = f"{proto_label} Brute-force ({attempts} failed logins in {time_str})"
                    if block_ip_locally(ip, reason):
                        description = f"Brute-force scan on {proto_label}: {attempts} failed logins in {time_str} (Last try: '{username}')."
                        report_categories = "18,23" if is_telnet else "18,22"
                        report_ip_async(ip, description, report_categories)

            elif eventid == 'cowrie.login.success':
                username = event.get('username', 'unknown')
                password = event.get('password', 'unknown')
                print(f"[嚴重警告] 🚨 IP {ip} 透過 {proto_label} 登入！憑證: '{username}':'{password}'", flush=True)

                current_time = time.time()
                with state_lock:
                    lst = [t for t in successful_logins.get(ip, []) if current_time - t <= 86400]
                    lst.append(current_time)
                    successful_logins[ip] = lst
                    attempts = len(lst)
                    oldest_time = lst[0]

                if attempts >= 10:
                    elapsed = max(1, int(current_time - oldest_time))
                    time_str = format_time_str(elapsed)
                    reason = f"{proto_label} Multiple Login Attempts ({attempts} logins in {time_str})"
                    if block_ip_locally(ip, reason):
                        description = f"Repeated unauthorized {proto_label} login attempts: {attempts} sessions in {time_str} (Last try user: '{username}')."
                        report_categories = "15,18,23" if is_telnet else "15,18,22"
                        report_ip_async(ip, description, report_categories)

            elif is_proxy_event:
                dst_ip = event.get('dst_ip', 'unknown')
                dst_port = event.get('dst_port', '80')
                dst_port_str = str(dst_port)

                fp_val = event.get('ja4') or event.get('ja4h') or ''
                fp_type = "JA4" if event.get('ja4') else "JA4H" if event.get('ja4h') else ""
                has_fp = bool(fp_val and len(fp_val) > 10)

                newly_blocked = block_ip_locally(ip, f"SSH Proxy Tunnel to {dst_ip}:{dst_port_str}", send_kill=False)

                if newly_blocked:
                    print(f"[跳板攔截] 🚨 IP {ip} 企圖利用 SSH 建立代理隧道至 {dst_ip}:{dst_port_str} (已封鎖，等待擷取 JA4/JA4H...)", flush=True)

                if has_fp:
                    print(f"[跳板指紋] 🧬 IP {ip} 擷取到 {fp_type}: {fp_val}", flush=True)

                proxy_cats = "9,11,15,20,22" if dst_port_str in ['25', '465', '587'] else "9,15,20,22"

                def delayed_proxy_report(target_ip, target_dst, target_port, wait_ev, cats):
                    wait_ev.wait(timeout=1.5)
                    with state_lock:
                        cached = reported_proxy_ips.get(target_ip)
                        pending_proxy_fp.pop(target_ip, None)
                    final_type, final_fp = ("", "")
                    if cached and cached[0] is not None:
                        final_type, final_fp = cached[0]
                    final_fp_str = f", {final_type}: {final_fp}" if (final_fp and len(final_fp) > 10) else ""
                    desc = f"Unauthorized SSH proxy tunneling attempt to {target_dst}:{target_port}{final_fp_str}."
                    send_kill_signal(target_ip, force=True)
                    report_ip(target_ip, desc, cats)

                should_spawn = False
                wait_ev = None
                now = time.time()
                with state_lock:
                    if has_fp:
                        reported_proxy_ips[ip] = ((fp_type, fp_val), now)
                        pending = pending_proxy_fp.get(ip)
                        if pending:
                            pending[0].set()
                    if ip not in reported_proxy_ips or (now - reported_proxy_ips[ip][1] > 86400):
                        reported_proxy_ips[ip] = ((fp_type, fp_val) if has_fp else None, now)
                        wait_ev = threading.Event()
                        if has_fp:
                            wait_ev.set()
                        pending_proxy_fp[ip] = (wait_ev, now + 2.0)
                        should_spawn = True

                if should_spawn and wait_ev is not None:
                    threading.Thread(
                        target=delayed_proxy_report,
                        args=(ip, dst_ip, dst_port_str, wait_ev, proxy_cats),
                        daemon=True
                    ).start()

            elif eventid == 'cowrie.command.input':
                input_cmd = event.get('input', 'unknown_command')
                print(f"[指令審計] IP {ip} 企圖執行指令: '{input_cmd}'", flush=True)

                current_time = time.time()
                with state_lock:
                    lst = [t for t in command_triggers.get(ip, []) if current_time - t <= 86400]
                    lst.append(current_time)
                    command_triggers[ip] = lst
                    attempts = len(lst)
                    oldest_time = lst[0]

                if attempts >= 10:
                    elapsed = max(1, int(current_time - oldest_time))
                    time_str = format_time_str(elapsed)
                    reason = f"{proto_label} Command Flood ({attempts} commands in {time_str})"
                    if block_ip_locally(ip, reason):
                        cmd_preview = input_cmd[:60].replace('\n', ' ')
                        description = f"Automated {proto_label} botnet command probing: {attempts} commands in {time_str} (Last cmd: '{cmd_preview}')."
                        is_iot_cmd = is_telnet or ("busybox" in input_cmd.lower())
                        report_categories = "15,20,23" if is_iot_cmd else "15,20,22"
                        report_ip_async(ip, description, report_categories)

            elif eventid in ['cowrie.session.file_upload', 'cowrie.session.file_download', 'cowrie.sftp.file.write']:
                raw_name = (
                    event.get('filename') or
                    event.get('dst_file') or
                    event.get('destfile') or
                    event.get('target') or
                    ''
                )
                if not raw_name and event.get('url'):
                    raw_name = event.get('url').split('?')[0].split('/')[-1]

                if not raw_name or raw_name.startswith('redir_'):
                    if 'authorized_keys' in str(event.get('message', '')) or 'authorized_keys' in str(raw_name):
                        filename = 'authorized_keys (SSH-Backdoor-Key)'
                    elif raw_name:
                        filename = f"Redirect-Stream ({raw_name})"
                    else:
                        filename = 'Injected-Payload'
                else:
                    filename = raw_name.split('/')[-1]

                shasum = event.get('shasum', 'N/A')
                file_size = 0
                if shasum and shasum != 'N/A':
                    for path in [f"/cowrie-var/lib/cowrie/downloads/{shasum}", f"/cowrie-var/downloads/{shasum}"]:
                        if os.path.exists(path):
                            try:
                                file_size = os.path.getsize(path)
                                break
                            except Exception:
                                pass

                size_str = f"{file_size} Bytes" if file_size < 1024 else f"{round(file_size / 1024)} KB" if file_size > 0 else "unknown size"

                if block_ip_locally(ip, f"Uploaded file '{filename}' via {proto_label}"):
                    print(f"[惡意寫入] 🚨 IP {ip} uploaded/downloaded file '{filename}' via {proto_label}!", flush=True)
                    description = f"Malware payload written over {proto_label}: '{filename}' ({size_str}), SHA256: {shasum}."
                    report_categories = "15,20,23" if is_telnet else "15,20,22"
                    report_ip_async(ip, description, report_categories)
                else:
                    print(f"[惡意寫入-已受控阻斷] 🔒 IP {ip} 企圖連續寫入 '{filename}'", flush=True)

        except json.JSONDecodeError:
            pass
        except Exception as e:
            print(f"[COWRIE-MONITOR-ERROR] {e}", flush=True)

def monitor_nginx():
    print("Nginx 網頁地雷監控執行緒已啟動...", flush=True)
    while not os.path.exists(nginx_access_log):
        time.sleep(1)

    benign_exact = {
        '/', '/index.html', '/robots.txt', '/favicon.ico', '/sitemap.xml',
        '/llms.txt', '/bomb.gzip', '/apple-touch-icon.png', '/manifest.json',
        '/site.webmanifest', '/browserconfig.xml', '/opensearch.xml',
        '/ads.txt', '/security.txt', '/humans.txt'
    }
    benign_regex = re.compile(
        r'^/(?:favicon(?:-[0-9x]+)?\.(?:ico|png)|apple-touch-icon(?:-[0-9x]+)?(?:-precomposed)?\.png|\.well-known/(?:security\.txt|apple-app-site-association|assetlinks\.json|traffic-advice|acme-challenge/.*))$'
    )
    honeytokens = {
        '/qnap_database_backup.sql',
        '/config_backup.zip',
        '/secret_backup_database.sql',
        '/synology_dsm_backup.dss',
        '/grafana_tokens.json',
        '/docker-compose-secrets.yml',
        '/confluence_credentials.xml'
    }
    high_risk_paths = (
        '/.env', '/.git', '/wp-login', '/wp-admin', '/phpmyadmin',
        '/webapi/', '/v3_menu/', '/cgi-bin/', '/boaform/', '/hnap1',
        '/actuator', '/solr/', '/mifs/'
    )
    high_risk_regex = re.compile(
        r'^/(?:\.git|\.env|\.claude|\.cursor|\.vscode|mcp(?:$|/|-|_)|sse(?:$|/|-|_)|v1/(?:models|chat|completions|embeddings|messages)|wp-admin|wp-login|wp-content|wp-includes|webapi|v3_menu|cgi-bin|actuator|phpmyadmin|pma|myadmin|mifs|solr|autodiscover|vendor|jenkins|hudson|boaform|HNAP1|owa|ecp)',
        re.IGNORECASE
    )
    dangerous_ext_regex = re.compile(
        r'\.(?:php|cgi|asp|aspx|jsp|sh|py|pl|env|git|htaccess|htpasswd|sql|bak|old|orig|swp|rar|7z|dss)$',
        re.IGNORECASE
    )
    bad_bot_regex = re.compile(
        r'(?:SynologyAuth|sqlmap|nikto|nmap|nuclei|zgrab|zmap|masscan|gobuster|dirbuster|feroxbuster|wfuzz|ffuf|hydra|medusa|Acunetix|Netsparker|Havij|ZmEu|Morfeus)',
        re.IGNORECASE
    )
    socks_regex = re.compile(r'^(?:\\x04\\x0[12]|\\x05\\x0[1-9])')

    for line in tail_file(nginx_access_log):
        try:
            result = parse_nginx_line(line)
            if not result:
                continue
            ip, method, url, status, bytes_sent, raw_req, ua = result
            if is_whitelisted(ip) or ip in blocked_ips:
                continue

            if status == 408 or not raw_req:
                continue

            if socks_regex.match(raw_req):
                proto_ver = "SOCKS4" if raw_req.startswith(r'\x04') else "SOCKS5"
                if block_ip_locally(ip, f"{proto_ver} Open Proxy Probe"):
                    description = f"{proto_ver} open proxy probe targeting HTTP port."
                    report_ip_async(ip, description, "9,15,21")
                continue

            if ua and ua != '-' and bad_bot_regex.search(ua):
                ua_preview = ua[:80]
                if block_ip_locally(ip, f"Malicious Scanner User-Agent ({ua_preview})"):
                    description = f"Automated vulnerability scanner detected (User-Agent: '{ua_preview}', Path: '{url or raw_req[:60]}')."
                    report_ip_async(ip, description, "15,19,21")
                continue

            if not url:
                continue

            clean_url = url.split('?')[0]
            clean_lower = clean_url.lower()

            if clean_lower in honeytokens:
                print(f"[金絲雀引爆] 🚨 偵測到反制！IP {ip} 觸發金絲雀: '{clean_url}'", flush=True)
                if block_ip_locally(ip, f"Honeytoken triggered: {clean_url}"):
                    description = f"Reconnaissance scan targeting sensitive backup path: '{clean_url}'."
                    report_ip_async(ip, description, "15,19,21")
                continue

            is_open_proxy = clean_lower.startswith(('http://', 'https://'))
            is_ai_probe = bool(re.search(
                r'^/(?:mcp|sse)(?:$|/|-|_)|^/(?:v1/chat/completions|v1/models|v1/completions|v1/embeddings|v1/messages|api/tags|api/generate|api/pull|api/v1/validate/code|\.claude|\.cursor|\.vscode/mcp\.json|\.credentials\.json|\.well-known/agent\.json)',
                clean_lower
            ))
            is_high_risk_path = bool(high_risk_regex.match(clean_url)) or any(p in clean_lower for p in high_risk_paths)

            if method == 'CONNECT' or is_open_proxy or is_ai_probe or is_high_risk_path:
                if method == 'CONNECT' or is_open_proxy:
                    reason = f"HTTP Open Proxy Probe ({method} {url})"
                    desc = f"HTTP open proxy probe targeting '{url}'."
                    cats = "9,15,21"
                elif is_ai_probe:
                    reason = f"AI/MCP/LLM Exploit Probe ({clean_url})"
                    desc = f"Automated AI/MCP/LLMjacking reconnaissance probe targeting '{url}'."
                    cats = "15,19,21"
                else:
                    reason = f"High-Risk Web Exploit Probe ({clean_url})"
                    desc = f"Automated vulnerability/exploit scan targeting '{url}'."
                    cats = "15,18,19,21" if ("login" in clean_lower or "auth" in clean_lower or "passwd" in clean_lower) else "15,19,21"

                if block_ip_locally(ip, reason):
                    report_ip_async(ip, desc, cats)
                continue

            if clean_lower in benign_exact or benign_regex.match(clean_lower):
                continue

            if dangerous_ext_regex.search(clean_lower):
                reason = f"High-Risk Web Extension Probe ({clean_url})"
                desc = f"Automated exploit/script path probing targeting '{url}'."
                cats = "15,18,19,21" if ("login" in clean_lower or "auth" in clean_lower) else "15,19,21"
                if block_ip_locally(ip, reason):
                    report_ip_async(ip, desc, cats)
                continue

            current_time = time.time()
            with state_lock:
                lst = [t for t in web_triggers.get(ip, []) if current_time - t <= 86400]
                lst.append(current_time)
                web_triggers[ip] = lst
                attempts_count = len(lst)
                oldest_time = lst[0]

            if attempts_count >= 10:
                elapsed = max(1, int(current_time - oldest_time))
                time_str = format_time_str(elapsed)
                if block_ip_locally(ip, f"Web Tarpit ({attempts_count} triggers in {time_str})"):
                    description = f"Web directory scan: {attempts_count} requests in {time_str} (Last path: '{url}')."
                    web_cats = "15,18,19,21" if ("login" in clean_lower or "auth" in clean_lower) else "15,19,21"
                    report_ip_async(ip, description, web_cats)
        except Exception as e:
            print(f"[NGINX-MONITOR-ERROR] {e}", flush=True)

def monitor_nginx_stream():
    print("Nginx TCP 聯防與泥坑監控執行緒已啟動...", flush=True)
    while not os.path.exists(nginx_stream_log):
        time.sleep(1)
    for line in tail_file(nginx_stream_log):
        try:
            parts = line.split()
            if len(parts) < 10:
                continue
            ip_obj = normalize_ip(parts[0])
            if ip_obj is None:
                continue
            ip = str(ip_obj)
            port = parts[4]
            session_time = parts[8]
            upstream = " ".join(parts[9:])

            is_tarpit = "9998" in upstream
            dest_label = "Tarpit (泥坑)" if is_tarpit else "Honeypot (蜜罐)"
            proto_name = "SSH" if port == "22" else "Telnet" if port == "23" else f"Port {port}"
            session_seconds = format_seconds(session_time)

            if is_tarpit:
                current_time = time.time()
                with state_lock:
                    last_printed = last_tarpit_log_time.get(ip, 0)
                    should_print = (current_time - last_printed >= 120)
                    if should_print:
                        last_tarpit_log_time[ip] = current_time
                if should_print:
                    print(f"[{dest_label}] 訪客 IP {ip} 連線 {proto_name}，鎖死黏著共 {session_seconds} 秒。", flush=True)
            else:
                print(f"[{dest_label}] 訪客 IP {ip} 連線 {proto_name}，停留共 {session_seconds} 秒。", flush=True)

                if not is_whitelisted(ip):
                    current_time = time.time()
                    with state_lock:
                        lst = [t for t in stream_triggers.get(ip, []) if current_time - t[0] <= 300]
                        lst.append((current_time, port))
                        stream_triggers[ip] = lst
                        attempts_count = len(lst)
                        oldest_time = lst[0][0]

                    if attempts_count >= 10:
                        print(f"🔍 偵測到連線 Flood 威脅，即將對 {ip} 執行聯防隔離...", flush=True)
                        elapsed = max(1, int(current_time - oldest_time))
                        time_str = format_time_str(elapsed)
                        report_categories = "14,23" if port == "23" else "14,22"
                        reason = f"TCP Connection Flood ({attempts_count} connections in {time_str} on Port {port})"
                        if block_ip_locally(ip, reason):
                            description = f"Rapid {proto_name} port probing: {attempts_count} connections in {time_str}."
                            report_ip_async(ip, description, report_categories)
        except Exception as e:
            print(f"[STREAM-MONITOR-ERROR] {e}", flush=True)

def auto_unban_worker():
    print("24 小時動態租約自動解封與記憶體回收背景掃描已啟動...", flush=True)
    while True:
        try:
            time.sleep(300)
            current_time = int(time.time())
            now_f = float(current_time)

            with state_lock:
                for d, ttl in (
                    (failed_logins, 86400),
                    (successful_logins, 86400),
                    (command_triggers, 86400),
                    (web_triggers, 86400),
                    (last_tarpit_log_time, 600),
                    (last_kill_sent, 60),
                ):
                    stale_keys = []
                    for k, v in d.items():
                        if isinstance(v, list):
                            kept = [t for t in v if now_f - t <= ttl]
                            if kept:
                                d[k] = kept
                            else:
                                stale_keys.append(k)
                        elif now_f - v > ttl:
                            stale_keys.append(k)
                    for k in stale_keys:
                        del d[k]

                stale_stream = []
                for k, v in stream_triggers.items():
                    kept = [t for t in v if now_f - t[0] <= 300]
                    if kept:
                        stream_triggers[k] = kept
                    else:
                        stale_stream.append(k)
                for k in stale_stream:
                    del stream_triggers[k]

                stale_proxy = [k for k, v in reported_proxy_ips.items() if now_f - v[1] > 86400]
                for k in stale_proxy:
                    del reported_proxy_ips[k]

                stale_pending = [k for k, v in pending_proxy_fp.items() if now_f > v[1] + 5.0]
                for k in stale_pending:
                    del pending_proxy_fp[k]

            unbanned_any = False
            unbanned_list = []
            remaining_lines = []
            with write_lock:
                if not os.path.exists(block_file):
                    continue
                with open(block_file, 'r') as f:
                    for line in f:
                        line_stripped = line.strip()
                        if not line_stripped:
                            continue
                        match = re.match(r'^(?P<ip>\S+)\s+1;\s*#\s*(?P<timestamp>\d+)$', line_stripped)
                        if match:
                            ip = match.group('ip')
                            banned_time = int(match.group('timestamp'))
                            if current_time - banned_time > 86400 or is_whitelisted(ip):
                                unbanned_list.append(ip)
                                unbanned_any = True
                            else:
                                remaining_lines.append(line_stripped)
                        else:
                            remaining_lines.append(line_stripped)
                if unbanned_any:
                    tmp_block = block_file + '.tmp'
                    with open(tmp_block, 'w') as f:
                        for r_line in remaining_lines:
                            f.write(r_line + '\n')
                    os.chmod(tmp_block, 0o664)
                    os.chown(tmp_block, 101, 101)
                    os.replace(tmp_block, block_file)
                    for ip in unbanned_list:
                        blocked_ips.discard(ip)
                        print(f"[自動解封] 🔓 IP {ip} 已移出封鎖名單。", flush=True)
        except Exception as e:
            print(f"[IPS-UNBAN-ERROR] Loop failed: {e}", flush=True)

if __name__ == '__main__':
    write_nginx_whitelist()

    if os.path.exists(block_file):
        try:
            updated_lines = []
            current_timestamp = int(time.time())
            with open(block_file, 'r') as f:
                for line in f:
                    line_stripped = line.strip()
                    if not line_stripped:
                        continue
                    match = re.match(r'^(?P<ip>\S+)\s+1;\s*#\s*(?P<timestamp>\d+)$', line_stripped)
                    if match:
                        ip = match.group('ip')
                        if normalize_ip(ip) is None or is_whitelisted(ip) or ip in blocked_ips:
                            continue
                        blocked_ips.add(ip)
                        updated_lines.append(line_stripped)
                    else:
                        parts = line_stripped.split()
                        if len(parts) >= 2 and parts[1] == "1;":
                            ip = parts[0]
                            if normalize_ip(ip) is None or is_whitelisted(ip) or ip in blocked_ips:
                                continue
                            blocked_ips.add(ip)
                            updated_lines.append(f"{ip} 1; # {current_timestamp}")
                        else:
                            updated_lines.append(line_stripped)
            tmp_block = block_file + '.tmp'
            with open(tmp_block, 'w') as f:
                for u_line in updated_lines:
                    f.write(u_line + '\n')
            os.chmod(tmp_block, 0o664)
            os.chown(tmp_block, 101, 101)
            os.replace(tmp_block, block_file)
            print(f"[系統初始化] 已成功加載並完成去重黑名單，共計: {len(blocked_ips)} 個 IP。", flush=True)
        except Exception as e:
            print(f"[INIT-ERROR] Migration failed: {e}", flush=True)

    t_ip = threading.Thread(target=refresh_self_public_ip_worker, daemon=True)
    t_guard = threading.Thread(target=permission_health_guard, daemon=True)
    t1 = threading.Thread(target=monitor_cowrie, daemon=True)
    t2 = threading.Thread(target=monitor_nginx, daemon=True)
    t3 = threading.Thread(target=monitor_nginx_stream, daemon=True)
    t4 = threading.Thread(target=start_endless_server, daemon=True)
    t6 = threading.Thread(target=auto_unban_worker, daemon=True)

    t_ip.start(); t_guard.start()
    t1.start(); t2.start(); t3.start(); t4.start(); t6.start()

    while True:
        time.sleep(1)
