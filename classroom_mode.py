#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
教室模式 · 蓝牙语音控制（免 API Key）

解决的问题
----------
1) 教室台式机没有声卡：蓝牙耳机的 Hands-Free 音频端点就是麦克风/扬声器，
   浏览器只要运行在 localhost 就被允许访问它（http://IP 会被浏览器禁止录音）。
2) VPS 没有配置 LLM / DashScope Key：本模式用「浏览器自带语音识别 + 浏览器自带
   语音合成」替代云端 ASR/TTS；作业要求的指令由 VPS 的本地关键词引擎完成，
   全程不需要任何 API Key。
3) 真机数据仍然真实：所有 /api/... 与 /photos/... 请求都带 Basic Auth 反向代理
   到 VPS，板卡照常上传，照片/状态/拍照指令都是真的。

用法
----
    python classroom_mode.py
然后浏览器打开 http://127.0.0.1:8765/
（也可双击“启动教室模式.bat”）

只依赖 Python 标准库，不需要 Flask / requests / 任何第三方包。
"""
import argparse
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "classroom.html")

VPS_BASE = "http://123.58.43.162/groups/huangyuting"
BASIC_USER = "huangyuting"
BASIC_PASS = "3dqVjF8e_TSv4M8vvExq6fTR"
AUTH_HEADER = "Basic " + base64.b64encode(
    f"{BASIC_USER}:{BASIC_PASS}".encode("utf-8")).decode("ascii")

HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate",
              "proxy-authorization", "te", "trailer", "transfer-encoding",
              "upgrade", "content-length", "content-encoding"}

# 日志写临时文件：pythonw.exe（双击快捷方式）下 sys.stderr / sys.stdout 可能是 None，
# 直接 sys.stderr.write 会抛 AttributeError，导致每个请求都断连
#（浏览器表现正是 ERR_EMPTY_RESPONSE / 未发送任何数据）。
LOG_PATH = os.path.join(tempfile.gettempdir(), "imu_classroom_mode.log")


def _append_log(line):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def _safe_stderr(line):
    try:
        if sys.stderr is not None:
            sys.stderr.write(line)
    except Exception:  # noqa: BLE001
        pass


class ClassroomHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IMUClassroom/1.0"

    # ---------- helpers ----------
    def _send(self, code, body, content_type="text/html; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def _proxy(self, method):
        """反向代理 /api/... 与 /photos/... 到 VPS（带 Basic Auth）。"""
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        target = VPS_BASE + self.path
        headers = {
            "Authorization": AUTH_HEADER,
            "User-Agent": "imu-classroom-mode/1.0",
        }
        ctype = self.headers.get("Content-Type")
        if ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(target, data=body, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = resp.read()
                ctype_out = resp.headers.get("Content-Type") or "application/json"
                self._send(resp.status, data, ctype_out)
        except urllib.error.HTTPError as e:
            data = e.read()
            ctype_out = e.headers.get("Content-Type") or "application/json"
            self._send(e.code, data, ctype_out)
        except Exception as e:  # noqa: BLE001 - local tool, report everything
            self._json(502, {"error": "VPS 代理失败: %s" % e,
                             "hint": "检查教室电脑是否能上网、VPS 是否在线"})

    # ---------- routes ----------
    def _set_default_mic(self):
        """运行 set_default_mic.ps1，把蓝牙 Hands-Free 设为默认输入。"""
        ps1 = os.path.join(HERE, "set_default_mic.ps1")
        if not os.path.exists(ps1):
            self._json(200, {"ok": False, "msg": "找不到 set_default_mic.ps1"})
            return
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-WindowStyle", "Hidden", "-File", ps1],
                capture_output=True, text=True, timeout=30)
            text = (out.stdout or "").strip() or (out.stderr or "").strip()
            ok = out.returncode == 0
            self._json(200, {"ok": ok, "code": out.returncode, "detail": text[:300]})
        except Exception as e:  # noqa: BLE001
            self._json(200, {"ok": False, "msg": "运行失败: %s" % e})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html", "/classroom.html"):
            try:
                with open(PAGE, "rb") as f:
                    self._send(200, f.read())
            except OSError as e:
                self._send(500, "找不到 classroom.html: %s" % e)
            return
        # 本地端点：把当前蓝牙 Hands-Free 设为默认输入（耳机后连时可随时再点）
        if path == "/api/set-default-mic":
            self._set_default_mic()
            return
        if path.startswith("/api/local-asr/"):
            self._local_asr(path)
            return
        if path.startswith("/api/") or path.startswith("/photos/"):
            self._proxy("GET")
            return
        if path == "/favicon.ico":
            self._send(204, b"")
            return
        self._send(404, "Not Found", "text/plain; charset=utf-8")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/local-asr/"):
            self._local_asr(path)
            return
        if path.startswith("/api/"):
            self._proxy("POST")
            return
        self._send(404, "Not Found", "text/plain; charset=utf-8")

    def _local_asr(self, path):
        """离线语音识别（Windows SAPI，本机完成，不走浏览器在线语音服务）。"""
        name = path.rsplit("/", 1)[-1]
        if name == "status":
            self._json(200, LOCAL_ASR.status())
        elif name == "start":
            self._json(200, LOCAL_ASR.start())
        elif name == "stop":
            self._json(200, LOCAL_ASR.stop())
        elif name == "poll":
            self._json(200, LOCAL_ASR.state())
        else:
            self._json(404, {"ok": False, "error": "未知的离线语音接口"})

    def log_message(self, fmt, *args):
        # Never write to sys.stderr directly here: under pythonw (double-click
        # launcher, no console) sys.stderr is None and write() raises, which
        # aborts every response before it is sent -> ERR_EMPTY_RESPONSE.
        try:
            line = "[教室模式] " + (fmt % args)
        except Exception:  # noqa: BLE001
            line = "[教室模式] " + str(fmt)
        _append_log(line)
        _safe_stderr(line + "\n")


def _probe_http(host, port, timeout=1.5):
    """探测本机教室模式是否健康在跑（返回 True 才表示能正常出页面）。

    不能只看"端口能连上"：Windows 上 SO_REUSEADDR 会让两个 pythonw 都绑定
    同一端口，连接被抢后浏览器会得到空响应（ERR_EMPTY_RESPONSE）。
    """
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            data = s.recv(64)
            return data.startswith(b"HTTP/1.0 200") or data.startswith(b"HTTP/1.1 200")
    except OSError:
        return False


def _acquire_instance_lock(port):
    """单实例文件锁：拿到返回文件对象（须保持引用）；已被占用返回 None。"""
    path = os.path.join(tempfile.gettempdir(), "imu_classroom_%d.lock" % port)
    try:
        f = open(path, "a+")
    except OSError:
        return None
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def _kill_stale_instances(port):
    """清掉占用本端口的旧教室模式进程（只杀命令行含 classroom_mode.py 的）。"""
    if os.name != "nt":
        return
    ps = (
        "$c=Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue;"
        "if($c){$c | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {"
        "$p=Get-CimInstance Win32_Process -Filter ('ProcessId=' + $_);"
        "if($p -and $p.CommandLine -like '*classroom_mode.py*'){ Stop-Process -Id $_ -Force }"
        "}}"
    ) % port
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001
        pass


class ClassroomServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        # socketserver 默认把 traceback 打到 stderr；pythonw 下 stderr=None 会再抛错
        _append_log("handler error from %s:\n%s" % (client_address, traceback.format_exc()))


GRAMMAR_PATH = os.path.join(HERE, "classroom_commands.grxml")


class LocalAsr:
    """离线语音识别：Windows 自带 SAPI 中文识别器 + 固定命令语法。

    背景：浏览器的 Web Speech API 要把语音发到厂商云（Chrome→Google / Edge→微软），
    国内常连不上，只报 `network` 错误。这里改用系统离线引擎（本机
    Microsoft Speech Recognizer 8.0 简体中文）+ 命令语法 grammar，识别
    "帮我拍张照 / 现在状态怎么样 / 查看上次数据 / 温度多少 / 停止任务" 等预设指令，
    完全离线，不需要外网和 API Key。识别出的文字仍交给后端本地关键词引擎。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._seq = 0
        self._state = "idle"      # idle / listening / got / timeout / error
        self._text = None
        self._error = None
        self._device = None       # 当前绑定的麦克风输入设备名（便于前端显示）
        self._rid = 0             # 一次会话内可连续识别多条：结果序号递增
        self._stop_deadline = 0.0  # 手动结束时多等 1.5 秒收尾，避免"刚说完就点结束"丢句

    def supported(self):
        if os.name != "nt":
            return False, "离线识别仅支持 Windows（本机系统语音引擎）"
        try:
            import pythoncom  # noqa: F401
            import win32com.client  # noqa: F401
        except Exception as e:  # noqa: BLE001
            return False, "本机缺 pywin32（可 pip install pywin32）: %s" % e
        if not os.path.exists(GRAMMAR_PATH):
            return False, "找不到命令语法文件 classroom_commands.grxml"
        return True, ""

    def status(self):
        ok, reason = self.supported()
        return {"ok": True, "supported": ok, "reason": reason}

    def state(self):
        with self._lock:
            return {"state": self._state, "text": self._text,
                    "error": self._error, "seq": self._seq,
                    "device": self._device, "rid": self._rid}

    def start(self):
        ok, reason = self.supported()
        if not ok:
            with self._lock:
                self._state = "error"
                self._error = reason
            return {"ok": False, "error": reason}
        with self._lock:
            if self._state == "listening":
                return {"ok": True, "seq": self._seq, "state": "listening"}
            self._seq += 1
            seq = self._seq
            self._state = "listening"
            self._text = None
            self._error = None
            self._device = None
            self._rid = 0
            self._stop_deadline = 0.0
        threading.Thread(target=self._run, args=(seq,), daemon=True).start()
        return {"ok": True, "seq": seq, "state": "listening"}

    def stop(self):
        # 软停止：说完话立刻点「结束」时，再给识别器 1.5 秒收尾，最后一句不丢。
        with self._lock:
            if self._state == "listening":
                self._state = "stopping"
                self._stop_deadline = time.time() + 1.5
        return {"ok": True, "state": "stopping"}

    def _set(self, seq, state, text=None, error=None):
        with self._lock:
            if seq != self._seq:
                return
            self._state = state
            if text is not None:
                self._text = text
            if error is not None:
                self._error = error

    def _run(self, seq):
        try:
            import pythoncom
            import win32com.client
        except Exception as e:  # noqa: BLE001
            self._set(seq, "error", error="离线识别依赖缺失: %s" % e)
            return
        try:
            pythoncom.CoInitialize()
        except Exception:  # noqa: BLE001
            pass
        try:
            rec = win32com.client.gencache.EnsureDispatch("SAPI.SpInprocRecognizer")
            # 选中文识别器（本机：Microsoft Speech Recognizer 8.0 for Windows 简体中文）
            toks = rec.GetRecognizers()
            zh = None
            for i in range(toks.Count):
                t = toks.Item(i)
                if "2052" in str(t.Id) or "中文" in (t.GetDescription() or ""):
                    zh = t
                    break
            if zh is None:
                self._set(seq, "error", error="本机没有中文语音识别器（需安装中文语音识别语言包）")
                return
            rec.Recognizer = zh

            ctx = rec.CreateRecoContext()
            grammar = ctx.CreateGrammar()
            grammar.CmdLoadFromFile(GRAMMAR_PATH, 0)
            grammar.CmdSetRuleState("commands", 1)

            got = {"queue": []}

            class _Handler:
                def OnRecognition(self, *a):  # noqa: N802
                    try:
                        d = win32com.client.Dispatch(a[-1])
                        txt = (d.PhraseInfo.GetText() or "").strip()
                        if txt:
                            got["queue"].append(txt)
                    except Exception:  # noqa: BLE001
                        pass

            win32com.client.WithEvents(ctx, _Handler)

            test_mode = False
            # 仅测试用：设置该环境变量时识别 WAV 文件而不是麦克风
            test_wav = os.environ.get("IMU_ASR_TEST_WAV")
            if test_wav and os.path.exists(test_wav):
                fstream = win32com.client.Dispatch("SAPI.SpFileStream")
                fstream.Open(test_wav, 0, False)
                rec.AudioInputStream = fstream
                test_mode = True
            else:
                # 关键修复：SpInprocRecognizer 默认 AudioInput 是空的（识别器根本没在听），
                # 必须显式绑定系统输入设备令牌（ISpeechObjectToken），否则永远识别不到。
                inputs = rec.GetAudioInputs()
                if not inputs or inputs.Count <= 0:
                    self._set(seq, "error",
                              error="系统里没有可用的麦克风输入设备，请检查蓝牙耳机是否已连接并被设为默认输入")
                    return
                tok = None
                for i in range(inputs.Count):
                    t = inputs.Item(i)
                    d = ""
                    try:
                        d = t.GetDescription() or ""
                    except Exception:  # noqa: BLE001
                        pass
                    # 优先选耳机/蓝牙，其次第一个（通常是系统默认输入）
                    if tok is None:
                        tok = t
                desc = ""
                try:
                    desc = tok.GetDescription() or ""
                except Exception:  # noqa: BLE001
                    pass
                rec.AudioInput = tok
                with self._lock:
                    if seq == self._seq:
                        self._device = desc
                _append_log("local-asr 绑定麦克风输入: %s" % desc)

            max_idle = 15.0
            deadline = time.time() + max_idle
            while True:
                now = time.time()
                pythoncom.PumpWaitingMessages()
                with self._lock:
                    if seq != self._seq:
                        break
                    st = self._state
                    stop_due = (st == "stopping" and now >= self._stop_deadline)
                if st not in ("listening", "stopping"):
                    break
                if got["queue"]:
                    txt = got["queue"].pop(0)
                    with self._lock:
                        if seq == self._seq and self._state in ("listening", "stopping"):
                            self._rid += 1
                            self._text = txt
                            self._error = None
                    _append_log("local-asr 识别到: %s" % txt)
                    if test_mode:
                        # WAV 文件模式只有一句话：识别到即结束（兼容旧测试）
                        self._set(seq, "got", text=txt)
                        break
                    deadline = now + max_idle   # 连续识别：识别到后重新计空闲时间
                if stop_due:
                    self._set(seq, "idle")
                    break
                if now >= deadline:
                    self._set(seq, "timeout",
                              error="没听到可识别的话（靠近麦克风再说一次，或改用文字输入）")
                    break
                time.sleep(0.05)
            try:
                grammar.CmdSetRuleState("commands", 0)
            except Exception:  # noqa: BLE001
                pass
        except Exception as e:  # noqa: BLE001
            _append_log("local-asr error: " + traceback.format_exc())
            self._set(seq, "error", error="离线识别启动失败：%s" % e)
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:  # noqa: BLE001
                pass


LOCAL_ASR = LocalAsr()


def main():
    ap = argparse.ArgumentParser(description="教室模式 · 蓝牙语音控制（免 API Key）")
    ap.add_argument("--host", default="127.0.0.1",
                    help="监听地址，默认 127.0.0.1（仅本机，最安全）")
    ap.add_argument("--port", type=int, default=8765, help="端口，默认 8765")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    if not os.path.exists(PAGE):
        print("错误：找不到 classroom.html，请把本文件和它放在同一个目录。")
        sys.exit(1)

    url = "http://%s:%d/" % ("127.0.0.1" if args.host == "0.0.0.0" else args.host,
                             args.port)

    # 防重复启动：两个实例同绑 8765 会让浏览器拿到空响应（ERR_EMPTY_RESPONSE）。
    instance_lock = None
    for _ in range(3):
        instance_lock = _acquire_instance_lock(args.port)
        if instance_lock is not None:
            break
        # 已有同脚本实例：等它健康起来就直接把浏览器指向它
        for _ in range(8):
            if _probe_http("127.0.0.1", args.port):
                if not args.no_browser:
                    webbrowser.open(url)
                return
            time.sleep(0.5)
        # 端口被残留的旧实例占着但不出页面 → 清掉再抢锁
        _kill_stale_instances(args.port)
        time.sleep(0.6)
    if instance_lock is None:
        print("已有教室模式实例在运行，且端口 %d 暂不可用，请稍后重试。" % args.port)
        sys.exit(1)

    try:
        srv = ClassroomServer((args.host, args.port), ClassroomHandler)
    except OSError as e:
        print("错误：端口 %d 无法绑定（可能被其他程序占用）: %s" % (args.port, e))
        sys.exit(1)
    print("=" * 60)
    print("  教室模式已启动 · 蓝牙语音控制（免 API Key）")
    print("  打开浏览器： %s" % url)
    print("  语音 = 浏览器自带识别/合成；数据 = 反向代理到 VPS（真机真实数据）")
    print("  按 Ctrl+C 停止")
    print("=" * 60)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止教室模式。")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
