# 🛡️ HoneyBomb-IPS

整合 **主動威脅偵測、SSH/Telnet 蜜罐（Cowrie）、非阻塞 TCP 泥潭（Tarpit）、5GB Gzip 網頁壓縮炸彈** 與 **AbuseIPDB 自動聯防回報** 的多容器防禦系統，支援 `linux/amd64` 與 `linux/arm64` 雙架構，適用於一般 **Linux 伺服器 / VPS（Ubuntu、Debian、Rocky/AlmaLinux 等）** 與 **NAS（QNAP、Synology 等）**。

---

## 📐 系統架構與服務總覽

```mermaid
flowchart LR
    Attacker[外部攻擊者 / 掃描器] -->|TCP 22 / 23| Nginx[nginx-tarpit<br/>入口分流 & 偽裝門戶]
    Attacker -->|HTTP 80, 2000, 3000, 5000... 等 13 埠| Nginx

    Nginx -->|正常/初次 SSH & Telnet| Cowrie[cowrie<br/>SSH/Telnet 誘捕蜜罐]
    Nginx -->|已封鎖 IP 的 SSH & Telnet| Tarpit[ips-tarpit<br/>非阻塞 130s+ 泥潭]
    Nginx -->|高風險探測 / 已封鎖 IP / 惡意 Bot| Bomb[ips-engine :9999<br/>5GB Gzip 串流地雷]

    Cowrie -->|cowrie.json| Engine[ips-engine<br/>威脅分析 / 黑白名單 / AbuseIPDB]
    Nginx -->|access.log / stream_access.log| Engine
    Engine -->|blockips.conf / whitelist.conf| Nginx
    Engine -->|kill_ips.txt 即時斷線信號| Cowrie

    Cleaner[cowrie-cleaner<br/>自動日誌輪替 & 空間守護] -->|清理 >10GB / 14天舊檔| Storage[(cowrie-var & nginx-deny)]
    Engine --> Storage
    Cowrie --> Storage
    Nginx --> Storage
```

### 服務與埠號對照

| Service 名稱 | Container 名稱 | 負責功能 | 開放埠號（Host） |
| :--- | :--- | :--- | :--- |
| `ips-engine` | `ips_engine` | 日誌監控、AbuseIPDB 回報、產生/供應 5GB Gzip 地雷、即時踢除信號 | 內部 `9999` |
| `cowrie` | `cowrie_honeypot` | SSH/Telnet 蜜罐（支援 HAProxy `PROXY protocol` 還原真實來源 IP） | 內部 `2222`, `2223` |
| `ips-tarpit` | `ips_tarpit` | 異步非阻塞 TCP 泥潭（鎖死已封鎖的 SSH/Telnet 攻擊連線） | 內部 `9998` |
| `nginx-tarpit` | `nginx_gzip_bomb` | 5 種偽裝門戶（QTS/DSM/Grafana/Portainer/Confluence）、蜜罐與泥潭分流 | `22, 23, 80, 2000, 3000, 5000, 5001, 6200, 8000, 8081, 8090, 8443, 8880, 9000, 51000` |
| `cowrie-cleaner` | `cowrie_cleaner` | 每日日誌輪替、7 天清理惡意下載物、14 天清理舊日誌、超過 10GB 自動釋放 | 無 |

---

## 📁 專案目錄結構

```text
honeybomb-ips/
├── .github/workflows/
│   └── build-and-release.yml   # CI/CD：Gitleaks 掃描、語法驗證、建置多架構 GHCR、打包 Release
├── services/
│   ├── ips-engine/             # 核心監控 (monitor.py)、Cowrie Patch (sitecustomize.py)
│   ├── cowrie/                 # Cowrie 啟動腳本 (start_cowrie.py)
│   ├── ips-tarpit/             # 非阻塞 TCP 泥潭 (tarpit.py)
│   ├── nginx-tarpit/           # Nginx 設定、分流規則、5 組偽裝登入頁面 HTML
│   └── cowrie-cleaner/         # 磁碟空間守護與日誌輪替腳本 (clean.sh)
├── .env.example                # 環境變數範本（不含真實金鑰）
├── .gitignore                  # 阻擋 .env、日誌與 *.gzip 被提交
├── docker-compose.yml          # 生產部署設定（預設拉取 ghcr.io :latest）
└── docker-compose.build.yml    # 本地開發手動建置覆蓋設定
```

---

## ⚠️ 部署前必讀（安全與系統檢查）

1. **避免 SSH（Port 22）與網頁埠衝突（最重要！）**
   - `nginx-tarpit` 預設會綁定主機的 **`22` (SSH)**、**`23` (Telnet)**、**`80`** 等連接埠。
   - **部署前請務必先把主機原本的 SSH 管理埠改走其他埠（例如 `22222`）**，並確認防火牆已放行新 SSH 埠且測試可成功連線，才啟動本專案，否則會產生埠號衝突或導致無法連線管理主機。
   - 若主機已佔用 `80` 或其他列表中的埠號，請先釋放該埠，或在 `docker-compose.yml` 中移除／調整對應的 port 映射。
2. **確認 GHCR Packages 已設為 Public**
   - 第一次透過 GitHub Actions 建置完映像檔後，即使倉庫是 Public，GHCR 套件預設仍可能為 Private。
   - 請至 GitHub 個人頁面 **Packages**，確認以下 5 個套件皆為 **Public**（否則會出現 `unauthorized` / `denied`）：
     `honeybomb-ips-engine`、`honeybomb-cowrie`、`honeybomb-ips-tarpit`、`honeybomb-nginx-tarpit`、`honeybomb-cowrie-cleaner`。
3. **Zero-Secret 原則**
   - 絕對不要將含有真實 `ABUSEIPDB_API_KEY` 的 `.env` 提交至 GitHub。CI 流程已整合 `gitleaks-action` 自動攔截機密外洩。

---

## 🚀 快速部署教學（統一採用 `latest` 最新版）

### 事前準備
確認主機已安裝 **Docker Engine** 與 **Docker Compose v2**（可用 `docker compose version` 確認）。若尚未安裝（以 Ubuntu/Debian 為例）：
```bash
curl -fsSL https://get.docker.com | sh
sudo systemctl enable --now docker
```

*(若為一般 Linux VPS，建議先在 `/etc/ssh/sshd_config` 將 `Port 22` 改為 `Port 22222`、放行防火牆並重啟 `sshd`，確認新埠可登入後再往下操作。)*

---

### 一鍵下載與啟動（Linux / VPS 通用）

```bash
# 1. 建立持久化部署目錄（例：/opt/honeybomb/honeybomb-ips）
sudo mkdir -p /opt/honeybomb/honeybomb-ips
cd /opt/honeybomb/honeybomb-ips

# 2. 下載最新設定檔
wget -O docker-compose.yml https://raw.githubusercontent.com/sammy0101/honeybomb-ips/main/docker-compose.yml

# 3. 寫入 .env（預設追蹤 latest，以後升級免修改 .env；請將金鑰換成自己的）
cat << 'EOF' > .env
GITHUB_OWNER=sammy0101
IMAGE_TAG=latest
ABUSEIPDB_API_KEY=你的AbuseIPDB_API金鑰
WHITELIST_IPS=
DATA_DIR=./data
EOF

# 4. 驗證設定、拉取最新映像檔並背景啟動
docker compose config -q
docker compose pull
docker compose up -d
```

<details>
<summary>📌 <b>進階選項：如需鎖定特定 Release 版號（非 latest）</b></summary>

若需固定版本或回滾，可在下載對應 Release 壓縮包後，將 `.env` 中的 `IMAGE_TAG` 改為指定版號（**不含 `v` 前綴**，例如 `IMAGE_TAG=1.0.0`），再執行 `docker compose pull && docker compose up -d`。

</details>

---

### `.env` 參數說明

| 變數名稱 | 必填 | 說明 |
| :--- | :---: | :--- |
| `GITHUB_OWNER` | ✅ | GitHub 帳號或組織名稱，**必須全部小寫**（例：`sammy0101`） |
| `IMAGE_TAG` | ✅ | 映像檔標籤，建議固定填 **`latest`**（自動追隨 `main` 最新版，免改 `.env`） |
| `ABUSEIPDB_API_KEY` | 選填 | AbuseIPDB v2 API Key，留空則僅執行本機封鎖不對外回報 |
| `WHITELIST_IPS` | 選填 | 永遠不封鎖的信任 IP / CIDR，逗號分隔（例：`1.2.3.4,5.6.7.0/24`）；本機公網 IP 與內網保留網段已內建自動白名單 |
| `DATA_DIR` | ✅ | 持久化資料儲存路徑（通用 Linux 建議 `./data` 或 `/opt/honeybomb/data`；QNAP 建議 `/share/Container/honeybomb`） |

---

## 🖥️ NAS 環境專屬補充（QNAP / Synology）

NAS 系統通常會將 `/root` 放在記憶體（重開機清空），且預設 Web 管理介面會佔用 `80` / `5000` / `8080` 等埠，部署時請依下方範例調整路徑與連接埠：

<details>
<summary>📌 <b>QNAP QTS（SSH 部署完整範例）</b></summary>

1. **避開 QTS 系統埠**：於 **QTS 控制台 → 網路與檔案服務 → Telnet / SSH** 將本機 SSH 改為非 22 埠（例：`22222`），並確認網頁伺服器未佔用 `80` / `8081`。
2. **SSH 一鍵部署指令**（放在 `/share/Container/` 底下才不會因重開機遺失；若非使用 `admin` 登入，指令前請加 `sudo`）：
   ```bash
   mkdir -p /share/Container/honeybomb-deploy/honeybomb-ips
   cd /share/Container/honeybomb-deploy/honeybomb-ips

   wget -O docker-compose.yml https://raw.githubusercontent.com/sammy0101/honeybomb-ips/main/docker-compose.yml

   cat << 'EOF' > .env
   GITHUB_OWNER=sammy0101
   IMAGE_TAG=latest
   ABUSEIPDB_API_KEY=你的AbuseIPDB_API金鑰
   WHITELIST_IPS=
   DATA_DIR=/share/Container/honeybomb
   EOF

   docker compose config -q
   docker compose pull
   docker compose up -d
   ```
   *(啟動後會自動出現在 Container Station 介面中。)*

</details>

<details>
<summary>📌 <b>Synology DSM（SSH 部署注意事項）</b></summary>

1. **避開 DSM 系統埠**：DSM 預設會佔用 `5000` / `5001`（若需保留給 DSM 使用，請至 DSM 控制台更改管理埠，或從 `docker-compose.yml` 移除 `5000:5000`、`5001:5001`），並於 **控制台 → 終端機與 SNMP** 將本機 SSH 改為非 22 埠。
2. **部署路徑**：將目錄改為 `/volume1/docker/honeybomb-deploy/honeybomb-ips`，並於 `.env` 設定 `DATA_DIR=/volume1/docker/honeybomb`，執行時指令前加上 `sudo`。

</details>

---

## 🛠️ 日常維運與一鍵升級

切換到您的部署目錄（含 `docker-compose.yml` 與 `.env` 的資料夾）執行：

### 一鍵升級至最新版（免改 `.env`）
只要 GitHub `main` 更新且 Actions 跑完綠燈，執行以下指令即可完成無痛升級：
```bash
docker compose pull
docker compose up -d

# 清除舊版無用映像檔釋放空間
docker image prune -f
```
> 若 `docker-compose.yml` 本身也有更新，升級前順便執行一次 `wget -O docker-compose.yml https://raw.githubusercontent.com/sammy0101/honeybomb-ips/main/docker-compose.yml` 即可。所有封鎖名單、白名單、蜜罐紀錄與 `bomb.gzip` 皆保存在 `${DATA_DIR}` 中不會遺失。

### 查看狀態與即時日誌
```bash
# 查看 5 個容器運行狀態
docker compose ps

# 查看防禦核心即時偵測、封鎖與回報日誌
docker compose logs -f ips-engine

# 查看 TCP 泥潭誘捕狀態
docker compose logs -f ips-tarpit

# 同時檢視全部服務最近 100 行日誌
docker compose logs --tail=100 -f
```
> ⏳ **初次啟動說明**：`ips-engine` 第一次啟動會在 `${DATA_DIR}/cowrie-var/bomb.gzip` 壓製 5GB Gzip 壓縮地雷（約需數十秒），完成後再次重啟皆為秒速載入。

### 檢查名單與服務控制
- **目前封鎖清單**：`${DATA_DIR}/nginx-deny/blockips.conf`
- **自動白名單清單**：`${DATA_DIR}/nginx-deny/whitelist.conf`
- **Nginx 存取日誌**：`${DATA_DIR}/nginx-deny/access.log` 與 `stream_access.log`
- **常用控制**：
  ```bash
  docker compose restart          # 重啟所有容器
  docker compose stop             # 僅暫停容器（不移除）
  ```

---

## 🧹 移除容器與乾淨重裝教學

### 1. 停止並移除所有容器與舊映像檔

若需要移除服務或解決「容器名稱已存在（`container name is already in use`）」衝突，請依序執行：

```bash
# 1. 進入部署目錄關閉並移除 Compose 管理的容器與網路（請替換為您的部署目錄路徑）
cd /opt/honeybomb/honeybomb-ips 2>/dev/null && docker compose down --remove-orphans
# （若為 QNAP 請改用：cd /share/Container/honeybomb-deploy/honeybomb-ips）

# 2. 強制清除任何同名殘留容器（涵蓋過去手動或舊專案建立的容器）
docker rm -f ips_engine cowrie_honeypot ips_tarpit nginx_gzip_bomb cowrie_cleaner 2>/dev/null || true

# 3. 清除未使用的映像檔與網路以釋放磁碟空間
docker network prune -f
docker image prune -a -f
```

### 2. 清理設定與資料夾（依需求二選一）

- **選項 A：只移除部署設定（保留封鎖名單、日誌與 5GB `bomb.gzip` 快取，適合重裝或換版）**
  ```bash
  # 通用 Linux 範例（視您的安裝路徑調整）
  rm -rf /opt/honeybomb/honeybomb-ips

  # QNAP NAS 範例
  # rm -rf /share/Container/honeybomb-deploy
  ```

- **選項 B：徹底移除歸零（⚠️ 不可逆操作，將永久刪除所有日誌、封鎖名單與 `bomb.gzip`）**
  ```bash
  # 通用 Linux 範例（請先確認資料夾內沒有要保留的檔案與 .env 金鑰）
  rm -rf /opt/honeybomb

  # QNAP NAS 範例
  # rm -rf /share/Container/honeybomb-deploy
  # rm -rf /share/Container/honeybomb
  ```

### 3. 重新安裝
完成上述步驟後，直接回到上方「**🚀 快速部署教學**」重新拉取 `docker-compose.yml` 並執行 `docker compose pull && docker compose up -d` 即可。

---

## 🔄 開發與 GitHub CI/CD 發版指南

1. **一般程式碼修改（自動更新 `:latest`）**：
   - 修改 `services/` 下程式並推送至 `main` 分支，`.github/workflows/build-and-release.yml` 會自動執行安全掃描（Gitleaks）、語法檢查並建置推送 `linux/amd64` + `linux/arm64` 的 `:latest` 映像檔。
2. **建立正式版本（自動打包 Release）**：
   - 前往 GitHub 倉庫右側 **Releases → Draft a new release**，於 **Choose a tag** 輸入新版本（例如 `v1.0.1`），選取 `+ Create new tag: v1.0.1 on publish` 後點擊 **Publish release**（或本機執行 `git tag v1.0.1 && git push origin v1.0.1`）。
   - Actions 會自動建置對應版號（如 `1.0.1`）映像檔，並將壓縮包附加至該 Release。
3. **本機開發測試建置**：
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.build.yml build
   ```

---

## ❓ 常見問題排錯（Troubleshooting）

| 錯誤現象 | 原因與解法 |
| :--- | :--- |
| **`docker compose pull` 出現 `denied` / `unauthorized`** | 5 個 GHCR Packages 尚未設為 **Public**，請到 GitHub **Packages** 分頁將各套件的 Visibility 改為 Public。 |
| **`manifest for .../honeybomb-xxx:v1.0.0 not found`** | `.env` 中的 `IMAGE_TAG` 誤加了 `v` 前綴，建議直接改為 `IMAGE_TAG=latest`（若指定版號則不加 `v`，如 `1.0.0`）。 |
| **`Bind for 0.0.0.0:22 failed: port is already allocated`** | 主機原本的 SSH 服務（或防火牆/Nginx/Web 服務）佔用了 Port `22` / `80`，請先更改主機 SSH 埠或釋放對應埠號。 |
| **`Conflict. The container name "/ips_engine" is already in use`** | 主機上仍有舊版同名容器殘留，請執行上方「**🧹 移除容器與乾淨重裝教學**」中的 `docker rm -f ...` 指令清除後重試。 |
| **`permission denied while trying to connect to the Docker daemon`** | 目前登入帳號無 Docker 執行權限，請在指令前加上 `sudo`，或將使用者加入 `docker` 群組。 |
