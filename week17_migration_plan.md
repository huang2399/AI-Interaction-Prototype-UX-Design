# Week17 迁移方案：运营日志记录器（`op_log`）

> **选材依据**：在 repo 全部 16 周代码中，`op_log` 模块具有**零外部依赖、自描述输出格式、线程安全+崩溃容忍、自带消费者脚本**四个特点，是迁移成本最低、复用价值最高的模块。

---

## 1. 模块概览

| 维度 | 说明 |
|:---|:---|
| **位置** | `server/app.py` 第 42–88 行（以及 `server/calc_metrics.py` 的消费者） |
| **规模** | ~50 行核心代码 + ~140 行消费者脚本 |
| **依赖** | 仅 Python 标准库：`os`、`sys`、`time`、`threading` |
| **输出格式** | pipe-delimited 文本行：`时间戳 \| 操作 \| 结果 \| 耗时(ms) \| 详情` |

### 核心函数

| 函数 | 职责 |
|:---|:---|
| `op_log(op, result, duration_ms, detail)` | 写入一条结构化日志（文件 + stdout） |
| `op_capture_start(rid, source)` | 记录异步操作的起始时间 |
| `op_capture_end(rid, success, detail)` | 计算耗时并写日志 |
| `calc_metrics.py` | 消费日志文件，输出成功率/平均耗时报告 |

---

## 2. 输入 / 状态 / 输出

### 输入

```
op_log(
    op='capture_trigger',   # 操作名（自由枚举）
    result='failed',        # 结果（success | failed | waiting | locked）
    duration_ms=0,          # 耗时（毫秒）
    detail='设备未联机'      # 自由文本附言
)
```

### 内部状态（非持久化，仅同一进程生命周期内有效）

| 变量 | 类型 | 用途 |
|:---|:---|:---|
| `OP_LOG_FILE` | `str` (绝对路径) | 日志输出文件路径 |
| `_op_log_lock` | `threading.Lock` | 保证多线程并发写入的互斥锁 |
| `_op_capture_start` | `dict[str, (int, str)]` | 记录异步操作起始时间，key = `request_id` |

### 输出

- **文件**：`OP_LOG_FILE` 指向的 `operation.log`，每条一行，追加写入 + 立即 `flush()`
- **控制台**：每行同步打印 `[OP_LOG] 时间戳 | ...`，写盘失败时 stderr 额外输出 `[OP_LOG_ERROR]`
- **消费者**：`calc_metrics.py` 解析日志文件，输出求和、均值、min/max 等聚合指标

---

## 3. 解决了什么问题（证据）

### 3.1 问题背景

Week1–Week15 的功能开发阶段，所有调试输出都是临时的 `print()`，没有统一格式、没有持久化、没有聚合指标。到了 Week16 用户测试阶段，需要回答两个问题：

> - 抓拍成功率是多少？
> - 用户从点击"立即抓拍"到收到回传照片，平均等多久？

这要求每条用户操作被**结构化记录**，并且能**离线分析**。

### 3.2 实际验证

Week16 实施后，在没有连接真实硬件的环境下，运行 `calc_metrics.py` 输出：

```
── 抓拍指标 ──
  总尝试次数 : 5
  成功完成   : 0
  失败完成   : 0
  锁定拒绝   : 2     ← 离线锁定起效
  离线失败   : 3     ← 设备未联机判定起效
  任务成功率 : 0.0%
```

**证据**：成功率 0% 不是因为系统崩溃，而是因为离线判定（设备未联机 → 锁定）被正确捕获并计入失败计数。这证明日志系统忠实地记录了系统行为。

### 3.3 可推广场景

任何项目在以下阶段都需要类此工具：

- **用户验收测试（UAT）**：记录每个测试动作的结果和耗时
- **生产环境运维**：错误日志的结构化解析
- **异步链路追踪**：`op_capture_start/end` 模式可直接用于 RPC trace

---

## 4. 迁移到其他项目需要改什么

### 只需改 **2 行代码**

| 改动点 | 原值 | 目标值 | 说明 |
|:---|:---|:---|:---|
| `OP_LOG_FILE` | `os.path.join(_BASE_DIR, 'operation.log')` | `os.path.join(PROJECT_DIR, 'logs/operation.log')` | 指向新项目的日志目录 |
| 操作枚举 | `'capture_trigger'` / `'offline'` / `'restore'` | 你项目的操作名（如 `'login'` / `'order_create'`） | 自由命名，无 schema 约束 |

### 不需要改的部分

- 写入逻辑（`open(..., 'a', encoding='utf-8')` + `flush()`）
- 线程安全（`threading.Lock`）
- 崩溃容忍（`try/except` + stderr fallback）
- 消费者脚本（`calc_metrics.py` 的 pipe-split 解析器与任何 pipe-delimited 格式兼容）

---

## 5. 精简示例代码（可直接复用）

```python
# ===== op_log.py — 可独立运行，零依赖 =====
import os, sys, time, threading

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'operation.log')
_lock = threading.Lock()

def op_log(op: str, result: str, duration_ms: int = 0, detail: str = '') -> None:
    """线程安全的结构化操作日志（文件 + 控制台双写）。"""
    ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime())
    line = f"{ts} | {op} | {result} | {duration_ms} | {detail}"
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
```

### 输出示例（控制台 + 文件同步）

```
[OP_LOG] 2026-11-13T15:04:05 | login | attempt | 0 | user=admin
[OP_LOG] 2026-11-13T15:04:05 | login | success | 127 | user=admin token=xxx
```

---

## 6. 迁移检查清单

- [ ] 将 `LOG_FILE` 改为目标项目的日志存放路径
- [ ] 修改操作枚举为项目语义（如 `'login'` / `'order'` / `'pay'`）
- [ ] 在关键业务入口/出口调用 `op_log()`（类比 `trigger_capture` 的 docstring 后第一行）
- [ ] 异步操作使用 `op_capture_start/end` 模式计算端到端耗时
- [ ] 将 `calc_metrics.py` 复制到新项目，调整操作名过滤规则
- [ ] 运行一次基本流程，确认 `operation.log` 生成且 `calc_metrics.py` 可解析