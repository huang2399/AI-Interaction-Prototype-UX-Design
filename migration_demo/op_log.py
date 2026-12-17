# ===== op_log.py — 可独立运行，零依赖 =====
import os, sys, time, threading

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'my_project.log')
# 改进点（W17 迁移演示）：日志文件名可环境变量覆盖，便于把日志迁到别处而不改代码。
# 用法： set OP_LOG_FILE=D:\tmp\other.log  （不设置时行为与原来完全一致）
LOG_FILE = os.environ.get('OP_LOG_FILE') or LOG_FILE
_lock = threading.Lock()

def op_log(op: str, result: str, duration_ms: int = 0, detail: str = '') -> None:
    """线程安全的结构化操作日志（文件 + 控制台双写）。"""
    ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime())
    line = f"[{ts}] [{op}] [{result}] ({duration_ms}ms) -> {detail}"
    try:
        with _lock:
            with open(LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
                f.flush()
        print(f"[OP_LOG] {line}", flush=True)
    except Exception as e:
        print(f"[OP_LOG] {line}", flush=True)
        print(f"[OP_LOG_ERROR] path={LOG_FILE} err={e}", file=sys.stderr, flush=True)


# ===== 使用示例 =====
if __name__ == '__main__':
    # 模拟一次用户登录操作
    t0 = time.time()
    op_log('login', 'attempt', 0, 'user=admin')
    
    # ... 执行登录逻辑 ...
    ok = True  # 实际项目中替换为真实结果
    elapsed_ms = int((time.time() - t0) * 1000)
    
    if ok:
        op_log('login', 'success', elapsed_ms, 'user=admin token=xxx')
    else:
        op_log('login', 'failed', elapsed_ms, 'user=admin reason=password')