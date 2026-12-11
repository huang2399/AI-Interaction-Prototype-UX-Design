# Week18 最终答辩演示核对清单

> **答辩日期**：______________  &nbsp; |  &nbsp; **演示人**：______________  
> **项目名称**：ESP32-S3 EYE · DevBench 控制台  
> **代码仓库**：`imu_web_demo`，共 18 个开发周  
> **技术栈**：Python 3 + Flask（后端）· 原生 HTML/CSS/JS + ECharts（前端）· ESP32-S3 板端 HTTP 协议

---

## 0. 答辩前准备（10 分钟）

### 0.1 环境检查

```powershell
cd D:\esp_project\imu_web_demo\imu_web_demo

# 确认 conda/python 可用
python --version                          # → Python 3.10+

# 确认依赖安装
python -c "import flask; print('Flask', flask.__version__)"     # → Flask 3.x
python -c "import requests; print('requests OK')"

# 清理上次运行的残留日志（演示时从干净状态开始）
Remove-Item -LiteralPath server\operation.log -ErrorAction SilentlyContinue
Remove-Item -LiteralPath migration_demo\operation.log -ErrorAction SilentlyContinue

# 确认分支
git branch --show-current                # → feature/week18-final-acceptance
```

### 0.2 讲稿要点速查

| 你要说的 | 关键词 | 对应的证据 |
|:---|:---|:---|
| 项目解决了什么工程问题 | 离线判定、操作日志、指标度量 | `app.py` 的 `trigger_capture` 离线锁定逻辑 |
| 代码经过 18 周迭代 | 每周围绕一个工程主题递进 | `git log --oneline` 有 11+ 条有意义的 commit |
| 可复用性 | 日志模块零依赖、迁移只需改 2 行 | `migration_demo/op_log.py` 独立运行 |
| 真实测试 | 操作日志 + 指标报告 | `calc_metrics.py` 输出的成功率/平均延迟 |

---

## 1. 项目全景介绍（2 分钟）

### 1.1 一句话概括

> 一个**带完整运维能力的 ESP32 摄像头远程采集控制台**，涵盖任务分发、离线缓存、用户偏好、AI 推理辅助和操作指标度量。

### 1.2 系统架构图（口述即可）

```
[浏览器]  ←→  [Flask 服务器]  ←→  [ESP32-S3 板端模拟]
   ↑                   ↑                    ↑
   │ Web UI           │ 任务队列            │ HTTP 轮询
   │ (ECharts 图表)   │ 离线缓存            │ 命令/ACK
   │                   │ 操作日志            │ 照片回传
```

### 1.3 演示路线

| 步骤 | 操作 | 展示内容 |
|:---|:---|:---|
| ① | 启动服务器 | Flask 启动、控制台就绪 |
| ② | 打开浏览器首页 | 仪表盘实时状态 |
| ③ | 点击"立即抓拍" | 离线锁定提示（红/黄告警） |
| ④ | 切换到 AI 推理标签 | 真实推理流程 + 标签纠正 |
| ⑤ | IMU 数据面板 | ECharts 实时曲线 + 离线冻结 |
| ⑥ | 网络模拟面板 | 手动断网 → 操作入缓存 → 恢复后自动补传 |
| ⑦ | 定时器自动采集 | 连续采集流程 |
| ⑧ | **指标报告**（核心成果） | `calc_metrics.py` 输出成功率 / 平均延迟 |
| ⑨ | **日志迁移模块**（可复用） | `migration_demo/op_log.py` 独立运行 |
---

## 2. 逐页演示步骤（15–18 分钟）

### 步骤 ①：启动服务器（30 秒）

```powershell
cd D:\esp_project\imu_web_demo\imu_web_demo
python server\app.py
```

**预期输出**：
```
 * Serving Flask app 'app'
 * Running on http://127.0.0.1:5000
[OP_LOG] ... | init | start | 0 | server_start
```

→ **口述**："Flask 应用启动，18 周开发的所有功能都在这一个 `app.py` 中按章节划分，明确定义了几十个 REST API 端点。"

### 步骤 ②：打开浏览器主页（1 分钟）

浏览器访问 `http://127.0.0.1:5000`

**页面布局展示**：

| 区域 | 内容 | 对应 Week |
|:---|:---|:---|
| 顶部栏 | 设备品牌标识、实时时钟、在线/缓存状态胶囊 | 全局 |
| 左侧面板 | 即时抓拍按钮 + 手动 ACK + 定时器控制 | Week7/13/15 |
| 中间面板 | AI 推理 + 智能重拍提醒 | Week8/9 |
| 右侧面板 | IMU 曲线（ECharts）+ 观测对照 | Week10 |
| 底部网格 | 系统上下文面板（证据三层）+ 交互偏好 | Week11/12 |
| 网络卡片 | 断网/恢复 + 待发送队列 + 补传历史 | Week14 |
| 相册 | 照片画廊（含推理标签 + 纠正按钮） | Week7/8 |

→ **口述**："前端是单页面架构，原生 JavaScript，无框架依赖。所有状态通过 Ajax 轮询 `/api/status` 自动刷新。"

### 步骤 ③：触发抓拍 → 离线锁定（1.5 分钟）

点击"立即抓拍"按钮。

**展示**：
- 按钮变灰/闪烁、"设备未联机"提示 → 黄色/红色告警胶囊
- 服务器终端输出 `[OP_LOG] ... | capture_trigger | locked | 0 | ...`
- 连续点击 2 次触发锁定（`423 + remaining_seconds`），前端显示"抓拍已锁定，X 秒后重试"

→ **口述**："这是 Week16 的操作日志系统。即使没有硬件，每条用户操作都被结构化记录——包括锁定、失败、超时。"

### 步骤 ④：AI 推理演示（1.5 分钟）

- 切换到 **AI 推理** Tab
- 点击"推理最近照片" → 显示 AI 返回的标签
- 如果推理结果不准确，点击"纠正标签" → 台账写入纠正记录

→ **口述**："Week8 的推理纠正流程——真实调用推理 API，用户可以纠正错误标签，系统记录原始输出和纠正结果。"

### 步骤 ⑤：IMU 数据面板（1 分钟）

- IMU 曲线图实时刷新（无硬件时为空白，有离线冻结遮罩）
- 展示离线冻结遮罩 → Week7 的离线容错处理

→ **口述**："设备离线时曲线冻结并显示遮罩，不会因数据缺失导致页面崩溃。"

### 步骤 ⑥：网络模拟 + 离线缓存（2 分钟）

1. 点击"模拟断网"按钮 → 状态胶囊变为黄色 `OFFLINE`
2. 断网状态下点击 3 次"立即抓拍" → 操作进入 `pending_queue`
3. 打开网络状态卡片 → 展示**待发送队列明细**（3 条任务的时间戳、TTL）
4. 点击"恢复网络" → 自动触发后台补传线程
5. 展示补传进度和结果 → 队列从 3 降到 0

→ **口述**："Week14 核心功能——离线缓存队列。断网期间所有操作本地缓存，恢复后按原始时间戳升序自动补传。"

### 步骤 ⑦：定时器自动采集（1 分钟）

- 设置间隔 5 秒、批次 3 次
- 点击"启动定时器" → 开始连续采集
- 终端逐条输出采集日志
- 点击"停止"中断

→ **口述**："Week13 定时器支持批量采集——设置间隔和最大批次，适合长时间无人值守的监测场景。"
### 步骤 ⑧：指标报告（核心成果，2 分钟）

终端运行或用新窗口：

```powershell
cd D:\esp_project\imu_web_demo\imu_web_demo
python server\calc_metrics.py
```

**预期输出**（示例）：
```
============================================================
  Week16 用户操作指标报告
============================================================
  日志文件   : ...\server\operation.log
  有效记录   : 12 条

  ── 抓拍指标 ──
  成功完成   : 0
  失败完成   : 0
  锁定拒绝   : 3
  离线失败   : 5
  总尝试次数 : 8
  任务成功率 : 0.0%

  ── 延迟统计 ──
  平均耗用时间: 0 ms

  ── 网络事件 ──
  断网次数   : 2
  恢复次数   : 2
============================================================
```

→ **口述**："在没接硬件的前提下，成功率 0% 不是 bug——它证明**离线判定有效**。锁定拒绝 3 次说明防抖逻辑生效，离线失败 5 次说明设备未联机判定生效。这是**用数据验证系统稳定性**的工程方法。"

→ **强调**："这个脚本只消费 `operation.log` 文件，与 Web 服务器完全解耦。你可以趁服务器运行时随时跑一份报告。"

### 步骤 ⑨：日志迁移模块（可复用性，2 分钟）

```powershell
cd D:\esp_project\imu_web_demo\imu_web_demo\migration_demo
python test_run.py
```

**展示**：
- 控制台输出 5 条 `[OP_LOG]` 日志（attempt → success / failed / locked）
- 目录下自动生成 `operation.log` 文件

→ **打开 `migration_demo/op_log.py`**，展示代码结构：
  - < 30 行核心代码
  - `import os, sys, time, threading` —— **零第三方依赖**
  - `threading.Lock` + `try/except` + `flush()` —— **线程安全 + 崩溃容忍**
  - `print()` fallback —— **即使磁盘满也能看到日志**

→ **口述**："如果要把它迁移到另一个项目，只需要改 `LOG_FILE` 路径这一行。操作名可以自由定义。`docs/week17_migration_plan.md` 文档里有完整的迁移检查清单。"

---

## 3. 答辩问答预案

### Q1："成功率 0%，这个系统还有价值吗？"

**回答**："成功率低是因为没有硬件。但恰恰因为成功率 0%，我们才验证了离线判定的正确性——如果没接硬件还能拍出照片，那才是 bug。操作日志记录下了每一种拦截原因（locked / failed / waiting），这证明系统在所有边界情况下行为都可追溯。"

### Q2："为什么要用 pipe-delimited 文本文件，不用数据库？"

**回答**："设计选择有三个理由：(1) 零依赖——运维脚本不需要装任何数据库驱动；(2) 可 grep/awk 直接处理——管道分隔 + 纯文本，任何语言都能解析；(3) 适合嵌入式场景——ESP32 固件如果也要写日志，pipe 格式是最轻量的选择。"

### Q3："18 周只写了一个 app.py，架构是不是过于简单？"

**回答**："18 周是按工程主题递进，不是按代码量。`app.py` 内部按功能区隔——离线队列、指标日志、推理管线都有清晰的模块边界。Week17 的迁移练习证明——日志模块可以在 **不改逻辑** 的情况下独立运行在另一个项目中。"

---

## 4. 提交检查清单

```powershell
# 答辩结束后执行
cd D:\esp_project\imu_web_demo

git add .
git commit -m "feat: complete week18 final acceptance demo"
git push origin feature/week18-final-acceptance

# 或者直接合并到 main
git checkout main
git merge feature/week18-final-acceptance
git push origin main
```

---

## 5. 文件树速查（答辩时供参照）

```
imu_web_demo/
├── server/
│   ├── app.py              # 核心应用（~6500 行，18 周递增）
│   ├── calc_metrics.py     # 指标计算脚本（Week16）
│   └── templates/
│       └── index.html      # 单页前端（原生 JS + ECharts）
├── migration_demo/          # Week17 迁移模块
│   ├── op_log.py           # 零依赖日志记录器
│   ├── test_run.py         # 独立运行演示
│   └── operation.log       # 运行后生成
├── docs/                    # 项目文档与测试证据（各周任务文档统一放这里）
│   ├── week3_offline_test.md    # Week3 离线测试
│   ├── week4_ai_ble.md          # Week4 AI/BLE 调试记录
│   ├── week16_user_test.md      # Week16 用户测试报告
│   ├── week17_migration_plan.md # Week17 迁移方案文档
│   └── week18_final_checklist.md # 本文档
```

---

> **最后一句**：这不仅仅是 18 周的代码，更是 18 个工程决策的记录——从最早的抓拍到最终的指标报告，每一步都有日志可查、有数据可验证。