# week14 断网感知 / 本地缓存队列 / 恢复后补传（本地已保存 ⇄ 远端待接收）
# 用法： D:\Anaconda3\python.exe _week14_test.py
# 原理：与 week9~week12 同款沙箱 —— 把 server/app.py 复制进独立目录（自带空 photos/ 与空台账），
#       import 后用 Flask test_client() 打接口 + 直接查内存队列 / 离线队列 JSON，
#       绝不绑定端口、绝不写入真实数据。
import io
import json
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week14_sandbox')
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(os.path.join(SANDBOX, 'server'))
os.makedirs(os.path.join(SANDBOX, 'photos'))
shutil.copy(os.path.join(ROOT, 'server', 'app.py'), os.path.join(SANDBOX, 'server', 'app.py'))
shutil.copytree(os.path.join(ROOT, 'server', 'templates'), os.path.join(SANDBOX, 'server', 'templates'))
with open(os.path.join(SANDBOX, 'server', 'photos_ledger.json'), 'w', encoding='utf-8') as f:
    f.write('[]')

sys.path.insert(0, os.path.join(SANDBOX, 'server'))
import app as A          # noqa: E402

print('== 沙箱 ==')
print('  UPLOAD_FOLDER =', A.UPLOAD_FOLDER)
print('  LEDGER_FILE   =', A.LEDGER_FILE)
print('  QUEUE_FILE    =', A.QUEUE_FILE)
assert SANDBOX in A.UPLOAD_FOLDER and SANDBOX in A.LEDGER_FILE and SANDBOX in A.QUEUE_FILE, \
    '沙箱隔离失败，中止'
print('  默认网络状态 NETWORK_SIMULATED_OFFLINE = %s · 补传步进 %.2fs · 队列保留 %d 条'
      % (A.NETWORK_SIMULATED_OFFLINE, A.NET_RESTORE_STEP_SECONDS, A.NET_QUEUE_HISTORY))

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


def scene(kind='green', size=(320, 240)):
    """合成真实可解码的场景图：dark=遮挡(灰度极低) / green=正常彩色场景。"""
    rng = np.random.default_rng(11)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    if kind == 'dark':
        a[:] = 15
        a += rng.normal(0, 4, (h, w, 3))
    else:
        a[..., 1] = 120 + rng.normal(0, 16, (h, w))
        a[..., 0] = 55 + rng.normal(0, 10, (h, w))
        a[..., 2] = 50 + rng.normal(0, 10, (h, w))
    buf = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype('uint8')).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def upload(data, name='photo.jpg', collected_ms=None):
    form = {'image': (io.BytesIO(data), name), 'trigger': 'web'}
    if collected_ms is not None:
        form['collected_at_ms'] = str(collected_ms)
    return client.post('/api/device/upload_photo', data=form, content_type='multipart/form-data')


def post_json(url, payload):
    return client.post(url, data=json.dumps(payload), content_type='application/json')


def get_json(url):
    return client.get(url).get_json()


def net(**kw):
    return get_json('/api/network/status' + (('?' + '&'.join('%s=%s' % kv for kv in kw.items())) if kw else ''))


def set_offline(off):
    """手动模拟断网 / 恢复网络（与前端按钮同一条接口）。"""
    return post_json('/api/network/toggle', {'offline': bool(off)})


def photo(name):
    for p in get_json('/api/photos')['photos']:
        if p.get('name') == name:
            return p
    return None


def queue_doc():
    with open(A.QUEUE_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def pending_items():
    with A.network_lock:
        return [dict(it) for it in A.network_state['pending']]


def delivered_items(mode=None):
    with A.network_lock:
        out = [dict(it) for it in A.network_state['delivered']]
    return [it for it in out if (mode is None or it.get('mode') == mode)]


def fixture(request_id, collected_ms, ok=False):
    """直接往台账塞一条采集结果（走同一条 ledger_add_attempt 出口 → 自动打投递状态）。"""
    return A.ledger_add_attempt(request_id, None, 'web', ok=ok, reason=None if ok else 'fixture',
                                detail='week14 排序夹具', ts_ms=int(collected_ms or 0) + 1,
                                collected_ms=collected_ms, received_ms=int(collected_ms or 0) + 1)

note('A) 启动状态：默认在线 · 队列文件已建立 · 三个接口可用')
check('默认 NETWORK_SIMULATED_OFFLINE=False（系统变量可覆盖）', A.NETWORK_SIMULATED_OFFLINE is False)
check('首次启动即把本地队列落盘（offline_queue.json 真实存在）', os.path.exists(A.QUEUE_FILE),
      os.path.basename(A.QUEUE_FILE))
doc0 = queue_doc()
check('队列文件结构 = {version, pending, delivered}', doc0.get('version') == 1
      and isinstance(doc0.get('pending'), list) and isinstance(doc0.get('delivered'), list),
      'pending=%d delivered=%d' % (len(doc0.get('pending') or []), len(doc0.get('delivered') or [])))
st0 = net()
check('/api/network/status 形状与口径（status=ok / online / pending_count / mode / policy）',
      st0.get('status') == 'ok' and st0.get('online') is True and st0.get('pending_count') == 0
      and st0.get('mode') == 'online_direct' and (st0.get('policy') or {}).get('env_var') == 'NETWORK_SIMULATED_OFFLINE',
      '%s / %s' % (st0.get('mode_label'), (st0.get('policy') or {}).get('queue_file')))
check('队列与台账分开存（photos_ledger.json ≠ offline_queue.json）',
      (st0.get('storage') or {}).get('file') == 'offline_queue.json'
      and os.path.basename(A.LEDGER_FILE) == 'photos_ledger.json')
check('compact 只回轻量快照（不带 pending / events 明细）',
      'pending' not in net(compact=1) and 'events' not in net(compact=1)
      and net(compact=1).get('pending_count') == 0)
check('/api/status 带 network 轻量快照 + network_policy（前端顶部胶囊用）',
      isinstance(get_json('/api/status').get('network'), dict)
      and 'collected_at' in (get_json('/api/status').get('network_policy') or {}).get('sort_by', ''),
      str((get_json('/api/status').get('network') or {}).get('pill_label')))


note('B) 在线直传：采集结果标记 delivered（远端已接收），不入队')
t1 = int(time.time() * 1000)
j1 = upload(scene('green'), collected_ms=t1).get_json()
f1 = j1.get('filename')
p1 = photo(f1)
check('在线：台账条目 delivery_status=delivered / mode=online_direct / delivered_at 有值',
      p1.get('delivery_status') == 'delivered' and p1.get('delivery_mode') == 'online_direct'
      and bool(p1.get('delivered_at')) and p1.get('pending_upload') is False,
      '%s · %s' % (p1.get('delivery_label'), p1.get('delivered_at')))
check('在线：投递时间 = 服务器接收时间（delivered_at_ms == received_at_ms）',
      p1.get('delivered_at_ms') == p1.get('received_at_ms'),
      '%s / %s' % (p1.get('delivered_at_ms'), p1.get('received_at_ms')))
check('在线：队列里没有待发送数据（pending_count=0）', net().get('pending_count') == 0)
check('在线：已送达记录登记了“在线直传”（mode=direct）',
      any(it.get('mode') == 'direct' for it in delivered_items()))


note('C) 断网：接收到的数据【先本地保存 + 进本地队列】，标记 pending_upload')
r_off = set_offline(True)
check('/api/network/toggle 断网：changed=True / offline=True / 文案说明本地已保存',
      r_off.status_code == 200 and r_off.get_json().get('offline') is True
      and r_off.get_json().get('changed') is True and '本地队列' in (r_off.get_json().get('msg') or ''),
      str(r_off.get_json().get('msg')))
check('断网时 LAN 不受影响：设备心跳/在线状态照旧（本地仍能收到板端上传）',
      get_json('/api/status').get('device_online') is True)
t_a = t1 - 3000      # 先上传（板端采集时间较晚）
t_b = t1 - 5000      # 后上传（板端采集时间更早）→ 补传时必须排在前面（乱序夹具）
j2 = upload(scene('green'), collected_ms=t_a).get_json()
j3 = upload(scene('green'), collected_ms=t_b).get_json()
f2, f3 = j2.get('filename'), j3.get('filename')
p2, p3 = photo(f2), photo(f3)
check('断网：图片仍照常落盘（本地已保存，画廊可见原图）',
      os.path.exists(os.path.join(A.UPLOAD_FOLDER, f2)) and p2.get('status') == 'stored')
check('断网：台账条目 delivery_status=pending_upload / queued_at 有值 / delivered_at 为空',
      p2.get('delivery_status') == 'pending_upload' and bool(p2.get('queued_at'))
      and p2.get('delivered_at') is None and p2.get('pending_upload') is True,
      '%s · 排队 %s' % (p2.get('delivery_label'), p2.get('queued_at')))
check('断网：投递说明写清“本地已保存 · 远端待接收 + 恢复后按原始采集时间补传”',
      '本地已保存' in (p2.get('delivery_note') or '') and '按原始采集时间' in (p2.get('delivery_note') or ''))
n2 = net()
check('断网：/api/network/status 报出待发送数量与队列明细', n2.get('pending_count') == 2
      and len(n2.get('pending') or []) == 2 and n2.get('offline') is True,
      '待发送 %s 条' % n2.get('pending_count'))
check('断网：队列条目带 request_id / 原始采集时间 / 排队时间 / 尝试次数（可逐条审计）',
      all(it.get('request_id') and it.get('queued_at') and it.get('order_at_ms') for it in n2['pending'])
      and all(it.get('order_source') == 'device' for it in n2['pending']))
check('断网：week7~week12 判定不变（灰度/遮挡照算，只是投递状态不同）',
      p2.get('avg_gray') is not None and p2.get('status') == 'stored')
check('断网：队列已落盘（pending 2 条写进 offline_queue.json）',
      len(queue_doc().get('pending') or []) == 2)
A.net_track_delivery(A.ledger_find_any(filename=f2))      # 同一条结果再次入库 → 不得重复计数
check('断网：同一 request_id 重复入库不重复计数（只累加遇到次数）',
      net().get('pending_count') == 2
      and max(int(it.get('attempts') or 0) for it in pending_items()) >= 2,
      'attempts=%s' % [it.get('attempts') for it in pending_items()])
mid = A.net_load()
check('重启不丢：net_load() 从磁盘读回队列（pending 仍在）', mid.get('pending') == 2,
      'pending=%s delivered=%s' % (mid.get('pending'), mid.get('delivered')))

note('D) 失败的采集同样要有投递结论（本地已记账 · 远端待接收）')
r_empty = upload(b'\x00' * 40)                  # <500B 空帧 → 400，但台账仍记一条 failed
check('断网：空帧（<500B）照旧 400 拒绝，不会假装成功', r_empty.status_code == 400,
      str(r_empty.get_json().get('error'))[:60])
failed_p = [p for p in get_json('/api/photos')['photos'] if p.get('status') == 'failed']
check('断网：失败记录也带 delivery_status=pending_upload（远端待接收）',
      bool(failed_p) and failed_p[0].get('pending_upload') is True,
      '%s' % (failed_p[0].get('delivery_label') if failed_p else '--'))
check('断网：失败记录一样进了本地队列（待发送 +1）', net().get('pending_count') == 3,
      '待发送 %s 条' % net().get('pending_count'))


note('E) 恢复网络：后台线程按【原始采集时间】升序补传 + 逐条记录补传时间')
before = pending_items()
expected = [it['request_id'] for it in sorted(
    before, key=lambda x: (x.get('collected_at_ms') or x.get('queued_at_ms') or 0, x['seq']))]
r_on = set_offline(False)
j_on = r_on.get_json()
check('恢复网络接口：offline=False / changed=True / restore_started=True',
      r_on.status_code == 200 and j_on.get('offline') is False and j_on.get('changed') is True
      and j_on.get('restore_started') is True, str(j_on.get('msg')))
check('确实启动了【后台线程】补传（threading.Thread name=net-restore · daemon）',
      A._net_restore_thread is not None and A._net_restore_thread.name == 'net-restore'
      and A._net_restore_thread.daemon is True)
check('补传进度对前端可见（restore.total = 待发送条数）',
      (j_on.get('restore') or {}).get('total') == len(before),
      'total=%s' % (j_on.get('restore') or {}).get('total'))
check('后台补传线程正常结束（net_restore_wait 通过）', A.net_restore_wait(20) is True)
after = net()
check('补传完成：待发送归零（pending_count=0）', after.get('pending_count') == 0,
      '待发送 %s' % after.get('pending_count'))
sent = [it for it in (after.get('recent_delivered') or []) if it.get('mode') == 'restore']
sent_ids = [it.get('request_id') for it in reversed(sent)]          # 反转为实际发送顺序
check('补传顺序 = 原始采集时间升序（乱序入队也按采集时间排）', sent_ids == expected,
      '顺序 %s' % sent_ids)
check('每条都记录了补传时间（uploaded_at_ms ≥ 排队时间，且可读文本非空）',
      all(it.get('uploaded_at_ms') >= it.get('queued_at_ms') for it in sent)
      and all(it.get('uploaded_at') for it in sent),
      '补传时间 %s' % [it.get('uploaded_at') for it in sent])
check('补传是真实重读本地副本（照片 resent_bytes = 文件大小 > 0）',
      all(it.get('resent_bytes') == it.get('size') for it in sent if it.get('kind') == 'photo')
      and all(it.get('resent_bytes') > 0 for it in sent if it.get('kind') == 'photo'))
p2_after = photo(f2)
check('台账回写：补传后的条目 delivery_mode=restore / delivered_at 有值 / 说明含“补传”',
      p2_after.get('delivery_status') == 'delivered' and p2_after.get('delivery_mode') == 'restore'
      and bool(p2_after.get('delivered_at')) and '补传' in (p2_after.get('delivery_note') or ''),
      '%s · %s' % (p2_after.get('delivered_label') or p2_after.get('delivery_label'), p2_after.get('delivered_at')))
rest_e = after.get('restore') or {}
check('补传结论：last_result=done · label 含“补传完成” · order_note 说明按采集时间升序',
      rest_e.get('last_result') == 'done' and '补传完成' in rest_e.get('label', '')
      and '升序' in rest_e.get('order_note', ''), '%s / %s' % (rest_e.get('label'), rest_e.get('order_note')))
kinds = [e.get('kind') for e in (after.get('events') or [])]
check('事件日志完整记录“断网 / 恢复 / 补传”：offline_enter + offline_exit + restore_start + restore_item + restore_done',
      all(k in kinds for k in ('offline_enter', 'offline_exit', 'restore_start', 'restore_item', 'restore_done')),
      str(sorted(set(kinds))))
check('补传事件写明补传时间（“补传时间 …”）',
      any('补传时间' in (e.get('detail') or '') for e in (after.get('events') or [])))


note('F) 板端没上报采集时间 → 用本地排队时间兜底参与排序，并如实标注来源')
set_offline(True)
fixture('cap_no_collect', None)                 # ledger_add_attempt 出口会自动打投递状态 → 进队列
fx_items = [it for it in (net().get('pending') or []) if it.get('request_id') == 'cap_no_collect']
check('无采集时间的条目：order_source=queue_time，文案写明“兜底排序”',
      bool(fx_items) and fx_items[0].get('order_source') == 'queue_time'
      and '兜底' in (fx_items[0].get('order_source_label') or ''),
      str(fx_items[0].get('order_source_label')) if fx_items else '--')
check('前端能拿到“这条为什么排在前面”的依据（order_at / order_source_label 都在）',
      bool(fx_items) and bool(fx_items[0].get('order_at')) and bool(fx_items[0].get('order_source_label')))
set_offline(False)
A.net_restore_wait(20)
check('补传完成时 order_note 如实说明“有条目用排队时间兜底”',
      '兜底' in (net().get('restore') or {}).get('order_note', ''),
      str((net().get('restore') or {}).get('order_note')))


note('G) 本地副本已被清理 → 如实报“未送达(missing_local)”，记录保留、绝不假装送达')
set_offline(True)
j4 = upload(scene('green'), collected_ms=t1 - 8000).get_json()
f4 = j4.get('filename')
os.remove(os.path.join(A.UPLOAD_FOLDER, f4))    # 模拟“只保留 50 张”策略把本地副本清掉
set_offline(False)
A.net_restore_wait(20)
st_g = net()
check('补传时本地副本缺失 → 队列里留下 missing_local（stuck_count≥1）',
      st_g.get('stuck_count') >= 1 and any(it.get('status') == 'missing_local' for it in st_g.get('stuck')),
      str([it.get('error') for it in st_g.get('stuck')])[:120])
check('未送达的条目仍在队列（绝不静默丢弃）', st_g.get('pending_count') == 0 and st_g.get('stuck_count') >= 1)
check('台账如实标为 missing_local（不显示“已接收”）', (photo(f4) or {}).get('delivery_status') == 'missing_local',
      str((photo(f4) or {}).get('delivery_note'))[:80])
check('补传结论 = partial，label 明确写出“N 条未送达（本地副本已清理）”',
      (st_g.get('restore') or {}).get('last_result') == 'partial'
      and '未送达' in (st_g.get('restore') or {}).get('label', ''),
      str((st_g.get('restore') or {}).get('label')))

note('H) 空队列 / 人工补传：明确 no-op，不编造补传记录')
set_offline(True)
r_noop = set_offline(False).get_json()
check('恢复网络但队列里没有待发送条目 → restore_started=False，文案说明“队列为空”',
      r_noop.get('restore_started') is False and '队列为空' in (r_noop.get('msg') or ''),
      str(r_noop.get('msg')))
sync_e = post_json('/api/network/restore', {'sync': True}).get_json()
check('人工补传（空队列）→ result=empty，label 明确写“队列为空，无需补传”',
      sync_e.get('result') == 'empty' and (sync_e.get('restore') or {}).get('last_result') == 'empty'
      and '队列为空' in (sync_e.get('restore') or {}).get('label', ''),
      str((sync_e.get('restore') or {}).get('label')))
check('未送达(missing_local)的条目不会被当成“待发送”反复补传',
      sync_e.get('pending_count') == 0 and (sync_e.get('restore') or {}).get('total') == 0)


note('I) 边界与系统变量：非法入参 400 / 断网时拒绝补传 409 / 环境变量可模拟断网')
r_bad = post_json('/api/network/toggle', {'action': 'nonsense'})
check('未知 action → 400（不猜用户意图）',
      r_bad.status_code == 400 and 'offline' in (r_bad.get_json().get('msg') or ''),
      str(r_bad.get_json().get('msg')))
set_offline(True)
r_rej = post_json('/api/network/restore', {})
check('断网时仍要求补传 → 409（先恢复网络）',
      r_rej.status_code == 409 and r_rej.get_json().get('offline') is True, str(r_rej.get_json().get('msg')))
check('断网时 net_start_restore 直接拒绝（绝不越权补传）', A.net_start_restore('test')[0] is False)
set_offline(False)
check('toggle 不带参数 = 翻转当前状态（前端开关按钮用）',
      set_offline(True).get_json().get('offline') is True
      and post_json('/api/network/toggle', {}).get_json().get('offline') is False)
r_str = post_json('/api/network/toggle', {'offline': 'false'})
check('offline 传字符串 "false" 也按布尔解析（不误判成 True）', r_str.get_json().get('offline') is False)

ENVBOX = os.path.join(ROOT, '_week14_sandbox_env')
shutil.rmtree(ENVBOX, ignore_errors=True)
os.makedirs(os.path.join(ENVBOX, 'server'))
os.makedirs(os.path.join(ENVBOX, 'photos'))
shutil.copy(os.path.join(ROOT, 'server', 'app.py'), os.path.join(ENVBOX, 'server', 'app.py'))
with open(os.path.join(ENVBOX, 'server', 'photos_ledger.json'), 'w', encoding='utf-8') as f:
    f.write('[]')
import subprocess          # noqa: E402  （仅用于“系统变量启动即断网”的隔离验证）
_env = dict(os.environ, NETWORK_SIMULATED_OFFLINE='1', PYTHONIOENCODING='utf-8')
_code = ("import sys; sys.path.insert(0, r'%s'); import app as B; "
         "print('OFFLINE=%%s' %% B.NETWORK_SIMULATED_OFFLINE); "
         "print('MODE=%%s' %% B.net_public(compact=True)['mode']); "
         "print('PENDING=%%s' %% B.net_public(compact=True)['pending_count']); "
         "print('FILE=%%s' %% __import__('os').path.basename(B.QUEUE_FILE))"
         % os.path.join(ENVBOX, 'server'))
_out = subprocess.run([sys.executable, '-c', _code], capture_output=True, text=True,
                      env=_env, cwd=ENVBOX)
_stdout = _out.stdout or ''
check('系统变量 NETWORK_SIMULATED_OFFLINE=1 → 进程启动即处于断网状态（mode=offline_cache）',
      'OFFLINE=True' in _stdout and 'MODE=offline_cache' in _stdout and 'FILE=offline_queue.json' in _stdout,
      (_stdout.strip() + ' | ' + (_out.stderr or '')[-160:]).replace('\n', ' / '))


note('J) 只读保障：连续轮询不改写队列文件，也不凭猜测编造数据')
w_before = net().get('storage', {}).get('writes')
m_before = os.path.getmtime(A.QUEUE_FILE)
for _ in range(3):
    net(compact=1)
    net()
check('连续读取（含 compact）不触发队列写盘（writes 不变 · 文件 mtime 不变）',
      net().get('storage', {}).get('writes') == w_before and os.path.getmtime(A.QUEUE_FILE) == m_before,
      'writes=%s' % w_before)
check('status=ok 且口径字段齐备（前端据此渲染，不自己解释）',
      all(k in net() for k in ('online', 'offline', 'mode_label', 'pill_label', 'pending_count',
                               'restore', 'events', 'policy', 'storage', 'counters')))

note('K) 回归：断网只改“投递状态”，绝不改 week7~week12 的判定 / 偏好 / 上下文')


def reset_prompt():
    with A.prompt_lock:
        A.prompt_gate.update({'cooldown_until': 0.0, 'last_action': None, 'last_action_ts_ms': None,
                              'last_request_id': None, 'last_prompt_id': None, 'suppressed': 0,
                              'suppressed_ids': set(), 'suppressed_last': None, 'asked': {}, 'handled': {}})


set_offline(False)
reset_prompt()
j_dark_on = upload(scene('dark'), collected_ms=t1 - 9000).get_json()      # 在线采一张遮挡图
ask_on = post_json('/api/prompt_check', {'request_id': j_dark_on.get('request_id'),
                                         'filename': j_dark_on.get('filename')}).get_json()
set_offline(True)
reset_prompt()
j_dark_off = upload(scene('dark'), collected_ms=t1 - 9500).get_json()     # 断网采同一场景
f_dark = j_dark_off.get('filename')
ask_off = post_json('/api/prompt_check', {'request_id': j_dark_off.get('request_id'),
                                          'filename': f_dark}).get_json()
check('同一场景：在线 / 离线的遮挡判定与主动询问结论完全一致（判定只看画面，不看网络）',
      ask_on.get('ask') == ask_off.get('ask') and ask_on.get('verdict_reason') == ask_off.get('verdict_reason'),
      '在线 %s/%s · 离线 %s/%s' % (ask_on.get('ask'), ask_on.get('verdict_reason'),
                                   ask_off.get('ask'), ask_off.get('verdict_reason')))
check('离线采的遮挡图照旧 blocked=True / 灰度 < 阈值（黄条数据不变）',
      (photo(f_dark) or {}).get('blocked') is True
      and (photo(f_dark) or {}).get('avg_gray', 999) < A.BLOCKED_MAX_GRAY,
      'gray=%s' % (photo(f_dark) or {}).get('avg_gray'))
check('同一张图：离线时唯一变化是投递状态 → pending_upload（本地已保存 · 远端待接收）',
      (photo(f_dark) or {}).get('delivery_status') == 'pending_upload')
check('离线时 /api/preferences 照常可读（偏好与网络解耦）',
      get_json('/api/preferences').get('status') == 'ok')
check('离线时 /api/context 照常可读（上下文与网络解耦）',
      isinstance(get_json('/api/context').get('interaction_context'), dict))
check('离线时三种时间字段语义照旧（collect=device / receive=server）',
      (photo(f_dark) or {}).get('received_at_source') == 'server'
      and (photo(f_dark) or {}).get('collected_at_source') == 'device')
set_offline(False)
A.net_restore_wait(20)
check('收尾：恢复网络后离线期间的那张遮挡图也被补传（delivery_mode=restore）',
      (photo(f_dark) or {}).get('delivery_status') == 'delivered'
      and (photo(f_dark) or {}).get('delivery_mode') == 'restore',
      str((photo(f_dark) or {}).get('delivered_at')))

note('L) 首页模板与前端挂钩（页面能渲染 + week14 挂点齐全，前端不自己编状态）')
idx = client.get('/')
page = idx.get_data(as_text=True)
check('GET / 正常渲染（模板无语法错误 / 未破坏既有面板）', idx.status_code == 200 and page.rstrip().endswith('</html>'))
check('顶部状态栏：网络胶囊 + “模拟断网 / 恢复”开关（🟢 在线 / 🔴 离线（待发送 X 条））',
      'id="net_pill"' in page and 'id="net_toggle_btn"' in page and '模拟断网' in page)
check('新增网络卡片：① 模拟开关 ② 待发送队列 ③ 补传进度与记录 + 事件日志',
      all(k in page for k in ('id="net_card"', 'id="net_mode_desc"', 'id="net_queue"',
                              'id="net_progress"', 'id="net_restore"', 'id="net_log"')))
check('画廊/采集面板的投递态样式就位（灰色待远端接收 + 绿色已接收 + 补传中）',
      all(k in page for k in ('tag-pending', 'tag-delivered', 'tag-missing', 'pcard-pending', '🔄 补传中')))
check('前端只渲染后端回传的投递状态（netPill / netApply / loadNetwork / netDvLabel 全在脚本里）',
      all(k in page for k in ('function netPill', 'function netApply', 'function loadNetwork',
                              'function netDvLabel', 'renderNetQueue')))
check('前端 2s 轮询网络快照（与 week11/12 面板同一节奏）',
      'setInterval(loadNetwork, NET_POLL_MS)' in page and 'const NET_POLL_MS = 2000' in page)

print('\n== 汇总 ==')
ok_n = sum(1 for _, ok, _ in results if ok)
print('  %d/%d PASS' % (ok_n, len(results)))
for label, ok, extra in results:
    if not ok:
        print('  [FAIL] ' + label + ('  ' + extra if extra else ''))
sys.exit(0 if ok_n == len(results) else 1)