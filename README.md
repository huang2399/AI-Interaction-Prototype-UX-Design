# 人工智能交互原型设计 — ESP32-S3-EYE 智能体项目

基于 ESP32-S3-EYE 开发板构建的「传感器采集 + Web 展示 + 远程控制 + AI 自然语言交互 + 语音 + 视觉推理」多模态交互原型系统。项目已从本地 Flask 服务迁移部署到学校 VPS，支持真机联网上报与远程验证。

## 系统架构

```
ESP32-S3-EYE (QMA6100P IMU / OV2640 摄像头)
   │  WiFi (HTTP, 带平台 Basic Auth)
   ▼
学校 VPS: http://123.58.43.162/groups/huangyuting/
   │  Flask 后端 (server/app.py, 监听 0.0.0.0:8000)
   │  ├─ 采集/状态机/命令队列/离线补传
   │  ├─ 视觉推理（低分拒识 / 主动询问 / 用户纠错）
   │  └─ 智谱 GLM (对话+Function Calling) / 阿里云百炼 (ASR+TTS, 需 API Key)
   ▼
Web 前端 (深色控制台 + IMU 波形 + 照片画廊 + AI 聊天 + 语音交互)
   ▲
   │ BLE
手机 BLE 调试助手
```

> **教室台式机没有声卡 / 服务器没配 API Key？** 双击桌面「🎧 语音作业·教室模式」图标
> （项目里的 [`voice_launch.vbs`](voice_launch.vbs)），一键静默启动并自动打开语音页面，
> 用蓝牙耳机全程免 Key 完成 W4/W5/W6 语音作业。也可双击 [`启动教室模式.bat`](启动教室模式.bat)
> 或运行 `python classroom_mode.py`，浏览器打开 `http://127.0.0.1:8765/`。
> 详见 [`docs/classroom_mode.md`](docs/classroom_mode.md)。

## 每周任务与里程碑

| 周次 | 任务 | Git 标签 |
| :--- | :--- | :--- |
| 第1周 | IMU 采集 + Web 展示（基础版与增强版） | `week1-complete` / `week1-enhanced` |
| 第2周 | 远程拍照 + 状态回执 + 照片画廊 | `week2-complete` |
| 第3周 | 按键触发 + 本地反馈 + 断网测试 | `week3-complete` |
| 第4周 | AI 自然语言控制 (GLM) + BLE 蓝牙 | `week4-core-complete` / `week4-ble-complete` |
| 第5周 | 语音输入 (ASR) + 意图处理 + 语音播报 (TTS) | `week5-complete` |
| 第6周 | 语音任务澄清、中途停止、请求隔离 | `week6-complete` |
| 第7周 | 按需图像采集、防旧图机制、遮挡灰度警告 | `week7-complete` |
| 第8周 | 视觉推理反馈、置信度打分、低分拒识与人工纠错 | `week8-complete` |
| 第9~15周 | 主动询问、多源状态、交互上下文、用户纠错、断网补传、幂等与TTL | 见 commit 记录 |
| 第16周 | 用任务与运行数据检验体验（成功率/延迟指标 + 操作日志） | `week16` 相关提交 |
| 第17周 | 个人项目迁移与独立修改 | `week17` 相关提交 |
| 第18周 | 现场验收与联合复盘（VPS 部署 + 真机验证） | 本分支 |

## VPS 部署说明（第18周）

### 平台环境
- Python 3.12 / Debian，无外网，**禁止服务器 pip install**
- 仅监听 `0.0.0.0:8000`，运行时 `/app` 为**只读文件系统**
- 外部网址前缀 `/groups/huangyuting/`，网关会剥掉该前缀 → 前端必须用**相对路径**
- 平台开启 HTTP Basic Auth，所有请求（含开发板）必须带 `Authorization` 头

### 关键适配（本次修改内容）
| 文件 | 修改 |
| :--- | :--- |
| `server/app.py` | ① 端口 5000→8000；② 优先加载 `./packages` 离线依赖；③ 只读 FS 自动回退到 `/tmp/imu_web_demo_data`（照片/台账/日志/偏好/队列）；④ 历史照片目录只读也可读（恢复部署前旧照片）；⑤ 默认偏好改 `never_ask`（无 AI 依赖时置信度恒0，关闭反复弹窗） |
| `server/templates/*.html` | 全部 `fetch('/api/...')` → `./api/...`；静态资源与 `/photos/` 改相对路径；URL 无尾斜杠时自动补全 |
| `main/imu_web_demo.c` | WiFi 改为 `Xiaomi_037C` / `12345678`；`SERVER_URL` 指向 VPS；4 处请求补 Basic Auth 头（否则 401） |
| `server.py` | VPS 入口：importlib 按文件路径加载 `server/app.py`（规避与 `server/` 目录同名冲突），并从 `_deps/` 加载离线依赖 |
| `requirements.txt` | 依赖清单（Flask/Pillow/requests；numpy/cv2/dashscope 可选） |
| `sim_board.py` | 纯标准库硬件模拟器：循环 poll→抓拍→上传照片→ack，输出成功率/延迟统计，带平台认证头 |
| `cleanup_temp.ps1` | 临时文件清理脚本（默认只读预览，`-Delete` 移入回收站） |
| `deploy.json` | 平台部署配置 `{"action":"start","runtime":"python","entry":"server.py"}` |

### 离线依赖
服务器无外网，依赖需本地下载后随代码上传：
```cmd
pip download -r requirements.txt -d packages --platform manylinux2014_x86_64 --python-version 312 --implementation cp --abi cp312 --only-binary=:all:
```
上传后把 wheel 解压到 `_deps/`，入口 `server.py` 会加入 `sys.path`。

### 烧录与验证
- ESP32-S3 通过 USB 连接，用 ESP-IDF 5.4.4 编译（注意项目配置用 Python 3.14 环境），esptool 烧录到 COM 口。
- 开发板接 `Xiaomi_037C` 热点后自动上报；浏览器访问 VPS 网址，输入平台账号密码即可查看实时数据。
- 无硬件时用 `python sim_board.py --rounds 20 --interval 3` 生成访问记录，再用 `python server/calc_metrics.py` 计算指标（第16周报告）。

## 目录结构

```
imu_web_demo/
├── main/                      # 板端代码
│   ├── imu_web_demo.c         # 主程序（IMU + WiFi + BLE + HTTP）
│   └── CMakeLists.txt
├── server/                    # 服务端代码
│   ├── app.py                 # Flask 服务器（采集/状态机/AI/语音/视觉）
│   ├── templates/index.html   # 前端页面
│   ├── calc_metrics.py        # 指标计算（第16周）
│   └── static/                # 静态资源
├── server.py                  # VPS 部署入口
├── sim_board.py               # 硬件模拟器
├── requirements.txt           # 依赖清单
├── cleanup_temp.ps1           # 临时文件清理
├── deploy.json                # 平台部署配置
├── docs/                      # 项目文档与各周任务证据（统一归档）
│   ├── week3_offline_test.md  # 第3周 离线测试
│   ├── week4_ai_ble.md        # 第4周 AI/BLE 调试记录
│   ├── week16_user_test.md    # 第16周 用户测试报告
│   ├── week17_migration_plan.md # 第17周 迁移方案
│   ├── week18_final_checklist.md # 第18周 最终验收清单
│   ├── final_acceptance_report.md # 最终总结：每周验证指南 + 截图证据归档
│   ├── weekly_verification_guide.md # ★ 照着点版：18 周逐步操作清单（新手用）
│   └── evidence/               # 验收截图放这里
├── CMakeLists.txt
├── sdkconfig.defaults
└── README.md
```

## 验证方法（按任务卡）
每周遵循统一原则：**板端 / VPS 原始记录 / Web 显示三处一致可追溯** + **失败状态如实呈现** + **保留 request_id 证据**。
重点可演示周次：第1周（实时 IMU）、第2周（远程抓拍回执）、第7周（按需取图）、第14周（断网补传）、第16周（指标对照）。
第5/6/13周涉及语音与端侧 AI 推理，VPS 无法线装依赖，按任务卡「备用路径」如实标注为待补验。

**★ 每周验证清单（照着点版）**：`docs/weekly_verification_guide.md` —— 按新版 6 个导航分类，逐周写明「去哪个标签 / 点哪个按钮 / 看到什么算通过 / 截哪些图」，最细最适合新手。网页里也有同样的可勾选交互版：点顶部「✅ 每周验证」，做完一步勾一步，进度自动保存。

**最终验收总结**：`docs/final_acceptance_report.md` —— 18 周逐周写明「验证什么 / 怎么一步步做 / 截哪些图 / 图贴哪里」，并附汇总表与环境限制说明。验证时的截图统一放 `docs/evidence/`。

> 完整迭代过程见 Git 提交记录与各周里程碑 Tag：`git log --oneline` 或 `git checkout weekX-complete`。
