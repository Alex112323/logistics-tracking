#!/bin/sh
set -eu

# Правила действуют только внутри контейнера HAProxy.
# Создаём цепочку TRACKING. При повторном запуске очищаем её старые правила.
iptables -N TRACKING 2>/dev/null || iptables -F TRACKING
iptables -C INPUT -j TRACKING 2>/dev/null || iptables -I INPUT -j TRACKING

# Разрешаем локальную проверку здоровья и ответы на уже открытые соединения.
iptables -A TRACKING -i lo -j ACCEPT
iptables -A TRACKING -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT

# Каждая строка разрешает одной подсети доступ к одному порту.
iptables -A TRACKING -p tcp -s 172.29.81.0/24 --dport 8080 -j ACCEPT
iptables -A TRACKING -p tcp -s 172.29.82.0/24 --dport 5432 -j ACCEPT
iptables -A TRACKING -p tcp -s 172.29.83.0/24 --dport 5672 -j ACCEPT
iptables -A TRACKING -p tcp -s 172.29.84.0/24 --dport 8404 -j ACCEPT

# Внутренняя проверка сессий — только Shipment, Notification и узел Minikube.
for host in 20 31 32 35 36; do
  iptables -A TRACKING -p tcp -s "172.29.85.$host" --dport 8081 -j ACCEPT
done

# Остальным TCP-клиентам явно отказываем. Прочие пакеты отбрасываем.
iptables -A TRACKING -p tcp -j REJECT --reject-with tcp-reset
iptables -A TRACKING -j DROP

# Настройка завершена. Сам прокси работает под пользователем haproxy.
exec su-exec haproxy haproxy -W -db -f /usr/local/etc/haproxy/haproxy.cfg
