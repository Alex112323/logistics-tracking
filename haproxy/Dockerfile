FROM haproxy:3.0-alpine
USER root
RUN apk add --no-cache iptables su-exec
COPY haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg
COPY firewall.sh /firewall.sh
ENTRYPOINT ["sh", "/firewall.sh"]
