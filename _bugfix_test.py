# week7 Bug1/Bug2 修复验证（不启动 Flask、不碰真实 photos/台账）
# 用法： D:\Anaconda3\python.exe _bugfix_test.py
# 原理：把 app.py 复制到独立沙箱目录（自带空 photos/ 与空台账），import 后仅用
#       Flask test_client() 调接口 + 直接操作内存状态，绝不绑定端口、绝不写入真实数据。
import io, json, os, shutil, sys, time

from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_bugfix_sandbox')
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(os.path.join(SANDBOX, 'server'))
os.makedirs(os.path.join(SANDBOX, 'photos'))
shutil.copy(os.path.join(ROOT, 'server', 'app.py'),
            os.path.join(SANDBOX, 'server', 'app.py'))
# 先放一个空台账，防止 app.py 回退到真实台账文件
with open(os.path.join(SANDBOX, 'server', 'photos_ledger.json'), 'w', encoding='utf-8') as f:
    f.write('[]')

sys.path.insert(0, os.path.join(SANDBOX, 'server'))
import app as A          # noqa: E402

print('== 沙箱 ==')
print('  UPLOAD_FOLDER =', A.UPLOAD_FOLDER)
print('  LEDGER_FILE   =', A.LEDGER_FILE)
assert SANDBOX in A.UPLOAD_FOLDER and SANDBOX in A.LEDGER_FILE, '沙箱隔离失败，中止'
print('  BLOCKED_MAX_GRAY =', A.BLOCKED_MAX_GRAY, '| DARK_LEVEL =', A.DARK_LEVEL,
      '| DEVICE_ONLINE_WINDOW =', A.DEVICE_ONLINE_WINDOW)

client = A.app.test_client()


def jpeg_bytes(fill=None, size=(320, 240)):
    """生成 JPEG：fill=灰度常数（模拟“遮住镜头”），fill=None 时用亮暗渐变（正常画面）。"""
    im = Image.new('L', size)
    px = im.load()
    for y in range(size[1]):
        for x in range(size[0]):
            px[x, y] = fill if fill is not None else (60 + (x * 120) // size[0] + (y * 90) // size[1])
    buf = io.BytesIO()
    im.convert('RGB').save(buf, 'JPEG', quality=80)
    return buf.getvalue()


def upload(data, rid, name='photo.jpg'):
    return client.post('/api/device/upload_photo',
                       data={'image': (io.BytesIO(data), name), 'trigger': 'web',
                             'request_id': rid},
                       content_type='multipart/form-data')


results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))
print('\n== Bug1: 遮挡/偏黑判定（真实链路：网页下发 → 板端轮询 → 上传）==')
A.device_info['ip'] = '192.168.4.1'                # 设备在线：ip + 心跳都在
A.device_info['last_seen'] = time.time()
with A.lock:
    A.task_state.update({'status': 'IDLE', 'result': None, 'request_id': None})
with A.capture_lock:
    A.capture_gate.update({'consecutive_fails': 0, 'locked_until': 0.0,
                           'last_fail': None})    # 清掉门控/锁定，避免影响用例

RID = 'cap_web_e2e_black'


def e2e_capture(img, rid, name='photo.jpg'):
    """完整模拟一次网页抓拍：下发 → 板端 poll → 上传图片；返回 (上传响应, status, photos)。"""
    r = client.post('/api/trigger_capture', json={'request_id': rid, 'source': 'web'})
    assert (r.get_json() or {}).get('ok') is True, 'trigger_capture 失败: %s' % r.get_data(as_text=True)
    p = client.get('/api/device/poll').get_json() or {}
    assert p.get('has_task') is True and p.get('request_id') == rid, '板端未取到指令: %s' % p
    up = client.post('/api/device/upload_photo',
                     data={'image': (io.BytesIO(img), name), 'trigger': 'web'},
                     content_type='multipart/form-data')
    st = client.get('/api/status').get_json() or {}
    ph = (client.get('/api/photos').get_json() or {}).get('photos') or []
    return up, st, ph


# 1) “遮住镜头”的黑图（平均灰度 ~15，旧阈值 12 会漏判 → 这是 week7 的原始 Bug）
up, st, ph = e2e_capture(jpeg_bytes(fill=15), RID)
jb, cap = (up.get_json() or {}), (st.get('capture') or {})
check('黑图上传 HTTP 200', up.status_code == 200, 'status=%s' % up.status_code)
check('上传响应 request_id 与会话一致（可逐条溯源）', jb.get('request_id') == RID,
      'got=%s' % jb.get('request_id'))
check('上传响应 blocked=true', jb.get('blocked') is True, json.dumps(jb, ensure_ascii=False))
check('上传响应 unusable=true', jb.get('unusable') is True)
check('上传响应 avg_gray < 40（阈值生效）',
      jb.get('avg_gray') is not None and jb['avg_gray'] < A.BLOCKED_MAX_GRAY,
      'avg_gray=%s threshold=%s' % (jb.get('avg_gray'), jb.get('threshold')))
check('上传响应 detail 说明遮挡原因', bool(jb.get('detail')), str(jb.get('detail')))
check('/api/status capture.blocked=true（前端据此渲染黄色横幅）', cap.get('blocked') is True,
      json.dumps({k: cap.get(k) for k in ('state', 'request_id', 'blocked', 'unusable', 'avg_gray')},
                 ensure_ascii=False))
check('/api/status capture.unusable=true', cap.get('unusable') is True)
check('/api/status capture.avg_gray 透传', cap.get('avg_gray') is not None)
check('/api/status capture_unusable=true（兼容旧字段名）', st.get('capture_unusable') is True)
entry = [p for p in ph if p.get('name') == jb.get('filename')]
check('/api/photos 该条目 blocked=true（面板+画廊都会标黄）',
      bool(entry) and entry[0].get('blocked') is True,
      json.dumps(entry[0], ensure_ascii=False) if entry else 'not found')
check('/api/photos 该条目 request_id 一致（updateCapturePreview 能认领）',
      bool(entry) and entry[0].get('request_id') == RID)

# 2) 稍亮但仍属遮挡（灰度 ~35）：验证“阈值放宽到 40”确实生效
up2, _, _ = e2e_capture(jpeg_bytes(fill=35), 'cap_web_e2e_dim')
check('灰度≈35 也判 blocked=true（阈值 12→40 放宽生效）',
      (up2.get_json() or {}).get('blocked') is True,
      'avg_gray=%s' % (up2.get_json() or {}).get('avg_gray'))

# 3) 正常亮度画面绝不能被误判（阈值放宽的代价：不能把正常图当遮挡）
up3, st3, ph3 = e2e_capture(jpeg_bytes(), 'cap_web_e2e_ok')
j3, cap3 = (up3.get_json() or {}), (st3.get('capture') or {})
check('正常画面 blocked=false（不误报）', j3.get('blocked') is False,
      'avg_gray=%s' % j3.get('avg_gray'))
check('正常画面 unusable=false', j3.get('unusable') is False)
check('正常画面 capture.blocked=false（横幅保持隐藏）', cap3.get('blocked') is False)
entry3 = [p for p in ph3 if p.get('name') == j3.get('filename')]
check('/api/photos 正常图 blocked=false', bool(entry3) and entry3[0].get('blocked') is False)

# 4) <500B 空帧 → 400 且 body 里带 blocked/unusable
up4, st4, ph4 = e2e_capture(b'\xff\xd8\xff' + b'\x00' * 20, 'cap_web_e2e_tiny')
j4 = up4.get_json() or {}
cap4 = st4.get('capture') or {}
check('<500B 空帧 HTTP 400', up4.status_code == 400, 'status=%s' % up4.status_code)
check('<500B 空帧 blocked/unusable 均为 true',
      j4.get('blocked') is True and j4.get('unusable') is True,
      json.dumps(j4, ensure_ascii=False))
check('<500B 空帧 → /api/status capture.unusable=true', cap4.get('unusable') is True,
      json.dumps({k: cap4.get(k) for k in ('state', 'blocked', 'unusable')}, ensure_ascii=False))
fail_entry = [p for p in ph4 if p.get('request_id') == 'cap_web_e2e_tiny']
check('<500B 空帧在台账里记为失败且 unusable=true（画廊如实显示）',
      bool(fail_entry) and fail_entry[0].get('unusable') is True
      and fail_entry[0].get('status') == 'failed',
      json.dumps(fail_entry[0], ensure_ascii=False) if fail_entry else 'not found')
print('\n== Bug2: 设备离线时不得再显示模拟(SIM)数据 ==')
# 造一段历史：1 个真实点 + 3 个模拟点
with A.imu_lock:
    A.imu_history.clear()
    A.imu_history.append({'t': time.time() - 4, 'ax': 0.1, 'ay': 0.2, 'az': 9.8, 'source': 'device'})
    for i in range(3):
        A.imu_history.append({'t': time.time() - 3 + i, 'ax': 9.9, 'ay': 9.9, 'az': 9.9,
                              'source': 'simulated'})
    A.imu_last_real = time.time() - 30      # 真实数据已是 30s 前

# 设备在线（心跳 1s 前）
A.device_info['last_seen'] = time.time() - 1
d = client.get('/api/imu_data').get_json() or {}
check('在线: device_online=true', d.get('device_online') is True)
check('在线: offline=false / frozen=false', d.get('offline') is False and d.get('frozen') is False)
check('在线: 保留模拟点（开机预热时允许 SIM）',
      any(s.get('source') == 'simulated' for s in d.get('history', [])))

# 设备离线（心跳 30s 前）
A.device_info['last_seen'] = time.time() - 30
d2 = client.get('/api/imu_data').get_json() or {}
hist2 = d2.get('history') or []
check('离线: device_online=false', d2.get('device_online') is False)
check('离线: offline=true / stale=true', d2.get('offline') is True and d2.get('stale') is True)
check('离线: 响应里没有任何 SIM 点', all(s.get('source') == 'device' for s in hist2),
      'sources=%s' % [s.get('source') for s in hist2])
check('离线: 仍带最后一帧真实数据（供前端冻结显示）',
      d2.get('frozen') is True and (d2.get('latest') or {}).get('source') == 'device')
check('离线: source=device（不再谎报 simulated）', d2.get('source') == 'device')
st2 = client.get('/api/status').get_json() or {}
check('/api/status device_offline=true + device_seen_age≈30',
      st2.get('device_offline') is True and 25 <= (st2.get('device_seen_age') or 0) <= 35,
      'age=%s' % st2.get('device_seen_age'))
check('/api/status capture 面板仍在（不因离线而丢状态）', bool(st2.get('capture')))

# 后台 1Hz 模拟线程在离线期间必须“零注入”
with A.imu_lock:
    A.imu_history.clear()
    A.imu_history.append({'t': time.time(), 'ax': 0, 'ay': 0, 'az': 9.8, 'source': 'device'})
    A.imu_last_real = time.time() - 30
time.sleep(2.4)
with A.imu_lock:
    srcs = [s.get('source') for s in A.imu_history]
check('离线 2.4s 内模拟线程未注入任何 SIM 点',
      all(s == 'device' for s in srcs) and len(srcs) == 1, 'history=%s' % srcs)

# 设备重新上线 → 恢复实时刷新
A.device_info['last_seen'] = time.time()
d3 = client.get('/api/imu_data').get_json() or {}
check('恢复在线: device_online=true / offline=false',
      d3.get('device_online') is True and d3.get('offline') is False)

print('\n== 汇总 ==')
bad = [r for r in results if not r[1]]
print('  通过 %d / %d' % (len(results) - len(bad), len(results)))
for label, _, extra in bad:
    print('  FAILED:', label, extra)
print('  RESULT:', 'ALL PASS' if not bad else 'HAS FAILURES')
shutil.rmtree(SANDBOX, ignore_errors=True)      # 清理沙箱（测试产物）
sys.exit(1 if bad else 0)