FROM nginx:1.30-alpine
COPY nginx.conf /etc/nginx/nginx.conf
COPY start.sh /start.sh
COPY index.html styles.css app.js /srv/ui/
USER nginx
EXPOSE 8080
ENTRYPOINT ["sh", "/start.sh"]
