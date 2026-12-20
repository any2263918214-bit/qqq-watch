"""飞书自定义机器人推送。"""
import json
import urllib.request


def send_feishu(webhook: str, title: str, lines, template: str = "blue", timeout: int = 10) -> bool:
    """发送飞书卡片消息。template: blue / green / red / orange / grey。"""
    if not webhook:
        print("FEISHU_WEBHOOK not set, skip notify")
        return False
    body = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {"template": template,
                       "title": {"tag": "plain_text", "content": title}},
            "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}}],
        },
    }
    req = urllib.request.Request(
        webhook,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") or "{}"
        res = json.loads(raw)
        ok = res.get("code", res.get("StatusCode", 0)) == 0
        if not ok:
            print("feishu error:", res)
        return ok
    except Exception as e:  # noqa: BLE001
        print("feishu send failed:", e)
        return False
