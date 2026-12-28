FROM python:alpine

WORKDIR /app

COPY sitecustomize.py /app/sitecustomize.py
COPY monitor.py /app/monitor.py
COPY entrypoint.sh /app/entrypoint.sh

RUN chmod +x /app/entrypoint.sh

ENTRYPOINT ["/app/entrypoint.sh"]
