#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VPS 部署入口（平台把 /workspace/app 挂载为只读的 /app，entry = "server.py"）。

关键点：
  1) 运行时文件系统只读 —— 不能解压/写文件，直接用 zipimport 从 .whl 加载依赖；
  2) server.py 与 server/ 同名 —— 用 importlib 按文件路径加载真正的 app.py。
"""
import sys
import os
import glob
import importlib.util

_HERE = os.path.dirname(os.path.abspath(__file__))

# ---- 1) 把预解压的依赖目录加入 sys.path（本地解压后 SFTP 上传，运行时只读）----
_DEPS = os.path.join(_HERE, "_deps")
if _DEPS not in sys.path:
    sys.path.insert(0, _DEPS)

# ---- 2) 屏蔽只读文件系统上的目录创建失败（app.py 会尝试 makedirs voice/photos 等）----
_orig_makedirs = os.makedirs

def _safe_makedirs(name, mode=0o777, exist_ok=False):
    try:
        return _orig_makedirs(name, mode, exist_ok=exist_ok)
    except OSError:
        # 只读文件系统：目录通常已由 SFTP 预建，忽略即可
        pass

os.makedirs = _safe_makedirs

# ---- 3) 按文件路径加载真正的 Flask app ----
_APP_PY = os.path.join(_HERE, "server", "app.py")
_spec = importlib.util.spec_from_file_location("imu_web_app", _APP_PY)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["imu_web_app"] = _mod
_spec.loader.exec_module(_mod)

app = _mod.app

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, threaded=True)
