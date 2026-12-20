"""Проверка одного порта. Аргументы передаёт tests/firewall.sh."""
import socket
import sys

host, port, expected = sys.argv[1:]
try:
    with socket.create_connection((host, int(port)), timeout=3):
        actual = "allow"
except ConnectionRefusedError:
    # Правило REJECT возвращает TCP reset. Ошибку DNS и таймаут здесь не ловим.
    actual = "reject"

print(socket.gethostname(), host, port, actual)
assert actual == expected, f"Ожидали {expected}, получили {actual}"
