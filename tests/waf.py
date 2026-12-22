import http.client
import ssl
import sys
import time

context = ssl.create_default_context(cafile="/ca.crt")


def expect(method, path, status, rule=None):
    conn = http.client.HTTPSConnection("waf", 8443, context=context, timeout=5)
    conn.request(method, path, headers={
        "Content-Type": "text/plain", "X-Real-IP": "127.0.0.1",
        "X-Forwarded-For": "127.0.0.1",
    })
    response = conn.getresponse()
    observed = response.getheader("X-WAF-Rule")
    body = response.read()
    conn.close()
    print(method, path, response.status, observed)
    assert (response.status, observed) == (status, rule), body
    if path.startswith("/ui") and not rule:
        assert response.getheader("X-Backend") in {"frontend1", "frontend2"}
        if status == 200:
            mime = response.headers.get_content_type()
            expected = {"/ui/styles.css": "text/css", "/ui/app.js": "application/javascript"}
            assert mime == expected.get(path, "text/html"), (path, mime)
    return body


if sys.argv[1] == "deny":
    assert b"IP forbidden" in expect("GET", "/", 403)
    expect("GET", "/ui/", 403)
else:
    expect("PATCH", "/", 405, "method")
    expect("POST", "/users/register", 415, "media_type")
    expect("GET", "/metrics", 403, "private_path")
    expect("GET", "/internal/session", 403, "private_path")
    html = expect("GET", "/ui/", 200)
    assert b"/ui/styles.css" in html and b"/ui/app.js" in html
    assert b".welcome" in expect("GET", "/ui/styles.css", 200)
    assert b"setAccess" in expect("GET", "/ui/app.js", 200)
    assert expect("GET", "/ui", 200) == html
    expect("GET", "/ui/stub_status", 404)
    expect("GET", "/", 200)
    expect("GET", "/", 429, "rate_limit")
    if "--expiry" in sys.argv:
        time.sleep(61)
        expect("GET", "/", 200)
