#!/bin/sh
ulimit -n 65535 2>/dev/null || true
exec python3 /app/tarpit.py
