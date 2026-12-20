"""Сквозной тест API через внутренний HTTP-вход HAProxy."""
import json
import os
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from redis import Redis

suffix = os.getenv("TEST_SUFFIX") or secrets.token_hex(5)
client = "demo_client" + suffix
courier = "demo_courier" + suffix
other = "demo_other" + suffix
number = "TRK-" + suffix
path = "/shipments/" + number
password = secrets.token_urlsafe(16)


def request(method, path, status, data=None, token=None):
    form = path in ("/token", "/auth/token")
    headers = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data:
        if form:
            body = urlencode(data).encode()
        else:
            body = json.dumps(data).encode()
    req = Request("http://haproxy:8080" + path, data=body, headers=headers, method=method)
    try:
        res = urlopen(req, timeout=10)
    except HTTPError as exc:
        res = exc
    with res:
        print(method, path, res.status, res.headers.get("X-Backend"))
        assert res.status == status, (path, status, res.status)
        if status == 204:
            return
        result = json.load(res)
        if "source" in result:
            print("  source =", result["source"])
        return result


def login(name, pwd=password):
    return request("POST", "/auth/token", 200, {"username": name, "password": pwd})["access_token"]


# 1. Создать клиентов и показать, что курьер ждёт одобрения администратора.
admin = login(os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"])
for name, role in [(client, "client"), (other, "client"), (courier, "courier")]:
    request("POST", "/auth/register", 201, {"username": name, "password": password, "role": role})
request("POST", "/token", 403, {"username": courier, "password": password})
pair = request("POST", "/token", 200, {"username": client, "password": password})
assert pair["expires_in"] == 900
new = request("POST", "/auth/refresh", 200, {"refresh_token": pair["refresh_token"]})
assert new["refresh_token"] != pair["refresh_token"]
assert request("GET", "/users/me", 200, token=new["access_token"])["username"] == client
# Повторное предъявление старого refresh отзывает именно эту сессию.
request("POST", "/auth/refresh", 401, {"refresh_token": pair["refresh_token"]})
request("GET", "/users/me", 401, token=new["access_token"])
session = request("POST", "/auth/token", 200, {"username": client, "password": password})
reader, stranger = session["access_token"], login(other)
request("POST", "/admin/approve/" + courier, 403, token=reader)
request("POST", "/admin/approve/" + courier, 200, token=admin)
writer = login(courier)

# 2. Только курьер может записать статус. Переназначить владельца нельзя.
data = {"status": "created", "client_id": client}
request("POST", path, 403, data, reader)
request("POST", path, 422, {**data, "client_id": "missing" + suffix}, writer)
request("POST", path, 409, {"status": "created"}, writer)
request("POST", path, 202, data, writer)
request("GET", path, 403, token=stranger)
request("POST", path, 409, {**data, "client_id": other}, writer)
request("POST", path, 202, {"status": "in_transit"}, writer)

# 3. Сравнить чтение с прогретым и пустым кэшем.
result = request("GET", path, 200, token=reader)
assert result["client_id"] == client and result["status"] == "in_transit"
if os.getenv("CACHE_DOWN"):
    assert result["source"] == "db"
else:
    assert result["source"] == "cache"
    redis = Redis.from_url(os.environ["REDIS_URL"])
    assert redis.delete("shipment:v3:" + number)
    request("GET", path, 403, token=stranger)
    assert request("GET", path, 200, token=reader)["source"] == "db"
    assert request("GET", path, 200, token=reader)["source"] == "cache"

# 4. История и уведомления видны только владельцу.
history = request("GET", path + "/history", 200, token=reader)
assert [row["status"] for row in history] == ["created", "in_transit"]
request("GET", path + "/history", 404, token=stranger)
request("GET", "/notifications", 403, token=writer)
for _ in range(30):
    inbox = request("GET", "/notifications", 200, token=reader)
    if len(inbox) >= 2:
        break
    time.sleep(0.5)
assert len(inbox) == 2 and all(row["tracking_no"] == number for row in inbox)
assert not request("GET", "/notifications", 200, token=stranger)
read = f"/notifications/{inbox[0]['id']}/read"
request("PATCH", read, 404, token=stranger)
marked = request("PATCH", read, 200, token=reader)
assert marked["read_at"] and request("PATCH", read, 200, token=reader) == marked

# 5. Удаление, блокировка курьера и завершение сессии клиента.
request("DELETE", path, 202, token=writer)
request("GET", path, 404, token=reader)
request("PUT", "/admin/users/" + courier + "/access", 200,
        {"role": "client", "is_active": False}, admin)
request("POST", path, 401, data, writer)
request("POST", "/auth/logout", 204, token=reader)
request("POST", "/auth/refresh", 401, {"refresh_token": session["refresh_token"]})
request("GET", "/notifications", 401, token=reader)
request("GET", path, 401, token=reader)
print("passed", number)
