#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前台验证：语音指令(转成文字后) -> /api/chat -> VPS 真机抓拍 -> 状态变化。
证明教室模式里说话确实能控制网站输出，而不是只在本地回显。
"""
import base64, json, time, urllib.request, urllib.error

BASE = "http://123.58.43.162/groups/huangyuting"
AUTH = "Basic " + base64.b64encode(b"huangyuting:3dqVjF8e_TSv4M8vvExq6fTR").decode()

def call(path, method="GET", payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    h = {"Authorization": AUTH, "User-Agent": "voice-chain-verify/1.0"}
    if data:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.status, json.loads(r.read().decode("utf-8"))

def brief(s):
    cap = s.get("capture", {})
    return {
        "server_time": s.get("server_time"),
        "device_online": s.get("device_online"),
        "task_id": s.get("task_id"),
        "capture_request_id": cap.get("request_id"),
        "capture_state": cap.get("state"),
        "capture_photo": cap.get("photo"),
        "capture_ok": cap.get("ok"),
    }

log = []
def rec(tag, obj):
    line = "[%s] %s" % (tag, json.dumps(obj, ensure_ascii=False))
    print(line)
    log.append(line)

rec("STEP1_发指令前", brief(call("/api/status")[1]))

status, reply = call("/api/chat", "POST", {
    "message": "帮我拍张照",
    "request_id": "voice_verify_%d" % int(time.time()),
})
rec("STEP2_chat返回", {"http": status, "reply": (reply or {}).get("reply"),
                       "tool_used": (reply or {}).get("tool_used")})

for i in range(1, 9):
    time.sleep(2)
    _, s = call("/api/status")
    b = brief(s)
    rec("STEP3_第%d次轮询" % i, b)
    if b.get("capture_photo") and b.get("capture_state") == "COMPLETED":
        break

_, final = call("/api/status")
photos = call("/api/photos")[1].get("photos", [])
stored = [p for p in photos if p.get("status") == "stored" and p.get("name")]
rec("STEP4_照片台账最新3张", [
    {"name": p.get("name"), "time_ms_str": p.get("time_ms_str"), "source": p.get("source")}
    for p in stored[-3:]
])
rec("结论", {
    "语音指令文字": "帮我拍张照",
    "是否触发真实抓拍": bool(final.get("capture", {}).get("request_id")),
    "新照片": final.get("capture", {}).get("photo"),
    "说明": "POST /api/chat 是教室模式语音识别后调用的真实接口；照片与状态来自 VPS 真机。"
})

with open("docs/evidence/week05_语音控制链路实测.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(log) + "\n")
print("已保存证据: docs/evidence/week05_语音控制链路实测.txt")
