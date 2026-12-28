import asyncio, socket, random, string, re, time

active_connections = {}
global_connection_count = 0
MAX_GLOBAL_CONNECTIONS = 2000
MAX_IP_CONNECTIONS = 100

logged_commands = {}
logged_blackholes = {}

def log_tarpit_command(real_ip, cmd_line):
    global logged_commands
    now = time.time()
    logged_commands = {k: v for k, v in logged_commands.items() if now - v < 300}

    cmd_clean = cmd_line.strip()
    if len(cmd_clean) > 0:
        cache_key = (real_ip, cmd_clean.lower())
        last_logged = logged_commands.get(cache_key, 0)
        if now - last_logged >= 300:
            logged_commands[cache_key] = now
            display_cmd = cmd_clean if len(cmd_clean) < 150 else cmd_clean[:147] + "..."
            print(f"[TARPIT-CMD] 🔒 訪客 IP {real_ip} 於泥坑執行指令: '{display_cmd}'", flush=True)

def log_tarpit_event(real_ip, tactic):
    global logged_blackholes
    now = time.time()
    logged_blackholes = {k: v for k, v in logged_blackholes.items() if now - v < 300}
    cache_key = (real_ip, tactic)
    last_logged = logged_blackholes.get(cache_key, 0)
    if now - last_logged >= 300:
        logged_blackholes[cache_key] = now
        print(f"[TARPIT-TACTIC] 🎣 狀態機欺騙: IP {real_ip} 進入 [{tactic}] 階段...", flush=True)

async def drain_reader_until_eof(reader):
    try:
        while True:
            data = await reader.read(4096)
            if not data:
                break
    except Exception:
        pass

async def run_ssh_tarpit(reader, writer):
    eof_task = asyncio.create_task(drain_reader_until_eof(reader))
    try:
        while not eof_task.done():
            char = random.choice(string.ascii_letters).encode('utf-8')
            writer.write(char)
            await writer.drain()
            done, _ = await asyncio.wait({eof_task}, timeout=10.0)
            if done:
                break
    except Exception:
        pass
    finally:
        if not eof_task.done():
            eof_task.cancel()
            try:
                await eof_task
            except (asyncio.CancelledError, Exception):
                pass

async def run_telnet_tarpit(reader, writer, real_ip):
    try:
        writer.write(b"\r\nDebian GNU/Linux 11\r\n\r\nlocalhost login: ")
        await writer.drain()

        try:
            await asyncio.wait_for(reader.readline(), timeout=15)
            await asyncio.sleep(random.uniform(9.8, 10.4))
            writer.write(b"Password: ")
            await writer.drain()

            await asyncio.wait_for(reader.readline(), timeout=15)
            await asyncio.sleep(random.uniform(9.8, 10.4))
        except Exception:
            pass

        prompt = "root@localhost:/# "
        writer.write(f"\r\nLast login: Mon Jul 20 14:58:10 UTC 2026 on pts/0\r\n{prompt}".encode('utf-8'))
        await writer.drain()

        log_tarpit_event(real_ip, "連線鎖定 - 啟動黃金比例 130s+ 延遲鎖死")

        while True:
            try:
                data = await asyncio.wait_for(reader.readline(), timeout=300)
                if not data:
                    break

                cmd_line = data.decode('utf-8', errors='ignore').strip()
                if not cmd_line:
                    writer.write(prompt.encode('utf-8'))
                    await writer.drain()
                    continue

                log_tarpit_command(real_ip, cmd_line)
                cmd_clean = cmd_line.lower()

                is_execute = bool(re.search(r'(?:^|[;&|\s])\./[a-zA-Z0-9_\.-]+', cmd_clean)) or (cmd_clean.startswith("sh ") and ".sh" in cmd_clean)
                is_download = "wget" in cmd_clean or "curl" in cmd_clean or "tftp" in cmd_clean
                is_elf = "dd bs=" in cmd_clean or "hexdump" in cmd_clean or "head -n" in cmd_clean or "more" in cmd_clean or "/bin/ls" in cmd_clean or "cat /bin" in cmd_clean
                is_echo = "echo" in cmd_clean and "\\x" in cmd_clean
                is_proc = "/proc/" in cmd_clean or "cmdline" in cmd_clean or "cpuinfo" in cmd_clean
                is_nav = cmd_clean in ["start", "enable", "config terminal", "conf t", "system", "linuxshell", "su", "operator", "admin", "shell", "sh"]

                if is_execute:
                    log_tarpit_event(real_ip, "惡意執行 - 啟動無盡黑洞鎖死")
                    writer.write(b"\r\n[+] Bootstrapping system architecture...\r\n")
                    await writer.drain()
                    eof_task = asyncio.create_task(drain_reader_until_eof(reader))
                    try:
                        while not eof_task.done():
                            done, _ = await asyncio.wait({eof_task}, timeout=10.5)
                            if done:
                                break
                            writer.write(b"\x00")
                            await writer.drain()
                    finally:
                        if not eof_task.done():
                            eof_task.cancel()
                            try:
                                await eof_task
                            except (asyncio.CancelledError, Exception):
                                pass
                    break

                elif is_proc:
                    log_tarpit_event(real_ip, "系統探測 - 延遲 10.9s 回覆 Proc 進程")
                    await asyncio.sleep(random.uniform(10.6, 11.2))
                    if "cmdline" in cmd_clean:
                        resp = f"/bin/busybox\x00\r\n{prompt}".encode('utf-8')
                    else:
                        resp = f"system type : MIPS 24KEc V5.0\r\nprocessor : 0\r\ncpu model : MIPS 24KEc V5.0\r\n{prompt}".encode('utf-8')
                    writer.write(resp)
                    await writer.drain()

                elif is_download:
                    log_tarpit_event(real_ip, "惡意下載 - 延遲 10.9s 偽造下載成功")
                    await asyncio.sleep(random.uniform(10.6, 11.2))

                    output = ""
                    hex_matches = re.findall(r'\\x([0-9a-fA-F]{2})', cmd_line)
                    if hex_matches:
                        try:
                            output = bytes.fromhex("".join(hex_matches)).decode('utf-8', errors='ignore')
                            words = [w for w in re.split(r'[^a-zA-Z]', output) if w]
                            if words:
                                output = words[-1]
                        except Exception:
                            pass

                    dl_header = "\r\n2026-07-20 12:00:00 (1.1 MB/s) - 'payload' saved [120136/120136]\r\n"
                    if output:
                        dl_header += f"{output}\r\n"
                    dl_header += prompt

                    writer.write(dl_header.encode('utf-8'))
                    await writer.drain()

                elif is_elf:
                    log_tarpit_event(real_ip, "架構探測 - 延遲 10.9s 偽造 ELF 標頭")
                    await asyncio.sleep(random.uniform(10.6, 11.2))

                    elf_header = b"\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x3e\x00\x01\x00\x00\x00\x78\x0a\x40\x00\x00\x00\x00\x00\x40\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
                    if "hexdump" in cmd_clean:
                        formatted = "".join(chr(b) if 32 <= b < 127 else "." for b in elf_header).encode('utf-8')
                        body = b"\r\n" + formatted + f"\r\n{prompt}".encode('utf-8')
                    else:
                        body = b"\r\n" + elf_header + f"\r\n{prompt}".encode('utf-8')

                    writer.write(body)
                    await writer.drain()

                elif is_echo:
                    log_tarpit_event(real_ip, "驗證探測 - 延遲 10.9s 回覆 Echo 碼")
                    await asyncio.sleep(random.uniform(10.6, 11.2))

                    output = ""
                    hex_matches = re.findall(r'\\x([0-9a-fA-F]{2})', cmd_line)
                    if hex_matches:
                        try:
                            output = bytes.fromhex("".join(hex_matches)).decode('utf-8', errors='ignore')
                            words = [w for w in re.split(r'[^a-zA-Z]', output) if w]
                            if words:
                                output = words[-1]
                        except Exception:
                            pass
                    if not output:
                        output = "PRVAEGOO"

                    body = f"\r\n{output}\r\n{prompt}".encode('utf-8')
                    writer.write(body)
                    await writer.drain()

                elif is_nav:
                    await asyncio.sleep(0.01)
                    if cmd_clean in ["start", "system", "shell", "sh", "linuxshell", "su", "operator", "admin"]:
                        resp = b"\r\nEntering BusyBox v1.35.0 CLI shell...\r\nroot@localhost:/# "
                    elif cmd_clean == "enable":
                        resp = b"\r\nlocalhost# "
                    else:
                        resp = b"\r\nEnter configuration commands, one per line. End with CNTL/Z.\r\nlocalhost(config)# "

                    writer.write(resp)
                    await writer.drain()

                else:
                    await asyncio.sleep(random.uniform(10.6, 11.2))
                    writer.write(f"\r\n{prompt}".encode('utf-8'))
                    await writer.drain()

            except asyncio.TimeoutError:
                break
    except Exception:
        pass

async def handle_connection(reader, writer):
    global global_connection_count
    peer = writer.get_extra_info('peername')
    sock = writer.get_extra_info('socket')
    if not peer:
        writer.close(); await writer.wait_closed(); return

    if sock:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 5)
        except Exception:
            pass

    try:
        header = await asyncio.wait_for(reader.readline(), timeout=5)
    except Exception:
        writer.close(); await writer.wait_closed(); return

    if not header:
        try:
            writer.close(); await writer.wait_closed()
        except Exception:
            pass
        return

    real_ip = peer[0]
    dest_port = 22
    header_str = header.decode('utf-8', errors='ignore')
    parts = header_str.split()
    if len(parts) >= 6:
        real_ip = parts[2]
        try:
            dest_port = int(parts[5])
        except Exception:
            pass

    current_ip_count = active_connections.get(real_ip, 0)
    if global_connection_count >= MAX_GLOBAL_CONNECTIONS or current_ip_count >= MAX_IP_CONNECTIONS:
        try:
            await asyncio.wait_for(reader.read(4096), timeout=0.05)
        except Exception:
            pass
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        return

    active_connections[real_ip] = current_ip_count + 1
    global_connection_count += 1

    try:
        if dest_port == 22:
            await run_ssh_tarpit(reader, writer)
        else:
            await run_telnet_tarpit(reader, writer, real_ip)
    except Exception:
        pass
    finally:
        global_connection_count -= 1
        if real_ip in active_connections:
            active_connections[real_ip] -= 1
            if active_connections[real_ip] <= 0:
                del active_connections[real_ip]
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass

async def main():
    server = await asyncio.start_server(
        handle_connection, host="0.0.0.0", port=9998,
        backlog=8192, limit=4096, reuse_address=True
    )
    print("[地雷監聽] 獨立非阻塞 TCP 泥潭 (黃金平衡重返 130s+ 版) 已於 Port 9998 啟動...", flush=True)
    async with server:
        await server.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())
