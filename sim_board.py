#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sim_board.py -- ESP32-S3 EYE 硬件模拟器（无板情况下生成真实访问记录）

每一轮循环完整复现板端协议（与 main/imu_web_demo.c 行为一致）：
    1) GET  api/device/poll          -- 取任务 + 心跳（服务端据此判定设备在线）
    2) POST api/trigger_capture      -- 模拟网页"立即抓拍"，生成成功率样本（可用 --no-trigger 关闭）
    3) GET  api/device/poll          -- 取回刚下发的 command（request_id / command_id）
    4) POST api/device/upload_photo  -- 上传一张本地合法 JPEG（> MIN_PHOTO_SIZE）并完成采集
    5) POST api/device/ack           -- 回报执行状态

默认地址就是 VPS 带前缀的 API：http://123.58.43.162/groups/huangyuting/api
本地调试可用： --base-url http://127.0.0.1:8000/api

仅用 Python 标准库，无需 requests / pip install。
运行结束后在控制台打印成功率与延迟统计；服务器端的 server/operation.log
可用 `python server/calc_metrics.py` 进一步生成第 16 周报告数据。
"""

import argparse
import base64
import glob
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

# Windows 控制台中文兼容
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

DEFAULT_BASE_URL = "http://123.58.43.162/groups/huangyuting/api"
# VPS 平台强制 HTTP Basic 认证，否则所有请求返回 401
BASIC_AUTH = "Basic " + base64.b64encode(
    b"huangyuting:3dqVjF8e_TSv4M8vvExq6fTR"
).decode()
MIN_PHOTO_SIZE = 500  # 与 server/app.py 的 MIN_PHOTO_SIZE 保持一致

# 内嵌的合法 JPEG（1583 字节，> 500B），当本地 photos/ 目录没有可用图片时兜底。
_FALLBACK_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEAAAAAAAD/2wBDAAoHCAkIBgoJCAkLCwoMDxkQDw4ODx8WFxIZJCAmJiQgIyIoLToxKCs2KyIjMkQzNjs9"
    "QEFAJzBHTEY/Szo/QD7/2wBDAQsLCw8NDx0QEB0+KSMpPj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+Pj4+"
    "Pj4+Pj4+Pj7/xAAfAAABBQEBAQEBAQAAAAAAAAAAAQIDBAUGBwgJCgv/xAC1EAACAQMDAgQDBQUEBAAAAX0BAgMABBEFEiExQQYT"
    "UWEHInEUMoGRoQgjQrHBFVLR8CQzYnKCCQoWFxgZGiUmJygpKjQ1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5"
    "eoOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4eLj5OXm5+jp6vHy8/T19vf4+fr/"
    "xAAfAQADAQEBAQEBAQEBAAAAAAAAAQIDBAUGBwgJCgv/xAC1EQACAQIEBAMEBwUEBAABAncAAQIDEQQFITEGEkFRB2FxEyIygQgU"
    "QpGhscEJIzNS8BVictEKFiQ04SXxFxgZGiYnKCkqNTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqCg4SFhoeI"
    "iYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2dri4+Tl5ufo6ery8/T19vf4+fr/wAARCAB4AKAD"
    "ASEAAhEBAxEB/9oADAMBAAIRAxEAPwBgjT+4n/fNSpEn9xfyq7FcqLKxJ/cX8qkESf3F/KlYnlQvlp/cX8qXyk/uL/3zSDkQeUn9"
    "xfypRGn/ADzT/vmlYnkQpij/ALi/980zyk/uL/3zQLkiJ5af3F/75qMxp/cT/vmlYXIhhiT+4v5VGY0/uL+VAuSJG0Sf3F/KmGNP"
    "+eaf980rIXs4kbRp/cT/AL5qJo0/uL+VTZE+ziRNEn9xfyqMxp/cX/vmiwuSJrLVhBXQdpYAp9SSLTsUhBtpcUhCUlAhuKYRQIja"
    "ojSJIzUbUgGGoyKQiPFRNSA1FqygroOkmWpMVIhdtOxSJHYpMUhCYpMUANNMNIkjIqIrSERkVGwoJGEVGRSAjNQvSA1EqwtdDOkm"
    "SpQKkQ8U/FIQYo20iQIpCKQETCm0iRjCojQIjaoiKRJEaTFAETCoHpCNJOtWVroOomWphUiJBThUiHU7FAhpWmEUhDMU0ikQRkVE"
    "aQiI1ERSER4p2ykSxGhqnMmKVxFtanVq6juLUdTrUEElPFIQ4U6gkKbSAjIqI1JJG1RmgkjIqI0iQFWYEVzUMlmxb6JLcITHHmsH"
    "U7FoJCrLgioTM0VhUyiu49Isx1OpqSSUU8VJI6nUCCm1IhpqM0iSM1C1AiJ6iqSRKfFIY2zSZLOk03xI1rAVkjEg7c4rA1vUzeXL"
    "Scc+lQuxn5FJanSu09EsJUoqCSQGpAaRI+lpEhSUhDTTDSERmojSERNUJpCGE1GWoERtJxVWV6kkvipkrrO0sLUoqCB9PpCHbsUu"
    "aRI7NJSAaajJpEjDURpCI2qFjQIhY1ExpCIZDVVzQI1FPNWUrpOolFSA1AiQGn5pCFpaQhc0bqBDSajNSSRk1GTSERMahY0CImNQ"
    "saQEDmqzmgk1xU8ZrpOonU1JUEgGqQNSAdmlzQSITTC2KkBN9IWoEMJqJjSJIWNRM1IRGTUDGgRA7VXc0gNiM1OprpOkkBqVTUkj"
    "qdSAM0u6kIXdTG5pCGdKaWpCGlqjZqRJCxqNjQBCzVCzUhFd2qBzSEWoLkpWlDOr11M6bFgNUgNSSPBpwapELmjNIQm6k3UAMZuK"
    "i31IhCajZqBEbNULNSEQsahY0EkDtVd2oAttH3XpTY5ChrqOs0re7zw1XFb0qCCQNTs1JIoal3UgGk03dSEMLUygBrNUZaggiZqh"
    "ZqkRGzVA7UAyu7VA5pCL8MnvUxi3jjrXSdRAcp1q1a3D9KbA0UkzT91ZkDt1JvpCDdSbqQhhNJmkIiZqjZqBELNUTPSJIWaoXahi"
    "IGaoGakB/9k="
)

BASE_URL = DEFAULT_BASE_URL
STATS = {
    "rounds": 0,
    "poll": {"n": 0, "ok": 0, "lat": []},
    "trigger": {"n": 0, "ok": 0, "lat": []},
    "upload": {"n": 0, "ok": 0, "lat": []},
    "ack": {"n": 0, "ok": 0, "lat": []},
}


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def now_ms():
    return int(time.time() * 1000)


def _record(kind, status, latency_ms):
    s = STATS[kind]
    s["n"] += 1
    if 200 <= status < 300:
        s["ok"] += 1
    s["lat"].append(latency_ms)


def _decode_body(raw):
    text = raw.decode("utf-8", "replace")
    try:
        return json.loads(text)
    except Exception:
        return {"_text": text[:200]}


def api_json(method, path, payload=None, timeout=15):
    """JSON 接口：返回 (status, dict, latency_ms)。网络异常返回 status=0。"""
    url = BASE_URL + path
    data = None
    headers = {"Authorization": BASIC_AUTH}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            body = _decode_body(resp.read())
    except urllib.error.HTTPError as e:
        status = e.code
        body = _decode_body(e.read())
    except Exception as e:
        status = 0
        body = {"error": str(e)}
    return status, body, (time.time() - t0) * 1000.0


def api_upload_photo(jpeg, trigger="sim_board", timeout=30):
    """multipart/form-data 上传 JPEG，字段与 ESP32 固件保持一致。"""
    boundary = "----SimBoardBoundary7f3a91"
    fields = {
        "trigger": trigger,
        "collected_at_ms": str(now_ms()),  # 板端采集时刻：让服务端能算真实延迟
    }
    parts = []
    for k, v in fields.items():
        parts.append(
            ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
             % (boundary, k, v)).encode("utf-8")
        )
    parts.append(
        ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"capture.jpg\"\r\n"
         "Content-Type: image/jpeg\r\n\r\n" % boundary).encode("utf-8")
    )
    parts.append(jpeg)
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)

    url = BASE_URL + "/device/upload_photo"
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Content-Type": "multipart/form-data; boundary=%s" % boundary,
            "Content-Length": str(len(body)),
            "Authorization": BASIC_AUTH,
        },
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            result = _decode_body(resp.read())
    except urllib.error.HTTPError as e:
        status = e.code
        result = _decode_body(e.read())
    except Exception as e:
        status = 0
        result = {"error": str(e)}
    return status, result, (time.time() - t0) * 1000.0


def pick_photo(explicit=None):
    """优先用显式指定 / photos 目录下的合法 JPEG；否则用内嵌兜底图。"""
    candidates = []
    if explicit:
        candidates.append(explicit)
    else:
        here = os.path.dirname(os.path.abspath(__file__))
        candidates.extend(sorted(glob.glob(os.path.join(here, "photos", "*.jpg"))))
        candidates.extend(sorted(glob.glob(os.path.join(here, "server", "photos", "*.jpg"))))

    for path in candidates:
        try:
            with open(path, "rb") as f:
                data = f.read()
            if len(data) >= MIN_PHOTO_SIZE and data[:2] == b"\xff\xd8":
                return data, path
        except OSError:
            continue

    data = base64.b64decode(_FALLBACK_JPEG_B64)
    if len(data) < MIN_PHOTO_SIZE or data[:2] != b"\xff\xd8":
        raise RuntimeError("内嵌兜底 JPEG 无效")
    return data, "<内嵌合法 JPEG fallback>"


def poll_once():
    status, body, lat = api_json("GET", "/device/poll")
    _record("poll", status, lat)
    task = None
    if 200 <= status < 300 and isinstance(body, dict) and body.get("has_task"):
        task = body.get("command") or {}
    return status, task, lat


def api_report_location(latitude, longitude, request_id=None, satellites=8):
    """模拟板端 GPS 模块上报一条定位观测（可选，仅 --location 时调用）。

    真实 ESP32-S3-EYE 没有 GPS 硬件，固件不调用此接口，所以线上默认是 no_fix。
    这个开关只用于演示/验证 W10「本次有位置解」分支：fix=true 且绑定同一个
    request_id，服务端才会把经纬度算作本次采集的位置，否则历史位置绝不顶替。
    """
    payload = {
        "fix": True,
        "latitude": float(latitude),
        "longitude": float(longitude),
        "satellites": int(satellites),
        "collected_at_ms": now_ms(),
    }
    if request_id:
        payload["request_id"] = request_id
    status, body, lat = api_json("POST", "/device/upload_location", payload)
    return status, body, lat


def print_summary():
    print("\n" + "=" * 62)
    print("  sim_board.py -- 模拟板端访问统计")
    print("=" * 62)
    for kind, label in (("poll", "GET  device/poll"),
                        ("trigger", "POST trigger_capture"),
                        ("upload", "POST upload_photo"),
                        ("ack", "POST device/ack")):
        s = STATS[kind]
        if not s["n"]:
            continue
        lat = s["lat"]
        print("  %-22s %3d 次 | HTTP 2xx %3d | 平均 %7.1f ms | 最快 %6.1f | 最慢 %7.1f"
              % (label, s["n"], s["ok"], sum(lat) / len(lat), min(lat), max(lat)))
    up = STATS["upload"]
    if up["n"]:
        print("  " + "-" * 58)
        print("  上传成功率         : %.1f%% (%d/%d)"
              % (up["ok"] / up["n"] * 100, up["ok"], up["n"]))
    all_lat = [x for s in STATS.values() if isinstance(s, dict) for x in s["lat"]]
    if all_lat:
        print("  全链路平均延迟     : %.1f ms" % (sum(all_lat) / len(all_lat)))
    print("  模拟轮次           : %d" % STATS["rounds"])
    print("=" * 62)
    print("  提示：服务器端指标请用 python server/calc_metrics.py 查看")
    print("=" * 62 + "\n")


def main():
    global BASE_URL
    parser = argparse.ArgumentParser(description="ESP32 硬件模拟器（生成真实访问/成功率/延迟数据）")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help="API 基址（含 /groups/huangyuting/api 前缀），默认 %(default)s")
    parser.add_argument("--interval", type=float, default=3.0, help="每轮间隔秒数，默认 3")
    parser.add_argument("--rounds", type=int, default=20, help="模拟轮数，0 = 无限循环，默认 20")
    parser.add_argument("--photo", default=None, help="指定本地 JPEG 文件路径")
    parser.add_argument("--no-trigger", action="store_true",
                        help="不模拟网页抓拍按钮（只做心跳/上传/ACK，不产生 capture_complete 指标）")
    parser.add_argument("--timeout", type=float, default=15.0, help="单次 HTTP 超时秒数，默认 15")
    parser.add_argument("--location", nargs=2, type=float, metavar=("LAT", "LON"),
                        default=None,
                        help="演示 W10『本次有位置解』：每轮上报经纬度（绑定同一 request_id）。"
                             "真实板无 GPS 时不加此参数，线上如实显示 no_fix。"
                             "例：--location 22.5431 114.0579")
    args = parser.parse_args()

    BASE_URL = args.base_url.rstrip("/")
    jpeg, photo_src = pick_photo(args.photo)

    log("目标 API : %s" % BASE_URL)
    log("照片来源 : %s (%d bytes)" % (photo_src, len(jpeg)))
    log("轮次/间隔: %s / %.1fs" % ("无限" if args.rounds == 0 else args.rounds, args.interval))
    log("抓拍模拟 : %s" % ("关闭" if args.no_trigger else "开启"))
    log("定位模拟 : %s" % ("关闭（真实板无 GPS，线上如实 no_fix）" if not args.location
                          else "开启 经纬度 %s,%s（演示 W10 有位置解分支）" % tuple(args.location)))

    # ---- 预热心跳：trigger_capture 要求设备 60s 内有心跳 ----
    st, _, _ = poll_once()
    log("预热心跳 : GET device/poll -> HTTP %s" % st)

    rnd = 0
    try:
        while args.rounds == 0 or rnd < args.rounds:
            rnd += 1
            STATS["rounds"] = rnd
            log("--- 第 %d 轮 ---" % rnd)

            # 1) 触发抓拍（生成 capture_trigger 样本和开始时间戳）
            rid = "sim_%s_%s" % (now_ms(), uuid.uuid4().hex[:6])
            if not args.no_trigger:
                st, body, lat = api_json(
                    "POST", "/trigger_capture",
                    {"source": "sim_board", "request_id": rid}, timeout=args.timeout)
                _record("trigger", st, lat)
                log("  触发抓拍: HTTP %s (%s) rid=%s [%.0fms]"
                    % (st, body.get("status", "?"), rid, lat))
                if st == 423:  # 连续失败被锁定，按服务端要求等待
                    wait = float(body.get("retry_after") or 30)
                    log("  抓拍被锁定，等待 %.0fs" % wait)
                    time.sleep(wait)

            # 2) 取任务（同时充当心跳）
            st, task, lat = poll_once()
            log("  拉取任务: HTTP %s has_task=%s [%.0fms]"
                % (st, bool(task), lat))
            if task:
                log("  command : rid=%s cid=%s type=%s"
                    % (task.get("request_id"), task.get("command_id"), task.get("type")))

            # 3a) 可选：模拟带 GPS 的板端上报一条定位，绑定本次 request_id。
            #     服务端只把「同一 request_id 的位置」算作本次采集的位置（W10 边界用例①）。
            if args.location:
                lst, lbody, llat = api_report_location(
                    args.location[0], args.location[1], request_id=rid)
                log("  定位上报: HTTP %s fix=%s rid=%s [%.0fms]"
                    % (lst, (lbody.get("location_state") or {}).get("fix"), rid, llat))

            # 3) 上传 JPEG（与 ESP32 固件的 multipart 字段一致）
            st, body, lat = api_upload_photo(
                jpeg, trigger="sim_board", timeout=max(args.timeout, 30))
            _record("upload", st, lat)
            log("  照片上传: HTTP %s size=%dB [%.0fms] %s"
                % (st, len(jpeg), lat, body.get("error") or body.get("status") or ""))

            # 4) ACK 回报执行状态（用 poll 拿到的 rid/cid）
            if task:
                ack_rid = str(task.get("request_id") or rid)
                payload = {
                    "request_id": ack_rid,
                    "command_id": int(task.get("command_id") or 0),
                    "status": "ok" if 200 <= st < 300 else "fail",
                }
                st2, _, lat2 = api_json("POST", "/device/ack", payload, timeout=args.timeout)
                _record("ack", st2, lat2)
                log("  执行回报: HTTP %s rid=%s [%.0fms]" % (st2, ack_rid, lat2))
            else:
                log("  执行回报: 无任务，跳过（心跳已计入）")

            time.sleep(args.interval)
    except KeyboardInterrupt:
        log("收到 Ctrl+C，停止模拟。")

    print_summary()
    return 0


if __name__ == "__main__":
    sys.exit(main())
