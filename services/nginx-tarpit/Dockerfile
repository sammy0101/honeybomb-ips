FROM nginx:alpine

RUN rm -rf /etc/nginx/conf.d/* \
    && mkdir -p /etc/nginx/snippets /etc/nginx/deny /usr/share/nginx/html

COPY nginx.conf /etc/nginx/nginx.conf
COPY conf.d/personas.conf /etc/nginx/conf.d/personas.conf
COPY snippets/trap_locations.conf /etc/nginx/snippets/trap_locations.conf
COPY html/ /usr/share/nginx/html/
COPY entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
