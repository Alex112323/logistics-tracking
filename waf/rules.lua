-- Один процесс nginx. Между чтением и сохранением окна нет ожидания ввода-вывода.
-- Для текущего IP оставляем только запросы за последние 60 секунд.
local windows = ngx.shared.windows
-- системная переменная
local key = ngx.var.binary_remote_addr
local now = ngx.now()
local times = {}
for value in (windows:get(key) or ""):gmatch("[^,]+") do
    if tonumber(value) > now - 60 then
        -- аналог times.append(value)
        times[#times+1] = value
    end
end

local function reject(code, rule)
    ngx.var.rule = rule
    ngx.header["X-WAF-Rule"] = rule
    return ngx.exit(code)
end

-- Если лимит исчерпан, сообщаем, когда самая старая отметка выйдет из окна.
if #times >= 10 then
    ngx.header["Retry-After"] = math.max(1, math.ceil(times[1] + 60 - now))
    return reject(429, "rate_limit")
end
-- точность до миллисекунд
times[#times+1] = string.format("%.3f", now)

-- сохраняем обновленный список времени запросов в общую память на 61 секунду
if not windows:safe_set(key, table.concat(times, ","), 61) then
    return reject(503, "window_capacity")
end

-- Сначала учитываем попытку в лимите, затем проверяем сам запрос.
local method = ngx.req.get_method()
local allowed = {GET=true, HEAD=true, POST=true, PUT=true, DELETE=true}
local mark_read = method == "PATCH" and ngx.var.uri:match("^/notifications/%d+/read$")
if not allowed[method] and not mark_read then
    return reject(405, "method")
end
if method == "POST" or method == "PUT" then
    local login = ngx.var.uri == "/token" or ngx.var.uri == "/auth/token"
    local expected = login and "application/x-www-form-urlencoded" or "application/json"
    local mime = (ngx.var.content_type or ""):lower():match("^[^;%s]+")
    -- Если тело пустое, вообще не добавляют заголовок Content-Type (поэтому переменная mime становится nil)
    if mime ~= expected and not (ngx.var.uri:find("^/admin/approve/") and ngx.var.content_length == "0") then
        return reject(415, "media_type")
    end
end
if ngx.var.uri:find("^/internal") or ngx.var.uri:find("^/metrics") or ngx.var.uri:find("/%.") then
    return reject(403, "private_path")
end
