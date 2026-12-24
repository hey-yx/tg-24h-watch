#!/usr/bin/env python3
"""通知渠道：支持办公协作、移动端推送与通用/邮件等 13 种渠道（仅用 Python 标准库）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import re
import secrets
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage

import watch


class NotifyError(Exception):
    pass


CATEGORY_META = [
    {"id": "workplace", "label": "办公协作"},
    {"id": "mobile", "label": "个人与移动端"},
    {"id": "general", "label": "开发与邮件"},
]


CHANNEL_TYPES: dict[str, dict] = {
    "wecom_app": {
        "label": "企业微信应用消息",
        "category": "workplace",
        "description": "用企业自建应用的 CorpID 和 Secret 发消息给成员。",
        "fields": [
            {"key": "corp_id", "label": "企业 ID (CorpID)", "kind": "text", "required": True, "placeholder": "ww 开头的一串字符", "hint": ""},
            {"key": "corp_secret", "label": "应用 Secret", "kind": "password", "required": True, "placeholder": "", "hint": ""},
            {"key": "agent_id", "label": "应用 AgentId", "kind": "text", "required": True, "placeholder": "例如 1000002", "hint": ""},
            {"key": "to_user", "label": "接收人", "kind": "text", "required": True, "placeholder": "成员的 UserID，多个用逗号分隔", "hint": "填企业通讯录里的账号，不是手机号。"},
            {"key": "base_url", "label": "接口地址（可选）", "kind": "text", "required": False, "placeholder": "默认 https://qyapi.weixin.qq.com", "hint": "只有走自建中转时才填。"},
            {"key": "relay_key", "label": "中转密钥（可选）", "kind": "password", "required": False, "placeholder": "", "hint": "自建中转要求带 X-Relay-Key 时填写。"},
        ],
    },
    "wecom_bot": {
        "label": "企业微信群机器人",
        "category": "workplace",
        "description": "在企业微信群里添加机器人，把 Webhook 地址贴到这里。",
        "fields": [
            {"key": "webhook_url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...", "hint": "群聊右上角 → 添加群机器人，复制 Webhook 地址。"},
        ],
    },
    "feishu_bot": {
        "label": "飞书机器人",
        "category": "workplace",
        "description": "在飞书群里添加自定义机器人，支持可选的签名校验。",
        "fields": [
            {"key": "webhook_url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://open.feishu.cn/open-apis/bot/v2/hook/...", "hint": ""},
            {"key": "secret", "label": "签名密钥（可选）", "kind": "password", "required": False, "placeholder": "", "hint": "机器人开启了签名校验时填写。"},
        ],
    },
    "dingtalk_bot": {
        "label": "钉钉机器人",
        "category": "workplace",
        "description": "在钉钉群里添加自定义机器人，支持可选的加签。",
        "fields": [
            {"key": "webhook_url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://oapi.dingtalk.com/robot/send?access_token=...", "hint": ""},
            {"key": "secret", "label": "加签密钥（可选）", "kind": "password", "required": False, "placeholder": "", "hint": "机器人安全设置选了加签时填写，SEC 开头的字符串。"},
        ],
    },
    "slack_bot": {
        "label": "Slack Webhook",
        "category": "workplace",
        "description": "通过 Slack Incoming Webhook 发送到指定频道。",
        "fields": [
            {"key": "webhook_url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://hooks.slack.com/services/T000/B000/XXXX", "hint": "在 Slack App 的 Incoming Webhooks 页面生成。"},
        ],
    },
    "telegram_bot": {
        "label": "Telegram Bot",
        "category": "mobile",
        "description": "用 @BotFather 申请的 Bot Token 推送到你的私聊或指定频道。",
        "fields": [
            {"key": "bot_token", "label": "Bot Token", "kind": "password", "required": True, "placeholder": "123456789:AAH...", "hint": "在 @BotFather 创建机器人获取。"},
            {"key": "chat_id", "label": "接收 Chat ID", "kind": "text", "required": True, "placeholder": "你的用户 ID 或 -100 开头的群/频道 ID", "hint": "需先向机器人发送 /start，可用 @userinfobot 查自己的 ID。"},
            {"key": "api_base", "label": "API 反代地址（可选）", "kind": "text", "required": False, "placeholder": "默认 https://api.telegram.org", "hint": "本机无法直连 api.telegram.org 时填反代地址。"},
        ],
    },
    "bark": {
        "label": "Bark (iOS)",
        "category": "mobile",
        "description": "向 iPhone / iPad 的 Bark App 发送实时弹窗推送。",
        "fields": [
            {"key": "device_key", "label": "Device Key", "kind": "password", "required": True, "placeholder": "Bark App 首页的推送 Key", "hint": ""},
            {"key": "server_url", "label": "服务器地址（可选）", "kind": "text", "required": False, "placeholder": "默认 https://api.day.app", "hint": "自建 Bark 服务端时填写。"},
            {"key": "group", "label": "推送分组（可选）", "kind": "text", "required": False, "placeholder": "tg-24h-watch", "hint": "用于在 Bark 通知中心归类消息。"},
        ],
    },
    "serverchan": {
        "label": "Server酱 (微信)",
        "category": "mobile",
        "description": "通过 Server酱 Turbo / 3 将提醒推送到微信服务号。",
        "fields": [
            {"key": "send_key", "label": "SendKey", "kind": "password", "required": True, "placeholder": "SCT 开头或 sctp 开头的密钥", "hint": "在 sct.ftqq.com 获取 SendKey。"},
        ],
    },
    "pushplus": {
        "label": "PushPlus",
        "category": "mobile",
        "description": "通过 PushPlus 推送到微信、邮件或群组订阅。",
        "fields": [
            {"key": "token", "label": "Token", "kind": "password", "required": True, "placeholder": "在 pushplus.plus 获取的 Token", "hint": ""},
            {"key": "topic", "label": "群组编码（可选）", "kind": "text", "required": False, "placeholder": "留空仅推给自己", "hint": "需要群发时填写群组编码。"},
        ],
    },
    "ntfy": {
        "label": "ntfy",
        "category": "mobile",
        "description": "向 ntfy.sh 或自建 ntfy 主题发送推送，支持桌面与手机端。",
        "fields": [
            {"key": "topic_url", "label": "Topic 地址", "kind": "text", "required": True, "placeholder": "https://ntfy.sh/your-secret-topic", "hint": "完整的订阅主题 URL，建议主题名带随机字符。"},
            {"key": "token", "label": "Access Token（可选）", "kind": "password", "required": False, "placeholder": "tk_...", "hint": "私有主题需要鉴权时填写。"},
        ],
    },
    "discord_bot": {
        "label": "Discord Webhook",
        "category": "general",
        "description": "向 Discord 频道的 Webhook 地址发送消息。",
        "fields": [
            {"key": "webhook_url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://discord.com/api/webhooks/...", "hint": "频道设置 → 整合 → Webhook 复制链接。"},
        ],
    },
    "email_smtp": {
        "label": "邮件通知 (SMTP)",
        "category": "general",
        "description": "使用 QQ 邮箱、163、Gmail 或自建 SMTP 发送邮件提醒。",
        "fields": [
            {"key": "host", "label": "SMTP 服务器", "kind": "text", "required": True, "placeholder": "如 smtp.qq.com 或 smtp.gmail.com", "hint": ""},
            {"key": "port", "label": "端口", "kind": "text", "required": True, "placeholder": "465 (SSL) 或 587 (STARTTLS)", "hint": "465 默认走 SSL，587 走 STARTTLS。"},
            {"key": "username", "label": "发件账号", "kind": "text", "required": True, "placeholder": "you@example.com", "hint": ""},
            {"key": "password", "label": "邮箱授权码 / 密码", "kind": "password", "required": True, "placeholder": "", "hint": "QQ/163 邮箱请填 SMTP 授权码，不是登录密码。"},
            {"key": "to_email", "label": "收件邮箱", "kind": "text", "required": True, "placeholder": "多个收件人用逗号分隔", "hint": ""},
        ],
    },
    "webhook": {
        "label": "通用 Webhook",
        "category": "general",
        "description": "向任意地址发送 JSON，包含 source、kind、title、text、content 和 timestamp。",
        "fields": [
            {"key": "url", "label": "Webhook 地址", "kind": "password", "required": True, "placeholder": "https://example.com/hook", "hint": ""},
            {"key": "bearer_token", "label": "Bearer Token（可选）", "kind": "password", "required": False, "placeholder": "", "hint": "填写后会附加 Authorization: Bearer <token> 请求头。"},
        ],
    },
}

LIMITS = {
    "wecom_app": 1900,
    "wecom_bot": 3900,
    "feishu_bot": 8000,
    "dingtalk_bot": 8000,
    "slack_bot": 3800,
    "telegram_bot": 3900,
    "bark": 3500,
    "serverchan": 16000,
    "pushplus": 16000,
    "ntfy": 3800,
    "discord_bot": 1900,
    "email_smtp": 32000,
    "webhook": 8000,
}

_TOKEN_CACHE: dict[tuple, tuple[str, float]] = {}
_TOKEN_LOCK = threading.Lock()


def type_meta() -> list[dict]:
    return [
        {
            "type": key,
            "label": val["label"],
            "category": val["category"],
            "description": val["description"],
            "fields": val["fields"],
        }
        for key, val in CHANNEL_TYPES.items()
    ]


def category_meta() -> list[dict]:
    return list(CATEGORY_META)


def fields_for(ch_type: str) -> list[dict]:
    meta = CHANNEL_TYPES.get(ch_type)
    return list(meta["fields"]) if meta else []


def merge_config(ch_type: str, incoming, existing=None) -> dict:
    inc = incoming if isinstance(incoming, dict) else {}
    ex = existing if isinstance(existing, dict) else {}
    out: dict[str, str] = {}
    for field in fields_for(ch_type):
        key = field["key"]
        if key in inc:
            value = inc.get(key)
        else:
            value = ex.get(key, "")
        value = str(value if value is not None else "").strip()
        if field["kind"] == "password" and not value and existing:
            value = str(ex.get(key) or "")
        out[key] = value
    return out


def validate_config(ch_type: str, cfg: dict) -> str:
    if ch_type not in CHANNEL_TYPES:
        return "不支持的通知渠道类型"
    for field in fields_for(ch_type):
        value = str(cfg.get(field["key"]) or "").strip()
        if field["required"] and not value:
            return f"请填写{field['label']}"
        if field["key"] in ("webhook_url", "url", "base_url", "api_base", "server_url", "topic_url") and value and not value.startswith(("http://", "https://")):
            return f"{field['label']}需要以 http:// 或 https:// 开头"
    if ch_type == "wecom_app":
        agent = str(cfg.get("agent_id") or "").strip()
        if not agent.isdigit():
            return "应用 AgentId 需要是数字"
    if ch_type == "email_smtp":
        port = str(cfg.get("port") or "").strip()
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            return "SMTP 端口必须是 1 到 65535 之间的数字"
    return ""


def channel_detail(ch: dict) -> str:
    ch_type = str(ch.get("type") or "")
    cfg = ch.get("config") or {}
    if ch_type == "wecom_app":
        to_user = str(cfg.get("to_user") or "").strip()
        base = str(cfg.get("base_url") or "").strip()
        extra = "自建中转" if base and "qyapi.weixin.qq.com" not in base else ""
        parts = [f"接收人 {to_user}" if to_user else "未填接收人"]
        if extra:
            parts.append(extra)
        return " · ".join(parts)
    if ch_type == "telegram_bot":
        cid = str(cfg.get("chat_id") or "").strip()
        return f"Chat {cid}" if cid else "未填 Chat ID"
    if ch_type == "bark":
        grp = str(cfg.get("group") or "").strip()
        return f"分组 {grp}" if grp else "默认分组"
    if ch_type == "ntfy":
        topic = str(cfg.get("topic_url") or "").strip()
        return topic.rsplit("/", 1)[-1] if "/" in topic else "已配置主题"
    if ch_type == "email_smtp":
        to_email = str(cfg.get("to_email") or "").strip()
        return f"发至 {to_email}" if to_email else "SMTP 已配置"
    if ch_type in ("wecom_bot", "feishu_bot", "dingtalk_bot", "slack_bot", "discord_bot", "webhook"):
        return "Webhook 已保存"
    return "密钥已保存"


def public_channel(ch: dict) -> dict:
    ch_type = str(ch.get("type") or "")
    raw = ch.get("config") or {}
    cfg = {field["key"]: str(raw.get(field["key"]) or "") for field in fields_for(ch_type)}
    secrets_set = []
    for field in fields_for(ch_type):
        if field["kind"] == "password":
            if cfg.get(field["key"]):
                secrets_set.append(field["key"])
            cfg[field["key"]] = ""
    meta = CHANNEL_TYPES.get(ch_type) or {}
    return {
        "id": str(ch.get("id") or ""),
        "type": ch_type,
        "type_label": meta.get("label") or ch_type,
        "category": meta.get("category") or "general",
        "name": str(ch.get("name") or meta.get("label") or "通知渠道"),
        "enabled": bool(ch.get("enabled", True)),
        "config": cfg,
        "secrets_set": secrets_set,
        "detail": channel_detail(ch),
    }


def new_id() -> str:
    return "ch_" + secrets.token_hex(4)


def _split_text(text: str, max_bytes: int) -> list[str]:
    raw = str(text or "")
    if len(raw.encode("utf-8")) <= max_bytes:
        return [raw] if raw else []
    chunks: list[str] = []
    cur = ""
    for line in raw.splitlines(keepends=True):
        if len((cur + line).encode("utf-8")) <= max_bytes:
            cur += line
            continue
        if cur:
            chunks.append(cur.rstrip("\n"))
            cur = ""
        while len(line.encode("utf-8")) > max_bytes:
            acc = ""
            for ch in line:
                if len((acc + ch).encode("utf-8")) > max_bytes:
                    break
                acc += ch
            if not acc:
                break
            chunks.append(acc)
            line = line[len(acc):]
        cur = line
    if cur.strip():
        chunks.append(cur.rstrip("\n"))
    return chunks


def _request_raw(
    url: str,
    data: bytes | None = None,
    headers: dict | None = None,
    timeout: int = 15,
    method: str | None = None,
    retries: int = 3,
) -> tuple[int, str]:
    hdrs = dict(headers or {})
    req_method = method or ("POST" if data is not None else "GET")
    last_err: NotifyError | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=req_method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            detail = body.strip()[:200]
            err = NotifyError(f"接口返回 HTTP {e.code}" + (f"：{detail}" if detail else ""))
            # 仅对 429 与 5xx 瞬态错误重试
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                last_err = err
                time.sleep(1.0 * (2 ** attempt))
                continue
            raise err from None
        except urllib.error.URLError as e:
            last_err = NotifyError(f"连接失败：{e.reason}")
        except TimeoutError:
            last_err = NotifyError("请求超时")
        except Exception as e:  # noqa: BLE001
            # RemoteDisconnected / ConnectionResetError / SSLError 等网络瞬态异常均重试
            last_err = NotifyError(f"请求失败：{type(e).__name__}")
        if attempt + 1 < attempts:
            time.sleep(1.0 * (2 ** attempt))
    assert last_err is not None
    raise last_err from None


def _request_json(url: str, payload: dict | None = None, headers: dict | None = None, timeout: int = 15) -> dict:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    _, body = _request_raw(url, data=data, headers=hdrs, timeout=timeout)
    if not body.strip():
        return {"ok": True}
    try:
        out = json.loads(body)
    except Exception:
        raise NotifyError("接口返回的不是 JSON") from None
    if not isinstance(out, dict):
        raise NotifyError("接口返回格式不对")
    return out


def _wecom_token(cfg: dict, base: str, headers: dict) -> str:
    corp_id = str(cfg.get("corp_id") or "").strip()
    secret = str(cfg.get("corp_secret") or "").strip()
    cache_key = (base, corp_id, hashlib.sha256(secret.encode("utf-8")).hexdigest()[:16])
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE.get(cache_key)
        if cached and cached[1] > time.time() + 60:
            return cached[0]
    qs = urllib.parse.urlencode({"corpid": corp_id, "corpsecret": secret})
    data = _request_json(f"{base}/cgi-bin/gettoken?{qs}", headers=headers)
    if data.get("errcode") != 0:
        raise NotifyError(f"获取企业微信 token 失败：{data.get('errcode')} {data.get('errmsg') or ''}".strip())
    token = str(data.get("access_token") or "")
    if not token:
        raise NotifyError("企业微信没有返回 access_token")
    expires = int(data.get("expires_in") or 7200)
    with _TOKEN_LOCK:
        _TOKEN_CACHE[cache_key] = (token, time.time() + expires)
    return token


def _drop_wecom_token(cfg: dict, base: str) -> None:
    secret = str(cfg.get("corp_secret") or "").strip()
    cache_key = (base, str(cfg.get("corp_id") or "").strip(), hashlib.sha256(secret.encode("utf-8")).hexdigest()[:16])
    with _TOKEN_LOCK:
        _TOKEN_CACHE.pop(cache_key, None)


def _send_wecom_app(cfg: dict, content: str) -> None:
    base = str(cfg.get("base_url") or "https://qyapi.weixin.qq.com").strip().rstrip("/")
    headers: dict[str, str] = {}
    relay_key = str(cfg.get("relay_key") or "").strip()
    if relay_key:
        headers["X-Relay-Key"] = relay_key
    to_user = str(cfg.get("to_user") or "").strip()
    payload = {
        "touser": to_user.split(":", 1)[-1],
        "msgtype": "text",
        "agentid": int(str(cfg.get("agent_id") or "0")),
        "text": {"content": content},
        "safe": 0,
    }
    for attempt in range(2):
        token = _wecom_token(cfg, base, headers)
        url = f"{base}/cgi-bin/message/send?access_token={urllib.parse.quote(token)}"
        data = _request_json(url, payload, headers)
        errcode = data.get("errcode")
        if errcode in (40001, 42001) and attempt == 0:
            _drop_wecom_token(cfg, base)
            continue
        if errcode != 0:
            raise NotifyError(f"企业微信返回错误 {errcode}：{data.get('errmsg') or ''}".strip())
        return
    raise NotifyError("企业微信发送失败")


def _send_wecom_bot(cfg: dict, content: str) -> None:
    url = str(cfg.get("webhook_url") or "").strip()
    data = _request_json(url, {"msgtype": "text", "text": {"content": content}})
    if data.get("errcode") != 0:
        raise NotifyError(f"企业微信机器人返回错误 {data.get('errcode')}：{data.get('errmsg') or ''}".strip())


def _feishu_sign(secret: str) -> dict:
    ts = str(int(time.time()))
    string_to_sign = f"{ts}\n{secret}"
    digest = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return {"timestamp": ts, "sign": base64.b64encode(digest).decode("utf-8")}


def _send_feishu_bot(cfg: dict, content: str) -> None:
    url = str(cfg.get("webhook_url") or "").strip()
    payload: dict = {"msg_type": "text", "content": {"text": content}}
    secret = str(cfg.get("secret") or "").strip()
    if secret:
        payload.update(_feishu_sign(secret))
    data = _request_json(url, payload)
    code = data.get("code", data.get("StatusCode", 0))
    if code not in (0, None):
        raise NotifyError(f"飞书机器人返回错误 {code}：{data.get('msg') or data.get('StatusMessage') or ''}".strip())


def _send_dingtalk_bot(cfg: dict, content: str) -> None:
    url = str(cfg.get("webhook_url") or "").strip()
    secret = str(cfg.get("secret") or "").strip()
    if secret:
        ts = str(int(time.time() * 1000))
        string_to_sign = f"{ts}\n{secret}"
        digest = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={ts}&sign={sign}"
    data = _request_json(url, {"msgtype": "text", "text": {"content": content}})
    if data.get("errcode") != 0:
        raise NotifyError(f"钉钉机器人返回错误 {data.get('errcode')}：{data.get('errmsg') or ''}".strip())


def _send_slack_bot(cfg: dict, content: str) -> None:
    url = str(cfg.get("webhook_url") or "").strip()
    _, body = _request_raw(
        url,
        data=json.dumps({"text": content}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if body.strip().lower() not in ("ok", ""):
        try:
            data = json.loads(body)
            if isinstance(data, dict) and data.get("ok") is False:
                raise NotifyError(f"Slack 返回失败：{data.get('error') or ''}")
        except json.JSONDecodeError:
            pass


def _tg_html_text(text: str) -> str:
    """将纯文本安全转为 Telegram HTML，并把 tg://user?id=... 转为可点击链接。"""
    escaped = html.escape(text, quote=False)
    return re.sub(
        r"(tg://user\?id=\d+)",
        r'<a href="\1">\1</a>',
        escaped,
    )


def _send_telegram_bot(cfg: dict, content: str) -> None:
    base = str(cfg.get("api_base") or "https://api.telegram.org").strip().rstrip("/")
    token = str(cfg.get("bot_token") or "").strip()
    chat_id = str(cfg.get("chat_id") or "").strip()
    url = f"{base}/bot{urllib.parse.quote(token)}/sendMessage"
    payload = {"chat_id": chat_id, "text": content, "disable_web_page_preview": True}
    if "tg://user?id=" in content:
        html_payload = {
            "chat_id": chat_id,
            "text": _tg_html_text(content),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            data = _request_json(url, html_payload)
            if data.get("ok"):
                return
        except NotifyError:
            pass
    data = _request_json(url, payload)
    if not data.get("ok"):
        raise NotifyError(f"Telegram Bot 返回错误：{data.get('description') or data.get('error_code') or ''}".strip())


def _send_bark(cfg: dict, content: str, title: str) -> None:
    server = str(cfg.get("server_url") or "https://api.day.app").strip().rstrip("/")
    key = str(cfg.get("device_key") or "").strip()
    payload: dict = {"title": title or "tg-24h-watch 提醒", "body": content}
    group = str(cfg.get("group") or "").strip()
    if group:
        payload["group"] = group
    data = _request_json(f"{server}/{urllib.parse.quote(key)}", payload)
    if data.get("code") not in (200, None):
        raise NotifyError(f"Bark 返回错误：{data.get('message') or data.get('code')}".strip())


def _send_serverchan(cfg: dict, content: str, title: str) -> None:
    key = str(cfg.get("send_key") or "").strip()
    if key.startswith("sctp"):
        m = key.split("t", 1)
        num = m[0][4:] if len(m) > 1 and m[0][4:].isdigit() else ""
        url = f"https://{num}.push.ft07.com/send/{urllib.parse.quote(key)}.send" if num else f"https://sctapi.ftqq.com/{urllib.parse.quote(key)}.send"
    else:
        url = f"https://sctapi.ftqq.com/{urllib.parse.quote(key)}.send"
    data = _request_json(url, {"title": title or "tg-24h-watch 提醒", "desp": content})
    code = data.get("code")
    if code not in (0, None):
        raise NotifyError(f"Server酱返回错误 {code}：{data.get('message') or ''}".strip())


def _send_pushplus(cfg: dict, content: str, title: str) -> None:
    payload: dict = {
        "token": str(cfg.get("token") or "").strip(),
        "title": title or "tg-24h-watch 提醒",
        "content": content,
        "template": "txt",
    }
    topic = str(cfg.get("topic") or "").strip()
    if topic:
        payload["topic"] = topic
    data = _request_json("https://www.pushplus.plus/send", payload)
    if data.get("code") != 200:
        raise NotifyError(f"PushPlus 返回错误 {data.get('code')}：{data.get('msg') or ''}".strip())


def _send_ntfy(cfg: dict, content: str, title: str) -> None:
    url = str(cfg.get("topic_url") or "").strip()
    headers = {"Title": (title or "tg-24h-watch").encode("utf-8").decode("latin-1", errors="ignore")}
    token = str(cfg.get("token") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    _request_raw(url, data=content.encode("utf-8"), headers=headers)


def _send_discord_bot(cfg: dict, content: str) -> None:
    url = str(cfg.get("webhook_url") or "").strip()
    _request_raw(
        url,
        data=json.dumps({"content": content}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )


def _send_email_smtp(cfg: dict, content: str, title: str) -> None:
    host = str(cfg.get("host") or "").strip()
    port = int(str(cfg.get("port") or "465").strip())
    username = str(cfg.get("username") or "").strip()
    password = str(cfg.get("password") or "").strip()
    recipients = [x.strip() for x in str(cfg.get("to_email") or "").split(",") if x.strip()]
    if not recipients:
        raise NotifyError("收件邮箱不能为空")
    msg = EmailMessage()
    msg["Subject"] = title or "tg-24h-watch 消息提醒"
    msg["From"] = username
    msg["To"] = ", ".join(recipients)
    msg.set_content(content)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ctx) as srv:
                srv.login(username, password)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as srv:
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.login(username, password)
                srv.send_message(msg)
    except Exception as e:  # noqa: BLE001
        raise NotifyError(f"邮件发送失败：{type(e).__name__}: {e}") from None


def _send_generic(cfg: dict, content: str, kind: str, title: str) -> None:
    url = str(cfg.get("url") or "").strip()
    headers = {}
    token = str(cfg.get("bearer_token") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = {
        "source": "tg-24h-watch",
        "kind": kind,
        "title": title,
        "text": content,
        "content": content,
        "timestamp": int(time.time()),
    }
    data = _request_json(url, payload, headers=headers)
    if isinstance(data, dict) and data.get("ok") is False:
        raise NotifyError(f"Webhook 返回失败：{data.get('error') or ''}".strip())


def send_message(channel: dict, text: str, kind: str = "alert", title: str = "") -> None:
    ch_type = str(channel.get("type") or "")
    cfg = channel.get("config") or {}
    err = validate_config(ch_type, cfg)
    if err:
        raise NotifyError(err)
    chunks = _split_text(text, LIMITS.get(ch_type, 4000))
    if not chunks:
        raise NotifyError("消息内容为空")
    for chunk in chunks:
        if ch_type == "wecom_app":
            _send_wecom_app(cfg, chunk)
        elif ch_type == "wecom_bot":
            _send_wecom_bot(cfg, chunk)
        elif ch_type == "feishu_bot":
            _send_feishu_bot(cfg, chunk)
        elif ch_type == "dingtalk_bot":
            _send_dingtalk_bot(cfg, chunk)
        elif ch_type == "slack_bot":
            _send_slack_bot(cfg, chunk)
        elif ch_type == "telegram_bot":
            _send_telegram_bot(cfg, chunk)
        elif ch_type == "bark":
            _send_bark(cfg, chunk, title)
        elif ch_type == "serverchan":
            _send_serverchan(cfg, chunk, title)
        elif ch_type == "pushplus":
            _send_pushplus(cfg, chunk, title)
        elif ch_type == "ntfy":
            _send_ntfy(cfg, chunk, title)
        elif ch_type == "discord_bot":
            _send_discord_bot(cfg, chunk)
        elif ch_type == "email_smtp":
            _send_email_smtp(cfg, chunk, title)
        elif ch_type == "webhook":
            _send_generic(cfg, chunk, kind, title)
        else:
            raise NotifyError("不支持的通知渠道类型")


def notify_all(cfg: dict, text: str, kind: str = "alert", title: str = "") -> list[dict]:
    out = []
    for channel in (cfg.get("notify") or {}).get("channels") or []:
        if not channel.get("enabled", True):
            continue
        try:
            send_message(channel, text, kind=kind, title=title)
            out.append({"id": channel.get("id", ""), "name": channel.get("name", ""), "ok": True, "error": ""})
        except Exception as e:  # noqa: BLE001
            out.append({"id": channel.get("id", ""), "name": channel.get("name", ""), "ok": False, "error": str(e)})
    return out


TEMPLATE_PRESETS: list[dict] = [
    {
        "id": "detail",
        "label": "标准详情",
        "description": "字段分行、结构清晰，适合全渠道阅读。",
    },
    {
        "id": "compact",
        "label": "精简紧凑",
        "description": "每条两行，信息密度高，适合手机锁屏 / Bark。",
    },
    {
        "id": "emoji",
        "label": "醒目图标",
        "description": "带轻图标分隔，适合 Telegram / 飞书 / 钉钉。",
    },
    {
        "id": "custom",
        "label": "自定义模板",
        "description": "自由编排抬头和单条格式，支持占位符。",
    },
]

TEMPLATE_PRESET_IDS = {p["id"] for p in TEMPLATE_PRESETS}

TEMPLATE_VARS: list[dict] = [
    {"key": "{index}", "label": "序号"},
    {"key": "{level}", "label": "强 / 弱"},
    {"key": "{level_tag}", "label": "强意向 / 弱意向"},
    {"key": "{time}", "label": "时间"},
    {"key": "{chat}", "label": "群组名"},
    {"key": "{sender}", "label": "发送人组合"},
    {"key": "{sender_name}", "label": "昵称"},
    {"key": "{sender_username}", "label": "@用户名"},
    {"key": "{sender_id}", "label": "用户 ID"},
    {"key": "{text}", "label": "消息正文"},
    {"key": "{link}", "label": "原消息链接"},
    {"key": "{dm_link}", "label": "私聊链接"},
    {"key": "{pattern}", "label": "命中规则"},
]

DEFAULT_CUSTOM_HEADER = "群消息命中 · {count} 条{summary}"
DEFAULT_CUSTOM_ITEM = (
    "[{level}] {time} · {chat}\n"
    "用户：{sender}\n"
    "内容：{text}\n"
    "原消息：{link}\n"
    "去私聊：{dm_link}"
)


def template_meta() -> dict:
    return {
        "presets": list(TEMPLATE_PRESETS),
        "vars": list(TEMPLATE_VARS),
        "default_custom_header": DEFAULT_CUSTOM_HEADER,
        "default_custom_item": DEFAULT_CUSTOM_ITEM,
    }


def normalize_template(raw) -> dict:
    tpl = raw if isinstance(raw, dict) else {}
    preset = str(tpl.get("preset") or "detail").strip()
    if preset not in TEMPLATE_PRESET_IDS:
        preset = "detail"
    custom_header = str(tpl.get("custom_header") if tpl.get("custom_header") is not None else DEFAULT_CUSTOM_HEADER)
    custom_item = str(tpl.get("custom_item") if tpl.get("custom_item") is not None else DEFAULT_CUSTOM_ITEM)
    if len(custom_header) > 300:
        custom_header = custom_header[:300]
    if len(custom_item) > 2000:
        custom_item = custom_item[:2000]
    return {
        "preset": preset,
        "custom_header": custom_header,
        "custom_item": custom_item,
    }


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _safe_render(tpl: str, mapping: dict) -> str:
    return str(tpl or "").format_map(_SafeDict(mapping))


def sample_candidates() -> list[dict]:
    now = int(time.time())
    return [
        {
            "level": "strong",
            "date": now - 180,
            "msg_id": 123,
            "chat_title": "某交流群",
            "sender_name": "张三",
            "sender_username": "zhangsan",
            "sender_id": 123456789,
            "text": "有人出 xx 吗？我急需一个",
            "link": "https://t.me/example_group/123",
            "pattern": "求购/出",
        },
        {
            "level": "weak",
            "date": now - 60,
            "msg_id": 456,
            "chat_title": "另一个群",
            "sender_name": "李四",
            "sender_username": "",
            "sender_id": 987654321,
            "text": "请问哪里有 xx 渠道？",
            "link": "https://t.me/another_group/456",
            "pattern": "哪里有",
        },
    ]


def _fmt_sender(name: str, username: str, sender_id: int | str = 0) -> str:
    parts = []
    clean_name = str(name or "").strip()
    clean_user = str(username or "").strip().lstrip("@")
    if clean_name:
        parts.append(clean_name)
    if clean_user:
        parts.append(f"@{clean_user}")
    if sender_id:
        parts.append(f"ID {sender_id}")
    return " · ".join(parts)


def format_alert(candidates: list[dict], max_text: int = 400, template: dict | None = None) -> str:
    tpl = normalize_template(template)
    preset = tpl["preset"]
    ordered = sorted(candidates, key=lambda c: (c.get("date") or 0, c.get("msg_id") or 0))
    strong = sum(1 for c in ordered if c.get("level") == "strong")
    weak = len(ordered) - strong
    stat_parts = []
    if strong:
        stat_parts.append(f"强 {strong}")
    if weak:
        stat_parts.append(f"弱 {weak}")
    summary = f"（{' / '.join(stat_parts)}）" if stat_parts else ""
    sep = "────────────"
    multi = len(ordered) > 1

    if preset == "compact":
        lines = [f"群消息命中 · {len(ordered)} 条{summary}"]
        for i, c in enumerate(ordered, 1):
            lvl = "强" if c.get("level") == "strong" else "弱"
            ts_raw = int(c.get("date") or time.time())
            dt = datetime.fromtimestamp(ts_raw, watch.CST)
            now_dt = datetime.now(watch.CST)
            ts = dt.strftime("%H:%M") if dt.date() == now_dt.date() else dt.strftime("%m-%d %H:%M")
            chat_title = str(c.get("chat_title") or "").strip()
            username = str(c.get("sender_username") or "").strip().lstrip("@")
            meta = " · ".join(x for x in [chat_title, ts] if x)
            body = watch.one_line(str(c.get("text") or ""))[:max_text] or "（无文本）"
            link = str(c.get("link") or "").strip()
            prefix = f"{i}. " if multi else ""
            lines.append("")
            lines.append(f"{prefix}[{lvl}] {meta}")
            lines.append(body)
            if link:
                lines.append(f"原消息：{link}")
            if username:
                lines.append(f"私聊：https://t.me/{username}")
        return "\n".join(lines)

    if preset == "custom":
        header_tpl = tpl["custom_header"].strip()
        item_tpl = tpl["custom_item"].strip() or DEFAULT_CUSTOM_ITEM
        lines = []
        if header_tpl:
            lines.append(_safe_render(header_tpl, {
                "count": len(ordered),
                "strong": strong,
                "weak": weak,
                "summary": summary,
            }))
            lines.append(sep)
        for i, c in enumerate(ordered, 1):
            if i > 1:
                lines.append("")
                lines.append(sep)
            is_strong = c.get("level") == "strong"
            username = str(c.get("sender_username") or "").strip().lstrip("@")
            sender_id = c.get("sender_id") or 0
            dm_link = f"https://t.me/{username}" if username else (f"tg://user?id={sender_id}" if sender_id else "")
            rendered = _safe_render(item_tpl, {
                "index": i,
                "level": "强" if is_strong else "弱",
                "level_tag": "强意向" if is_strong else "弱意向",
                "time": watch.fmt_time(int(c.get("date") or time.time())),
                "chat": str(c.get("chat_title") or "").strip(),
                "sender": _fmt_sender(c.get("sender_name") or "", username, sender_id),
                "sender_name": str(c.get("sender_name") or "").strip(),
                "sender_username": f"@{username}" if username else "",
                "sender_id": str(sender_id) if sender_id else "",
                "text": watch.one_line(str(c.get("text") or ""))[:max_text] or "（无文本）",
                "link": str(c.get("link") or "").strip(),
                "dm_link": dm_link,
                "pattern": str(c.get("pattern") or "").strip(),
            })
            # 去掉因占位符为空而产生的纯标签空行
            if lines:
                lines.append("")
            lines.append(rendered)
        return "\n".join(lines).strip()

    if preset == "emoji":
        lines = [f"🔔 群消息命中 · {len(ordered)} 条{summary}", sep]
        for i, c in enumerate(ordered, 1):
            if i > 1:
                lines.append("")
                lines.append(sep)
            is_strong = c.get("level") == "strong"
            lvl_icon = "🔥" if is_strong else "👀"
            lvl = "强意向" if is_strong else "弱意向"
            prefix = f"#{i} " if multi else ""
            ts = watch.fmt_time(int(c.get("date") or time.time()))
            lines.append("")
            lines.append(f"{prefix}{lvl_icon} {lvl} · {ts}")
            chat_title = str(c.get("chat_title") or "").strip()
            if chat_title:
                lines.append(f"👥 {chat_title}")
            sender = _fmt_sender(c.get("sender_name") or "", c.get("sender_username") or "", c.get("sender_id") or 0)
            if sender:
                lines.append(f"👤 {sender}")
            body = watch.one_line(str(c.get("text") or ""))[:max_text]
            lines.append(f"💬 {body}" if body else "💬 （无文本）")
            if c.get("link"):
                lines.append(f"🔗 {c['link']}")
            username = str(c.get("sender_username") or "").strip().lstrip("@")
            if username:
                lines.append(f"✉️ https://t.me/{username}")
            elif c.get("sender_id"):
                lines.append(f"✉️ tg://user?id={c['sender_id']}")
        return "\n".join(lines)

    # 默认 detail：标准详情
    lines = [f"群消息命中 · {len(ordered)} 条{summary}", sep]
    for i, c in enumerate(ordered, 1):
        if i > 1:
            lines.append("")
            lines.append(sep)
        lvl = "强意向" if c.get("level") == "strong" else "弱意向"
        prefix = f"#{i} " if multi else ""
        ts = watch.fmt_time(int(c.get("date") or time.time()))
        lines.append("")
        lines.append(f"{prefix}【{lvl}】{ts}")
        chat_title = str(c.get("chat_title") or "").strip()
        if chat_title:
            lines.append(f"群组：{chat_title}")
        sender = _fmt_sender(c.get("sender_name") or "", c.get("sender_username") or "", c.get("sender_id") or 0)
        if sender:
            lines.append(f"用户：{sender}")
        body = watch.one_line(str(c.get("text") or ""))[:max_text]
        lines.append(f"内容：\n> {body}" if body else "内容：（无文本）")
        if c.get("link"):
            lines.append(f"原消息：{c['link']}")
        username = str(c.get("sender_username") or "").strip().lstrip("@")
        if username:
            lines.append(f"去私聊：https://t.me/{username}")
        elif c.get("sender_id"):
            lines.append(f"去私聊：tg://user?id={c['sender_id']}")
    return "\n".join(lines)


def test_message() -> str:
    now = datetime.now(watch.CST).strftime("%Y-%m-%d %H:%M:%S")
    return (
        "tg-24h-watch 通知测试\n"
        "────────────\n"
        f"发送时间：{now}\n"
        "状态：渠道连接正常，后续命中消息将按此渠道推送。"
    )
