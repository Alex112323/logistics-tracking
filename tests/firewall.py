"""Проверка одного порта. Аргументы передаёт tests/firewall.sh."""
import errno
import socket
import sys

host, port, expected = sys.argv[1:]
try:
    with socket.create_connection((host, int(port)), timeout=3):
        actual = "allow"
except ConnectionRefusedError:
    # Правило REJECT возвращает TCP reset. Ошибка DNS всегда прерывает тест.
    actual = "reject"
except OSError as exc:
    # Внутренние сети Docker разделены. Ошибку DNS за изоляцию не принимаем.
    if exc.errno not in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT):
        raise
    actual = "isolated"

print(socket.gethostname(), host, port, actual)
assert actual == expected, f"Ожидали {expected}, получили {actual}"
