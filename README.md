# 🛡️ HoneyBomb-IPS

整合 **主動威脅偵測、SSH/Telnet 蜜罐（Cowrie）、非阻塞 TCP 泥潭（Tarpit）、5GB Gzip 網頁壓縮炸彈** 與 **AbuseIPDB 自動聯防回報** 的多容器防禦系統，支援 `linux/amd64` 與 `linux/arm64` 雙架構（特別針對 **QNAP NAS + SSH Docker Compose** 最佳化）。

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
├── docker-compose.yml          # 生產部署設定（直接拉取 ghcr.io 映像檔）
└── docker-compose.build.yml    # 本地開發手動建置覆蓋設定
```

---

## ⚠️ 部署前必讀（安全與環境檢查）

1. **避免 Port 22 / 80 衝突（QNAP NAS 必做）**
   - `nginx-tarpit` 會綁定實體 **`22` (SSH)**、**`23` (Telnet)**、**`80`**、**`8081`** 等連接埠。
   - 請先進入 **QTS 控制台 → 網路與檔案服務 → Telnet / SSH**，將 NAS 本機管理用 SSH 改為其他連接埠（例如 `22222`），並確認 QTS Web 管理介面與網頁伺服器未使用 `80` / `8081` 埠。
2. **確認 GHCR Packages 已設為 Public**
   - 第一次透過 GitHub Actions 建置完映像檔後，即使倉庫本身為 Public，GitHub Container Registry 套件預設仍可能為 Private。
   - 請前往個人頁面 **Packages**，確認以下 5 個套件的可見度皆已改為 **Public**，否則 NAS 拉取時會回傳 `unauthorized` / `denied`：
     - `honeybomb-ips-engine`
     - `honeybomb-cowrie`
     - `honeybomb-ips-tarpit`
     - `honeybomb-nginx-tarpit`
     - `honeybomb-cowrie-cleaner`
3. **Zero-Secret 原則**
   - 絕對不要將含有真實 `ABUSEIPDB_API_KEY` 的 `.env` 上傳至 GitHub。CI 流程已整合 `gitleaks-action` 自動攔截機密外洩。

---

## 🚀 QNAP NAS SSH 部署教學

> 💡 QNAP 的 `/root` 與 `/home` 位於記憶體中，重開機會清空；**請務必將所有檔案放在 `/share/Container/` 底下。**

### 方法一：從 GitHub Release 部署（推薦用於指定版本，如 `v1.0.0`）

1. **SSH 登入 QNAP**（使用改過後的管理埠，例如 `ssh -p 22222 admin@你的NAS_IP`）。
2. **下載並解壓縮 Release 部署包**：
   ```bash
   mkdir -p /share/Container/honeybomb-deploy
   cd /share/Container/honeybomb-deploy

   # 下載指定版本 Release（範例為 v1.0.0）
   wget https://github.com/sammy0101/honeybomb-ips/releases/download/v1.0.0/honeybomb-ips-v1.0.0.tar.gz
   tar -xzvf honeybomb-ips-v1.0.0.tar.gz
   cd honeybomb-ips
   ```
3. **建立並寫入 `.env`**（詳見下方環境變數說明表）：
   ```bash
   cat << 'EOF' > .env
   GITHUB_OWNER=sammy0101
   IMAGE_TAG=1.0.0
   ABUSEIPDB_API_KEY=你的AbuseIPDB_API金鑰
   WHITELIST_IPS=
   DATA_DIR=/share/Container/honeybomb
   EOF
   ```
4. **驗證設定並啟動所有服務**：
   ```bash
   # 檢查語法與 .env 變數代換（無報錯即代表正常）
   docker compose config -q

   # 拉取映像檔並背景啟動
   docker compose pull
   docker compose up -d
   ```

---

### 方法二：追蹤 `main` 分支最新映像檔（`latest` 模式）

如果您希望每次 GitHub `main` 更新後能直接一鍵升級，不需要每次下載新壓縮檔：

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

---

### `.env` 參數說明

| 變數名稱 | 必填 | 說明 |
| :--- | :---: | :--- |
| `GITHUB_OWNER` | ✅ | GitHub 帳號或組織名稱，**必須全部小寫**（例：`sammy0101`） |
| `IMAGE_TAG` | ✅ | 映像檔標籤：使用 `latest`（追隨 `main`）或版號 **`1.0.0`**（⚠️ **不含 `v` 前綴**） |
| `ABUSEIPDB_API_KEY` | 選填 | AbuseIPDB v2 API Key，留空則僅執行本機封鎖不對外回報 |
| `WHITELIST_IPS` | 選填 | 永遠不封鎖的信任 IP / CIDR，逗號分隔（例：`1.2.3.4,5.6.7.0/24`）；本機公網 IP 與內網保留網段已內建自動白名單 |
| `DATA_DIR` | ✅ | 持久化資料儲存路徑，QNAP 預設 `/share/Container/honeybomb` |

---

## 🛠️ 日常維運與常用指令

在部署目錄 `/share/Container/honeybomb-deploy/honeybomb-ips` 下執行：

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
> ⏳ **初次啟動說明**：`ips-engine` 第一次啟動會壓製 5GB Gzip 壓縮地雷並存為 `/share/Container/honeybomb/cowrie-var/bomb.gzip`（約需數十秒），完成後再次重啟皆為秒速載入。

### 升級到最新版本
```bash
cd /share/Container/honeybomb-deploy/honeybomb-ips

# 若 .env 使用特定版號（如 1.0.0 -> 1.0.1），先編輯 .env 修改 IMAGE_TAG
# 若 .env 使用 IMAGE_TAG=latest，直接執行下方指令即可：
docker compose pull
docker compose up -d

# 清除舊版無用映像檔以釋放 NAS 空間
docker image prune -f
```
> 所有封鎖名單、白名單、蜜罐紀錄與 `bomb.gzip` 皆位於 `${DATA_DIR}`，更新與重建容器時不會遺失。

### 檢查或手動管理黑白名單
- **目前封鎖清單**：`/share/Container/honeybomb/nginx-deny/blockips.conf`
- **自動白名單清單**：`/share/Container/honeybomb/nginx-deny/whitelist.conf`
- **Nginx 存取日誌**：`/share/Container/honeybomb/nginx-deny/access.log` 與 `stream_access.log`
- **停止 / 重啟服務**：
  ```bash
  docker compose restart          # 重啟所有容器
  docker compose down             # 停止並移除容器（資料夾保留）
  ```

---

## 🔄 開發與 GitHub CI/CD 發版指南

1. **一般程式碼修改（自動更新 `:latest`）**：
   - 在 GitHub 網頁版或本機修改 `services/` 下程式並推送至 `main` 分支。
   - `.github/workflows/build-and-release.yml` 會自動執行：
     1. `security-and-lint`（Gitleaks 掃描 + Python / Shell / Compose 語法驗證）
     2. `build-and-push`（建置 `linux/amd64` + `linux/arm64` 映像檔並更新 GHCR `:latest`）
2. **建立正式版本（自動打包 Release）**：
   - 前往倉庫右側 **Releases → Draft a new release**，於 **Choose a tag** 輸入新版本（例如 `v1.0.1`），選取 `+ Create new tag: v1.0.1 on publish` 後點擊 **Publish release**（或本機執行 `git tag v1.0.1 && git push origin v1.0.1`）。
   - Actions 會自動建置對應版號（如 `1.0.1`）的雙架構映像檔，並將 `honeybomb-ips-v1.0.1.tar.gz` 與 `.zip` 上傳附加至該 Release。
3. **本機開發測試建置**：
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.build.yml build
   ```

---

## ❓ 常見問題排錯（Troubleshooting）

| 錯誤現象 | 原因與解法 |
| :--- | :--- |
| **`docker compose pull` 出現 `denied` / `unauthorized`** | 5 個 GHCR Packages 尚未設為 **Public**，請到 GitHub **Packages** 分頁將各套件的 Visibility 改為 Public。 |
| **`manifest for .../honeybomb-xxx:v1.0.0 not found`** | `.env` 中的 `IMAGE_TAG` 誤加了 `v` 前綴。請將 `IMAGE_TAG=v1.0.0` 改為 `IMAGE_TAG=1.0.0`（或 `latest`）。 |
| **`Bind for 0.0.0.0:22 failed: port is already allocated`** | QNAP 本機 SSH 仍佔用 Port 22，請先到 QTS 控制台更改本機 SSH 連接埠；若為 Port `80` / `8081` 衝突，請關閉或調整 QTS 內建網頁服務埠號。 |
| **`wget` 下載 Release 出現 `404 Not Found`** | 該 Tag 尚未建立 Release，或 GitHub Actions 的 `release` 階段尚未跑完綠燈，請檢查 **Actions** 頁面進度。 |
| **權限錯誤（非 `admin` 帳號登入 SSH）** | 在 `docker compose` 指令前加上 `sudo`（例：`sudo docker compose up -d`）。 |
