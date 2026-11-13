# week10 验证：传感器观测(observation) 与 当前状态(state) 严格分离
#   ① 三种时间戳：collected_at(板端) / received_at(服务器) / displayed_at(前端) —— 缺谁就是 null
#   ② 每个源独立判定新鲜度：>5s 黄“数据陈旧” / >10s 红“数据丢失/设备离线”（阈值来自后端同一份策略）
#   ③ 陈旧数据只允许“如实标注”，绝不当成当前状态展示；网络连通但无数据要明示
#   ④ 边界用例：照片已拍但本次无位置 → no_fix，历史位置只作参考（绝不顶替本次观测）
# 用法： D:\Anaconda3\python.exe _week10_test.py
# 原理：把 server/app.py 复制进独立沙箱（自带空 photos/ 与空台账），import 后用 Flask
#       test_client() 打接口 + 直接查内存台账，绝不绑定端口、绝不写入真实数据。
import io
import json
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image

try:                                    # Windows 控制台中文输出
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week10_sandbox')
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(os.path.join(SANDBOX, 'server'))
os.makedirs(os.path.join(SANDBOX, 'photos'))
shutil.copy(os.path.join(ROOT, 'server', 'app.py'), os.path.join(SANDBOX, 'server', 'app.py'))
with open(os.path.join(SANDBOX, 'server', 'photos_ledger.json'), 'w', encoding='utf-8') as f:
    f.write('[]')

sys.path.insert(0, os.path.join(SANDBOX, 'server'))
import app as A          # noqa: E402

print('== 沙箱 ==')
print('  UPLOAD_FOLDER =', A.UPLOAD_FOLDER)
print('  LEDGER_FILE   =', A.LEDGER_FILE)
assert SANDBOX in A.UPLOAD_FOLDER and SANDBOX in A.LEDGER_FILE, '沙箱隔离失败，中止'
print('  阈值：IMU stale %.0fs / offline %.0fs · 定位 stale %.0fs / offline %.0fs · 心跳窗口 %.0fs'
      % (A.IMU_STALE_SECONDS, A.IMU_OFFLINE_SECONDS, A.LOCATION_STALE_SECONDS,
         A.LOCATION_OFFLINE_SECONDS, A.DEVICE_ONLINE_WINDOW))
print('  文案常量：no_fix = %s | 网络无数据 = %s' % (A.OBSERVATION_NO_FIX_NOTE, A.OBSERVATION_NET_NO_DATA))

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


def now_ms():
    return int(time.time() * 1000)


def scene(size=(320, 240)):
    """合成真实可解码的正常彩色场景图（week8 推理链路会真的跑一遍）。"""
    rng = np.random.default_rng(10)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    a[..., 1] = 120 + rng.normal(0, 16, (h, w))
    a[..., 0] = 55 + rng.normal(0, 10, (h, w))
    a[..., 2] = 50 + rng.normal(0, 10, (h, w))
    buf = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype('uint8')).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def upload(data, name='photo.jpg', collected_at_ms=None, trigger='web'):
    form = {'trigger': trigger, 'image': (io.BytesIO(data), name)}
    if collected_at_ms is not None:
        form['collected_at_ms'] = str(collected_at_ms)
    return client.post('/api/device/upload_photo', data=form, content_type='multipart/form-data')


def post_json(url, payload):
    return client.post(url, data=json.dumps(payload), content_type='application/json')


def get_json(url):
    return client.get(url).get_json()


def set_task(status, request_id=None, task_id=None, trigger='web'):
    """模拟云端下发的一次采集（板端 upload_photo 会继承这个 request_id）。"""
    with A.lock:
        A.task_state.update({'status': status, 'request_id': request_id, 'task_id': task_id,
                             'trigger_source': trigger, 'result': None, 'fail_reason': None,
                             'retake_of': None, 'prompt_id': None,
                             'accepted_at': time.time(), 'last_update': time.time()})


def reset_imu(samples=None, last_ago=None):
    """把 IMU 源恢复成受控状态：samples 条真实采样（或 0 条），最后一次在 last_ago 秒前。"""
    with A.imu_lock:
        A.imu_history.clear()
        for _ in range(samples or 0):
            A.imu_history.append({'t': round(time.time() - (last_ago or 0), 3), 'ax': 0.1,
                                  'ay': -0.2, 'az': 9.8, 'source': 'device',
                                  'collected_at_ms': None, 'received_at_ms': now_ms()})
        A.imu_last_real = 0.0 if last_ago is None else (time.time() - last_ago)
    A._set_imu_fail(False)


A.device_info['ip'] = '192.168.4.1'
A.device_info['last_seen'] = time.time()
A.device_info['rssi'] = -57
set_task('IDLE')


note('A) 三种时间戳：采集(板端) / 接收(服务器) / 展示(前端) 严格分开')
t0 = now_ms()
r = upload(scene(), collected_at_ms=t0 - 1200)
j = r.get_json()
f1, rid1 = j.get('filename'), j.get('request_id')
check('照片上传成功（filename + request_id 强关联）', bool(f1) and bool(rid1), '%s / %s' % (f1, rid1))
check('响应同时给出三种时间字段（collected_at_ms / received_at_ms / received_at）',
      j.get('collected_at_ms') == t0 - 1200 and j.get('received_at_ms') and j.get('received_at'),
      'collected=%s received=%s' % (j.get('collected_at_ms'), j.get('received_at')))
check('upload_latency_ms = 接收 - 采集（传输/入库延迟，≈1200ms）',
      1000 <= (j.get('upload_latency_ms') or 0) <= 3000, '%sms' % j.get('upload_latency_ms'))
check('来源标注：collected_at=device / received_at=server',
      j['timing_source']['collected_at'] == 'device' and j['timing_source']['received_at'] == 'server',
      str(j['timing_source']))
e1 = A.ledger_find_any(filename=f1)
check('台账三时间落地：collected_at 来自板端 / received_at 服务器权威 / displayed_at 初始 null',
      e1 and e1['collected_at_ms'] == t0 - 1200 and e1['received_at_ms'] == j['received_at_ms']
      and e1['displayed_at'] is None, 'displayed_at=%s' % e1['displayed_at'])
check('台账逐项标注来源（collected_at_source=device, received_at_source=server）',
      e1['collected_at_source'] == 'device' and e1['received_at_source'] == 'server')
check('照片刚入库时画廊如实显示“展示未回执”',
      [p for p in get_json('/api/photos')['photos'] if p['name'] == f1][0]['displayed_at'] is None)
note('B) 板端没上报采集时间 → 就写 null + unknown，绝不用接收时间冒充')
r2 = upload(scene())
j2 = r2.get_json()
f2 = j2.get('filename')
e2 = A.ledger_find_any(filename=f2)
check('collected_at_ms = null 且无法计算的延迟也是 null',
      j2.get('collected_at_ms') is None and j2.get('upload_latency_ms') is None)
check('来源如实标注 unknown（不写 device、不写 server）',
      j2['timing_source']['collected_at'] == 'unknown', str(j2['timing_source']))
check('台账 collected_at = None / collected_at_source = unknown',
      e2['collected_at'] is None and e2['collected_at_source'] == 'unknown')
check('接收时间仍必有（服务器打点，与板端无关）',
      bool(e2['received_at']) and e2['received_at_ms'] == j2['received_at_ms'], e2['received_at'])
check('缺失采集时间 ≠ 把接收时间抄进采集字段（两个字段不同源）',
      e2['collected_at_ms'] != e2['received_at_ms'])


note('C) displayed_at：前端回执之后才有；三个差值分别可归因')
ack_ms = now_ms() + 40
r3 = post_json('/api/display_ack', {'filename': f1, 'request_id': rid1,
                                    'displayed_at_ms': ack_ms, 'client_time_ms': ack_ms - 15})
j3 = r3.get_json()
check('display_ack 命中台账（written=True，写回指定照片）',
      j3.get('written') is True and j3.get('photo') == f1, str(j3.get('photo')))
check('回执返回 displayed_at / received_at / clock_skew_ms 三件套',
      bool(j3['display']['displayed_at']) and bool(j3['display']['received_at'])
      and j3['display']['clock_skew_ms'] is not None,
      'skew=%sms' % j3['display']['clock_skew_ms'])
e1b = A.ledger_find_any(filename=f1)
check('台账 displayed_at 回填（source=front），采集/接收时间一个字节都没动',
      e1b['displayed_at_ms'] == ack_ms and e1b['displayed_at_source'] == 'front'
      and e1b['collected_at_ms'] == t0 - 1200 and e1b['received_at_ms'] == j['received_at_ms'])
ph = [p for p in get_json('/api/photos')['photos'] if p['name'] == f1][0]
check('画廊 display_latency_ms = 展示 - 接收（现算，分毫不差）',
      ph['display_latency_ms'] == ack_ms - j['received_at_ms'], '%sms' % ph['display_latency_ms'])
check('画廊三个时间同时可见且互不冒充',
      bool(ph['collected_at']) and bool(ph['received_at']) and bool(ph['displayed_at'])
      and ph['collected_at'] != ph['received_at'] and ph['received_at'] != ph['displayed_at'],
      '%s | %s | %s' % (ph['collected_at'], ph['received_at'], ph['displayed_at']))
check('回执只写回那一张（同一次采集的 request_id 没被串台）',
      A.ledger_find_any(filename=f2)['displayed_at'] is None)
note('D) /api/observation：一条采集 = 一次历史观测的完整对照（面板唯一数据源）')
ob = get_json('/api/observation?filename=' + f1)
po = ob['photo']
check('available + url 指向原图', po['available'] is True and po['url'].endswith(f1), str(po['url']))
check('三种时间齐全且逐项标注来源',
      bool(po['collected_at']) and bool(po['received_at']) and bool(po['displayed_at'])
      and po['collected_at_source'] == 'device' and po['received_at_source'] == 'server')
check('upload_latency / display_latency 都算得出来（延迟可归因）',
      po['upload_latency_ms'] == j['received_at_ms'] - j['collected_at_ms']
      and po['display_latency_ms'] == ack_ms - j['received_at_ms'],
      'up=%sms disp=%sms' % (po['upload_latency_ms'], po['display_latency_ms']))
check('timing_note 是逐项说明（不是一句话糊在一起）',
      isinstance(po.get('timing_note'), dict) and bool(po['timing_note'].get('collected_at')))
check('推理耗时单独列（week8 结果不算传感器观测）',
      'cost_ms' in (po.get('ai') or {}), 'engine=%s' % (po.get('ai') or {}).get('engine'))
check('同一份返回里同时带“当前状态”（观测 ≠ 状态）',
      all(k in ob for k in ('imu_state', 'camera_state', 'location_state', 'device_state',
                            'policy', 'display', 'timing', 'network_but_no_data')))
check('时间口径文案来自后端（collected_at / received_at / displayed_at 三行）',
      all(k in ob['timing'] for k in ('collected_at', 'received_at', 'displayed_at')))
ob_none = get_json('/api/observation?filename=photo_不存在.jpg')['photo']
check('查不到记录时如实 available=False，不编造任何数据',
      ob_none['available'] is False and bool(ob_none.get('note')), str(ob_none.get('note')))

note('E) IMU 源状态：no_data → online → stale(>5s) → offline(>10s)，阈值全部来自后端')
reset_imu()
st0 = get_json('/api/status')
check('从未收到真实采样 → no_data（不是 0s 的“新鲜”）',
      st0['imu_state']['status'] == 'no_data' and st0['imu_state']['age_sec'] is None,
      str(st0['imu_state']['status']))
check('阈值与常量同源：stale 5s / offline 10s',
      st0['imu_state']['stale_threshold_sec'] == A.IMU_STALE_SECONDS == 5.0
      and st0['imu_state']['offline_threshold_sec'] == A.IMU_OFFLINE_SECONDS == 10.0)
check('freshness_policy 与状态字段同源（前端只需读一处）',
      st0['freshness_policy']['imu_stale_sec'] == 5.0
      and st0['freshness_policy']['imu_offline_sec'] == 10.0
      and st0['freshness_policy']['device_window_sec'] == A.DEVICE_ONLINE_WINDOW)
ji = post_json('/api/device/upload_imu',
               {'x': 0.1, 'y': -0.2, 'z': 9.8, 'collected_at_ms': now_ms() - 300}).get_json()
check('真实 IMU 上报 → online（数据新鲜）', ji['imu_state']['status'] == 'online',
      'age=%ss' % ji['imu_state']['age_sec'])
check('每条采样带三种时间（collected_at 来自板端 / received_at 服务器）',
      bool(ji['collected_at_ms']) and bool(ji['received_at_ms']))
im = get_json('/api/imu_data')
check('/api/imu_data 每条采样补齐三时间字段 + received_at 字符串',
      all(('collected_at_ms' in s and 'received_at_ms' in s and 'displayed_at' in s
           and 'received_at' in s) for s in im['history']))
check('/api/imu_data 同时给 imu_state + 阈值 + 时间口径',
      im['imu_state']['status'] == 'online' and im['stale_threshold_sec'] == 5.0
      and im['offline_threshold_sec'] == 10.0 and 'collected_at' in im['timing'])
check('实时流里带 displayed_at 回执（第三种时间的来源）', im['display']['displayed_at'] is not None)
check('样本计数只算真实采样（排除 SIM 预热点，明示字段）',
      im['imu_state']['samples'] >= 1 and im['imu_state']['exclude_simulated'] is True)

reset_imu(samples=2, last_ago=6.2)          # 真实采样停在 6.2s 前
st1 = get_json('/api/status')
check('age > 5s → stale 黄底“数据陈旧”，不许做成 online',
      st1['imu_state']['status'] == 'stale' and st1['imu_state']['age_sec'] >= 6,
      'age=%ss' % st1['imu_state']['age_sec'])
check('陈旧数据仍如实给出 last_time（标注它，而不是藏起来）',
      bool(st1['imu_state']['last_time']), str(st1['imu_state']['last_time']))
check('网络连通但传感器无新数据 → 明示文案（不伪装成在线）',
      st1['network_but_no_data'] == A.OBSERVATION_NET_NO_DATA, str(st1['network_but_no_data']))
check('设备心跳此刻仍在线（问题定位在“传感器没数据”，不是网络）',
      st1['device_state']['online'] is True)
im1 = get_json('/api/imu_data')
check('/api/imu_data 同步为 stale，并给 freshness / network_but_no_data',
      im1['imu_state']['status'] == 'stale' and im1['freshness'] == 'stale'
      and im1['network_but_no_data'] == A.OBSERVATION_NET_NO_DATA)

reset_imu(samples=2, last_ago=12.5)
st2 = get_json('/api/status')
check('age > 10s → offline 红底“数据丢失/设备离线”', st2['imu_state']['status'] == 'offline',
      'age=%ss' % st2['imu_state']['age_sec'])
check('策略文案就是“数据丢失/设备离线”',
      st2['freshness_policy']['offline_note'] == '数据丢失/设备离线')
with A.imu_lock:                        # 混进一条模拟预热点：不能刷新观测年龄
    A.imu_history.append({'t': time.time(), 'ax': 0.0, 'ay': 0.0, 'az': 9.8, 'source': 'simulated'})
st3 = get_json('/api/status')
check('SIM 预热点不参与年龄计算（仍是 offline，不因“有新点”变绿）',
      st3['imu_state']['status'] == 'offline', str(st3['imu_state']['status']))
check('sensor_states 一屏汇总（imu/camera/location/device 各自独立）',
      st3['sensor_states']['imu'] == 'offline' and st3['sensor_states']['device'] == 'online'
      and st3['sensor_states']['camera'] in ('ready', 'capturing', 'fail'), str(st3['sensor_states']))
note('F) 板端上报 IMU 故障 → fail（不装成在线）；新采样到达自动解除')
jf = post_json('/api/device/upload_imu', {'fail': True, 'detail': 'QMA6100P 无响应'}).get_json()
check('fail=true → imu_state.status = fail', jf['imu_state']['status'] == 'fail',
      str(jf['imu_state'].get('hint')))
stf = get_json('/api/status')
check('失败原因如实带出（板端给了细节就显示细节）',
      stf['imu_state']['status'] == 'fail' and 'QMA6100P' in (stf['imu_state']['hint'] or ''),
      str(stf['imu_state']['hint']))
check('fail 与 stale/offline 是三种不同判定（各源独立，不互相覆盖）',
      stf['sensor_states']['imu'] == 'fail')
reset_imu(samples=1, last_ago=0.3)
jok = get_json('/api/status')
check('重新收到真实采样 → 自动解除 fail 回到 online',
      jok['imu_state']['status'] == 'online', str(jok['imu_state']['status']))


note('G) 设备心跳独立判定：网络一停就红，但不牵连传感器源')
with A.lock:
    A.device_info['last_seen'] = time.time() - (A.DEVICE_ONLINE_WINDOW + 20)
stg = get_json('/api/status')
check('心跳超窗 → device_state.online=False 且 age 如实给出',
      stg['device_state']['online'] is False and stg['device_state']['age_sec'] >= A.DEVICE_ONLINE_WINDOW,
      'age=%.1fs' % stg['device_state']['age_sec'])
check('sensor_states.device = offline（现算，不停留在“最后一次在线”）',
      stg['sensor_states']['device'] == 'offline' and stg['camera_state']['locked'] is False)
check('IMU 源仍按自己的观测判定（设备离线也不改写成它的状态）',
      stg['imu_state']['status'] == 'online', str(stg['imu_state']['status']))
check('week1~9 兼容字段与 device_state 同源（不许两套真相）',
      stg['device_online'] is False and stg['device_offline'] is True
      and stg['device_online'] == stg['device_state']['online'])
check('设备离线时 policy 文案仍来自同一份策略',
      stg['freshness_policy']['device_window_sec'] == A.DEVICE_ONLINE_WINDOW)
with A.lock:
    A.device_info['last_seen'] = time.time()
A._set_imu_fail(False)
note('H) 摄像头：事件源没有“几秒没画面”的阈值；失败与陈旧分开')
stc = get_json('/api/status')
cs = stc['camera_state']
check('camera_state.status ∈ ready/capturing/fail', cs['status'] in ('ready', 'capturing', 'fail'),
      str(cs['status']))
check('摄像头是事件源：stale_threshold_sec 为 null（没有“几秒没数据”的阈值可套）',
      cs['stale_threshold_sec'] is None)
check('成功采集过 → has_frame=True 且 last_time 非空',
      cs['has_frame'] is True and bool(cs['last_time']), str(cs['last_time']))
check('“没拍”与“拍失败”分开记录（last_fail_time / fail_reason 各自独立）',
      'last_fail_time' in cs and 'fail_reason' in cs and cs['last_fail_time'] is None)
check('相机状态与 week7 采集状态机同源（capture_state 原样带出，不做第二套真相）',
      cs['capture_state'] == A.task_state['status'], str(cs['capture_state']))

set_task('COLLECTING', request_id='cap_w10_fail', task_id='t_fail')
fe = A._capture_failure('timeout', '设备超时（未在超时窗口内回传画面）',
                        'cap_w10_fail', 't_fail', 'web', now_ms(), collected_ms=now_ms() - 800)
stc2 = get_json('/api/status')
check('采集失败 → camera_state.status=fail + fail_reason 写明原因',
      stc2['camera_state']['status'] == 'fail' and bool(stc2['camera_state']['fail_reason']),
      str(stc2['camera_state']['fail_reason']))
check('失败时间单独记录：last_fail_time 非空，last_time 仍是最后一次成功',
      bool(stc2['camera_state']['last_fail_time']) and bool(stc2['camera_state']['last_time']))
check('失败记录也带三种时间（collected_at 来自板端 / received_at 服务器 / displayed_at 初始 null）',
      fe['collected_at_ms'] is not None and fe['received_at_ms'] is not None
      and fe['displayed_at'] is None)
check('失败记录在画廊里同样可溯源（request_id + collected_at 都在）',
      any(x['request_id'] == 'cap_w10_fail' and x['collected_at']
          for x in get_json('/api/photos')['photos']))
check('失败记录同样走 no_fix 位置规则（latitude 严格 None，绝不用历史位置）',
      fe['location_fix'] is False and fe['location_latitude'] is None)
note('I) 边界用例①：照片已拍但本次无位置 → no_fix；历史位置只作参考，绝不顶替')
set_task('ACCEPTED', request_id='cap_w10_bind', task_id='t_bind')
loc_ms = now_ms() - 500
jl = post_json('/api/device/upload_location',
               {'fix': True, 'latitude': 31.2304, 'longitude': 121.4737, 'satellites': 9,
                'collected_at_ms': loc_ms, 'request_id': 'cap_w10_bind'}).get_json()
check('fix=true → 本次有位置：location_state.status=online + fix=True + request_id 绑定',
      jl['location_state']['status'] == 'online' and jl['location_state']['fix'] is True
      and jl['location_state']['request_id'] == 'cap_w10_bind', str(jl['location_state']['status']))
check('fix=true 时不给 no_fix 文案（有位置就不需要兜底说明）', jl['note'] is None)
check('位置观测同样有三种时间（collected_at 来自板端 / received_at 服务器）',
      bool(jl['location_state']['collected_at']) and bool(jl['location_state']['received_at']))
jb = upload(scene(), collected_at_ms=loc_ms - 50).get_json()
check('同 request_id 的采集拿到本次位置（绑定成功）',
      jb['location_fix'] is True and jb['location']['latitude'] == 31.2304)
eb = A.ledger_find_any(filename=jb['filename'])
check('台账记录本次位置 + 本次 request_id（可溯源到哪次采集的定位）',
      eb['location_fix'] is True and eb['location_request_id'] == 'cap_w10_bind'
      and eb['location_latitude'] == 31.2304)

set_task('ACCEPTED', request_id='cap_w10_nofix', task_id='t_nofix')
jn = post_json('/api/device/upload_location', {'fix': False, 'request_id': 'cap_w10_nofix'}).get_json()
check('fix=false → no_fix 文案（照片已拍，但本次无位置数据）',
      jn['note'] == A.OBSERVATION_NO_FIX_NOTE, str(jn['note']))
check('no_fix 时当前状态：fix=False 且 latitude/longitude 严格为 None',
      jn['location_state']['fix'] is False and jn['location_state']['latitude'] is None
      and jn['location_state']['longitude'] is None)
check('历史位置单独保留（可参考，但标着“不代表本次”）',
      jn['location_state']['historical']['available'] is True
      and jn['location_state']['historical']['latitude'] == 31.2304
      and '不代表本次' in (jn['location_state']['historical']['note'] or ''),
      str(jn['location_state']['historical']['note']))
jnf = upload(scene()).get_json()
check('本次采集 photos 侧 location_fix=False', jnf['location_fix'] is False)
check('本次采集经纬度严格为 null（不用历史位置顶替）',
      jnf['location']['latitude'] is None and jnf['location']['longitude'] is None)
check('位置说明就是后端常量文案（前后端同一句话）',
      jnf['location_note'] == A.OBSERVATION_NO_FIX_NOTE, str(jnf['location_note']))
check('历史位置只出现在 historical_location 里且带“不代表本次”标注',
      jnf['location']['historical_location']['available'] is True
      and '不代表本次' in (jnf['location']['historical_location']['note'] or ''))
enf = A.ledger_find_any(filename=jnf['filename'])
check('台账同规则：本次 lat/lon = None，历史位置另存一份',
      enf['location_latitude'] is None and enf['location_longitude'] is None
      and enf['location_historical_available'] is True
      and enf['location_historical_latitude'] == 31.2304)
obf = get_json('/api/observation?filename=' + jnf['filename'])['photo']
check('对照面板把“本次无位置”和“历史位置”分开显示（不会看串）',
      obf['location']['fix'] is False and obf['location']['latitude'] is None
      and obf['location']['historical_location']['latitude'] == 31.2304)
gal = [p for p in get_json('/api/photos')['photos'] if p['name'] == jnf['filename']][0]
check('画廊里也无处“借”历史位置（本次经纬度为 null，历史位置独立字段）',
      gal['location_fix'] is False and gal['location']['latitude'] is None
      and gal['historical_location']['latitude'] == 31.2304
      and gal['historical_location']['available'] is True)
fl = post_json('/api/device/upload_location', {'fail': True, 'detail': '定位模块无响应'}).get_json()
check('定位模块故障 → location_state.status=fail（与 no_fix 区分开）',
      fl['location_state']['status'] == 'fail' and fl['location_state']['fail'] is True,
      str(fl['location_state'].get('fail_detail')))
post_json('/api/device/upload_location',
          {'fix': True, 'latitude': 31.2305, 'longitude': 121.4738,
           'collected_at_ms': now_ms(), 'request_id': 'cap_w10_bind2'})
stfix = get_json('/api/status')
check('再次成功定位 → 故障自动解除回 online', stfix['location_state']['status'] == 'online',
      str(stfix['location_state']['status']))
check('location_state 的阈值也来自同一份策略（30s 陈旧 / 120s 丢失）',
      stfix['location_state']['stale_threshold_sec'] == A.LOCATION_STALE_SECONDS
      and stfix['location_state']['offline_threshold_sec'] == A.LOCATION_OFFLINE_SECONDS
      and stfix['freshness_policy']['location_stale_sec'] == A.LOCATION_STALE_SECONDS)
note('J) 前端：观测 vs 状态分离的界面元素与接口都在（静态检查 index.html）')
html = open(os.path.join(ROOT, 'server', 'templates', 'index.html'), encoding='utf-8').read()
ui = [
    ('设备状态里的“数据新鲜度”卡片容器', 'id="fresh_grid"'),
    ('新鲜度策略 pill（阈值文案来自后端）', 'id="fresh_policy_pill"'),
    ('展示时间回执行（displayed_at）', 'id="fresh_display_ack"'),
    ('“网络连通但无数据”提示条', 'id="fresh_net_nodata"'),
    ('IMU 卡片新鲜度行', 'id="imu_fresh_line"'),
    ('IMU“网络连通但无数据”提示', 'id="imu_net_nodata"'),
    ('原始数据观测对照弹窗', 'id="obs_mask"'),
    ('对照面板渲染函数', 'function renderObsPanel('),
    ('对照面板打开入口（按钮）', 'openObsPanel('),
    ('展示回执上报函数', 'function reportDisplayAck('),
    ('回执自动上报 + 去重', 'function maybeReportDisplay('),
    ('新鲜度渲染函数（读后端 policy）', 'function renderFreshness('),
    ('IMU 新鲜度渲染函数', 'function renderImuFreshness('),
    ('观测接口 /api/observation', '/api/observation'),
    ('回执接口 /api/display_ack', '/api/display_ack'),
]
for label, token in ui:
    check('前端有：' + label, token in html)
check('前端三个时间字段都渲染（collected_at / received_at / displayed_at）',
      all(t in html for t in ('collected_at', 'received_at', 'displayed_at')))
check('前端阈值不写死：读后端 policy 与 *_threshold_sec',
      'freshness_policy' in html and 'stale_threshold_sec' in html and 'imu_stale_sec' in html)
check('前端文案与后端策略同源（stale_note / offline_note / no_fix_note 都从 policy 取）',
      all(t in html for t in ('stale_note', 'offline_note', 'no_fix_note')))
check('前端“已展示”延迟用后端字段，不自己瞎算',
      'display_latency_ms' in html and 'upload_latency_ms' in html)
check('前端对 no_fix 边界有独立展示（历史位置与本次分开）',
      'historical_location' in html and 'no_fix' in html)
check('前端仍只连本机后端接口（没有外部域名）',
      'http://' not in html.replace('http://localhost', '').replace('http://127.0.0.1', ''))

print('\n' + '=' * 62)
passed = sum(1 for _, ok, _ in results if ok)
failed = [label for label, ok, _ in results if not ok]
print('用例: %d   PASS: %d   FAIL: %d' % (len(results), passed, len(failed)))
for label in failed:
    print('  FAIL → ' + label)
print('RESULT: ' + ('ALL PASS' if not failed else 'HAS FAILURES'))
shutil.rmtree(SANDBOX, ignore_errors=True)
sys.exit(1 if failed else 0)