#!/bin/sh
mkdir -p /etc/nginx/deny
touch /etc/nginx/deny/blockips.conf
touch /etc/nginx/deny/whitelist.conf
chown -R 101:101 /etc/nginx/deny
chmod 775 /etc/nginx/deny
chmod 664 /etc/nginx/deny/blockips.conf
chmod 664 /etc/nginx/deny/whitelist.conf

echo "[Nginx-Init] 等待後端防禦引擎與泥坑埠就緒..."
WAIT_COUNT=0
while [ $WAIT_COUNT -lt 25 ]; do
    if nc -z -w 1 ips-tarpit 9998 >/dev/null 2>&1 && \
       nc -z -w 1 cowrie 2222 >/dev/null 2>&1 && \
       nc -z -w 1 cowrie 2223 >/dev/null 2>&1 && \
       nc -z -w 1 ips-engine 9999 >/dev/null 2>&1; then
        echo "[Nginx-Init] 所有後端服務已就緒！"
        break
    fi
    WAIT_COUNT=$((WAIT_COUNT + 1))
    sleep 1
done

(
  echo "[Nginx-Watcher] 自主監控重載守護程序已啟動..."
  LAST_HASH=$(md5sum /etc/nginx/deny/blockips.conf /etc/nginx/deny/whitelist.conf 2>/dev/null | md5sum | awk '{print $1}')
  while true; do
      sleep 0.5
      CURRENT_HASH=$(md5sum /etc/nginx/deny/blockips.conf /etc/nginx/deny/whitelist.conf 2>/dev/null | md5sum | awk '{print $1}')
      if [ "$CURRENT_HASH" != "$LAST_HASH" ]; then
          if nginx -t >/dev/null 2>&1; then
              echo "[Nginx-Watcher] 偵測到黑白名單變動，執行 Nginx 無損重載..."
              nginx -s reload >/dev/null 2>&1
              LAST_HASH="$CURRENT_HASH"
          else
              echo "[Nginx-Watcher-WARN] 名單語法驗證失敗，跳過本次重載以保護服務！"
          fi
      fi
  done
) &

echo 'HoneyBomb 網頁防禦系統 (0誤炸極簡日誌版) 啟動成功！'
exec nginx -g 'daemon off;'
