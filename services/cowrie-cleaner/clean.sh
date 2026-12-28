#!/bin/sh
TARGET_DIR="/cowrie-var/lib/cowrie/downloads"
LOG_DIR="/cowrie-var/log/cowrie"
NGINX_LOG_DIR="/nginx-deny"
echo "[維護核心] 自動空間保護與自癒巡檢機制已成功啟動！"

LAST_DATE=$(date +%Y-%m-%d)

while true; do
    if [ -d "$TARGET_DIR" ]; then
        find "$TARGET_DIR" -type f -mtime +7 -exec rm -f {} +
    fi

    CURRENT_DATE=$(date +%Y-%m-%d)
    if [ "$CURRENT_DATE" != "$LAST_DATE" ]; then
        if [ -f "$NGINX_LOG_DIR/access.log" ]; then
            echo "[日誌輪替] 備份 Nginx 存取日誌 (access.log): $LAST_DATE"
            cp "$NGINX_LOG_DIR/access.log" "$NGINX_LOG_DIR/access.log.$LAST_DATE"
            truncate -s 0 "$NGINX_LOG_DIR/access.log"
        fi
        if [ -f "$NGINX_LOG_DIR/error.log" ]; then
            echo "[日誌輪替] 備份 Nginx 錯誤日誌 (error.log): $LAST_DATE"
            cp "$NGINX_LOG_DIR/error.log" "$NGINX_LOG_DIR/error.log.$LAST_DATE"
            truncate -s 0 "$NGINX_LOG_DIR/error.log"
        fi
        if [ -f "$NGINX_LOG_DIR/stream_access.log" ]; then
            echo "[日誌輪替] 備份 TCP 串流日誌 (stream_access.log): $LAST_DATE"
            cp "$NGINX_LOG_DIR/stream_access.log" "$NGINX_LOG_DIR/stream_access.log.$LAST_DATE"
            truncate -s 0 "$NGINX_LOG_DIR/stream_access.log"
        fi
        LAST_DATE="$CURRENT_DATE"
    fi

    if [ -d "$LOG_DIR" ]; then
        find "$LOG_DIR" -type f -name "cowrie.json.*" -mtime +14 -exec rm -f {} +
        find "$LOG_DIR" -type f -name "cowrie.log.*" -mtime +14 -exec rm -f {} +
    fi
    if [ -d "$NGINX_LOG_DIR" ]; then
        find "$NGINX_LOG_DIR" -type f -name "access.log.*" -mtime +14 -exec rm -f {} +
        find "$NGINX_LOG_DIR" -type f -name "error.log.*" -mtime +14 -exec rm -f {} +
        find "$NGINX_LOG_DIR" -type f -name "stream_access.log.*" -mtime +14 -exec rm -f {} +
    fi

    COWRIE_SIZE_MB=$(du -sm "/cowrie-var" 2>/dev/null | awk '{print $1}')
    if [ -n "$COWRIE_SIZE_MB" ] && [ "$COWRIE_SIZE_MB" -gt 10240 ]; then
        echo "[空間警報] 🚨 蜜罐資料夾佔用超過 10GB (${COWRIE_SIZE_MB}MB)！強制執行安全清理..."
        if [ -d "$TARGET_DIR" ]; then
            find "$TARGET_DIR" -type f -exec rm -f {} +
        fi
        if [ -d "$LOG_DIR" ]; then
            find "$LOG_DIR" -type f -name "cowrie.json.*" -exec rm -f {} +
            find "$LOG_DIR" -type f -name "cowrie.log.*" -exec rm -f {} +
        fi
        [ -f "$LOG_DIR/cowrie.json" ] && truncate -s 0 "$LOG_DIR/cowrie.json"

        touch "$LOG_DIR/cowrie.json"
        chmod 666 "$LOG_DIR/cowrie.json"
        chmod -R 777 "$TARGET_DIR"
        echo "[清理成功] 🧹 空間已釋放，權限已自動自癒維護！"
    fi

    sleep 300
done
