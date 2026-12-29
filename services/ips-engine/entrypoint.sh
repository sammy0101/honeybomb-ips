#!/bin/sh
set -e

ulimit -n 65535 2>/dev/null || true

mkdir -p /cowrie-var/log/cowrie
mkdir -p /cowrie-var/lib/cowrie/downloads
mkdir -p /cowrie-var/lib/cowrie/db
mkdir -p /cowrie-var/custom_python
mkdir -p /nginx-deny

touch /cowrie-var/log/cowrie/cowrie.json
touch /cowrie-var/kill_ips.txt
touch /nginx-deny/blockips.conf
touch /nginx-deny/whitelist.conf

cp /app/sitecustomize.py /cowrie-var/custom_python/sitecustomize.py.tmp
chmod 644 /cowrie-var/custom_python/sitecustomize.py.tmp
mv -f /cowrie-var/custom_python/sitecustomize.py.tmp /cowrie-var/custom_python/sitecustomize.py

sleep 3

python3 -c '
import urllib.request, os
print("正在透過 Python 內建標準庫獲取外網公網 IP...")
try:
    my_ip = urllib.request.urlopen("https://api.ipify.org", timeout=5).read().decode("utf-8").strip()
    print(f"獲取成功，外網 IP 為: {my_ip}")
except Exception as e:
    my_ip = "您的NAS公網IP"
    print(f"外網解析暫時超時 ({e})，套用備用預設值")

os.makedirs("/cowrie-var/honeyfs/root", exist_ok=True)
os.makedirs("/cowrie-var/honeyfs/home/ubuntu", exist_ok=True)

with open("/cowrie-var/honeyfs/root/QNAP_Database_Backup_Keys.txt", "w") as f:
    f.write(f"""# =========================================================================
# QNAP QTS SYSTEM DATABASE BACKUP ENCRYPTION KEYS - INTERNAL USE ONLY
# =========================================================================
AES_KEY: 8f9a2c3b4d5e6f7a8b9c0d1e2f3a4b5c
IV_KEY:  1a2b3c4d5e6f7g8h

Download encrypted configuration and database backup from:
http://{my_ip}:8000/qnap_database_backup.sql
""")

with open("/cowrie-var/honeyfs/home/ubuntu/Docker_Compose_Vault.txt", "w") as f:
    f.write(f"""# =========================================================================
# PORTAINER & DOCKER DEPLOYMENT SECRETS
# =========================================================================
Emergency deployment configuration available at:
http://{my_ip}:9000/docker-compose-secrets.yml
""")
print("跨服務金絲雀地雷文件注入成功！")
'

echo "正在套用最小化安全權限 (775 / 664) 並對齊容器 UID (cowrie=999, nginx=101)..."
chown -R 999:999 /cowrie-var
chmod -R 775 /cowrie-var
chmod 666 /cowrie-var/log/cowrie/cowrie.json
chmod 666 /cowrie-var/kill_ips.txt
chmod -R 777 /cowrie-var/lib/cowrie/downloads
chmod 755 /cowrie-var/custom_python
chmod 644 /cowrie-var/custom_python/sitecustomize.py

chown -R 101:101 /nginx-deny
chmod -R 775 /nginx-deny
chmod 664 /nginx-deny/blockips.conf
chmod 664 /nginx-deny/whitelist.conf

exec python3 /app/monitor.py
