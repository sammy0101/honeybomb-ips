FROM python:alpine

WORKDIR /app

COPY tarpit.py /app/tarpit.py
COPY entrypoint.sh /app/entrypoint.sh

RUN chmod +x /app/entrypoint.sh

ENTRYPOINT ["/app/entrypoint.sh"]
