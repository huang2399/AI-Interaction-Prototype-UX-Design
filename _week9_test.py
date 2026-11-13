# week9 主动询问（视觉判定“画面不可用”→ 弹窗询问是否重拍）+ 冷却 验证
# 用法： D:\Anaconda3\python.exe _week9_test.py
# 原理：把 server/app.py 复制进独立沙箱（自带空 photos/ 与空台账），import 后用 Flask
#       test_client() 打接口 + 直接查内存台账，绝不绑定端口、绝不写入真实数据。
import io
import json
import os
import re
import shutil
import sys
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week9_sandbox')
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
print('  主动询问: 冷却 %.0fs · 去重窗口 %.0fs · 拒识阈值 %s · 遮挡灰度阈值 %s'
      % (A.PROMPT_COOLDOWN_SECONDS, A.PROMPT_REASK_SECONDS, A.INFER_LOW_CONF, A.BLOCKED_MAX_GRAY))
print('  AI_LABELS =', len(A.AI_LABELS), '项 | 引擎', A.INFER_ENGINE)

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


def scene(kind, size=(320, 240)):
    """合成真实可解码的场景图：dark=遮挡(灰度极低) / dim=低照度(应低置信度) / green=正常彩色场景"""
    rng = np.random.default_rng(11)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    if kind == 'dark':                       # 镜头被遮住（week7 blocked：灰度 < 40）
        a[:] = 15
        a += rng.normal(0, 4, (h, w, 3))
    elif kind == 'dim':                      # 低照度但未遮挡：不判遮挡，但 week8 置信度 < 0.4
        a[:] = 62
        a += rng.normal(0, 6, (h, w, 3))
        a[..., 1] += 8
    elif kind == 'green':                    # 正常绿色场景（置信度达标）
        a[..., 1] = 120 + rng.normal(0, 16, (h, w))
        a[..., 0] = 55 + rng.normal(0, 10, (h, w))
        a[..., 2] = 50 + rng.normal(0, 10, (h, w))
    else:
        raise ValueError(kind)
    buf = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype('uint8')).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def upload(data, name='photo.jpg'):
    return client.post('/api/device/upload_photo',
                       data={'image': (io.BytesIO(data), name), 'trigger': 'web'},
                       content_type='multipart/form-data')


def post_json(url, payload):
    return client.post(url, data=json.dumps(payload), content_type='application/json')


def get_json(url):
    return client.get(url).get_json()


def entry_by_name(name):
    return A.ledger_find_any(filename=name)


def reset_prompt_gate():
    """把主动询问门控恢复成“刚启动”的状态，让每个场景互相独立。"""
    with A.prompt_lock:
        A.prompt_gate.update({'cooldown_until': 0.0, 'last_action': None, 'last_action_ts_ms': None,
                              'last_request_id': None, 'last_prompt_id': None, 'suppressed': 0,
                              'suppressed_ids': set(), 'suppressed_last': None, 'asked': {}, 'handled': {},
                              'counters': {'checked': 0, 'ask': 0, 'confirmed': 0, 'ignored': 0}})


def idle_task():
    with A.lock:
        A.task_state.update({'status': 'IDLE', 'result': None, 'request_id': None,
                             'latest_photo': None, 'fail_reason': None,
                             'retake_of': None, 'prompt_id': None})
    with A.capture_lock:
        A.capture_gate.update({'consecutive_fails': 0, 'locked_until': 0.0, 'last_fail': None})


# ---- 预置：设备在线、无锁定、无残留任务 ----
# ---- 预置：设备在线、无锁定、无残留任务 ----
A.device_info['ip'] = '192.168.4.1'
A.device_info['last_seen'] = time.time()
idle_task()

note('A) 遮挡（week7 blocked）→ 必须主动询问重拍')
reset_prompt_gate()
r = upload(scene('dark'))
j = r.get_json()
f_dark, rid_dark = j.get('filename'), j.get('request_id')
e_dark = entry_by_name(f_dark)
check('遮挡图已入库且台账标记 blocked=True（week7 遮挡初判）', bool(f_dark)
      and e_dark.get('blocked') is True,
      'avg_gray=%s unusable=%s' % (e_dark.get('avg_gray'), e_dark.get('unusable')))
check('request_id 与本次采集一致（强关联）', rid_dark == e_dark.get('request_id'), str(rid_dark))
r = post_json('/api/prompt_check', {'request_id': rid_dark, 'filename': f_dark})
p = r.get_json()
check('/api/prompt_check → ask=true（要求弹窗询问是否重拍）', p.get('ask') is True, str(p.get('reason')))
check('判定原因 reason=blocked，且 detail 说明依据（平均灰度/遮挡）',
      p.get('reason') == 'blocked' and bool(p.get('detail')), str(p.get('detail')))
check('询问文案含“是否立即重新抓拍”', '是否立即重新抓拍' in (p.get('msg') or ''), str(p.get('msg')))
check('prompt_id = "pr_<request_id>"（动作必须回传，天然防串台）',
      p.get('prompt_id') == 'pr_' + rid_dark, str(p.get('prompt_id')))
check('随询问返回语音播报文案（浏览器 TTS）', bool(p.get('voice')), str(p.get('voice')))
check('返回冷却策略字段（30s / 去重窗口 / 阈值）',
      p.get('cooldown_seconds') == 30.0 and p.get('reask_seconds') == 60.0 and p.get('threshold') == 0.4,
      'cool=%s reask=%s th=%s' % (p.get('cooldown_seconds'), p.get('reask_seconds'), p.get('threshold')))
check('返回 task_state（与任务状态机同源）', p.get('task_state') in ('IDLE', 'COMPLETED'),
      str(p.get('task_state')))


note('B) 低置信度（score < 0.4，非遮挡）→ 同样主动询问')
reset_prompt_gate()
r = upload(scene('dim'))
j = r.get_json()
f_dim, rid_dim = j.get('filename'), j.get('request_id')
e_dim = entry_by_name(f_dim)
check('低照度图未被判遮挡（blocked=False），但 week8 置信度 < 0.4',
      e_dim.get('blocked') is False and (e_dim.get('ai_score') or 1) < A.INFER_LOW_CONF
      and e_dim.get('ai_status') == 'low_confidence',
      'score=%s gray=%s' % (e_dim.get('ai_score'), e_dim.get('avg_gray')))
p = post_json('/api/prompt_check', {'request_id': rid_dim}).get_json()
check('ask=true 且 reason=low_confidence', p.get('ask') is True and p.get('reason') == 'low_confidence',
      '%s / %s' % (p.get('ask'), p.get('score')))
check('低置信度询问里带上模型最接近的描述（ai_alt 兜底，供用户判断）',
      bool(p.get('label')) and p.get('label') == (e_dim.get('ai_alt') or {}).get('label'),
      str(p.get('label')))


note('C) 画面可用（置信度达标且无遮挡）→ 绝不打扰')
reset_prompt_gate()
r = upload(scene('green'))
j = r.get_json()
f_ok, rid_ok = j.get('filename'), j.get('request_id')
e_ok = entry_by_name(f_ok)
check('正常图 week8 判定 success（score ≥ 0.4）',
      e_ok.get('ai_status') == 'success' and (e_ok.get('ai_score') or 0) >= A.INFER_LOW_CONF,
      'score=%s' % e_ok.get('ai_score'))
p = post_json('/api/prompt_check', {'request_id': rid_ok}).get_json()
check('ask=false 且 reason=ok（画面可用不弹窗）',
      p.get('ask') is False and p.get('reason') == 'ok', '%s / %s' % (p.get('ask'), p.get('reason')))
p2 = post_json('/api/prompt_check', {}).get_json()
check('不带参数 → 回落到最近一张已入库图片，且不误报', p2.get('ask') is False, str(p2.get('reason')))


note('D) 空帧 / 采集失败（无可用画面）→ 也主动询问')
reset_prompt_gate()
idle_task()
r = upload(b'not-a-jpeg' * 5)              # 55B < 500B → 空帧
j = r.get_json()
rid_fail = j.get('request_id')
check('空帧被拒收（400 + unusable/blocked 标记）',
      r.status_code == 400 and j.get('blocked') is True and j.get('unusable') is True, str(rid_fail))
e_fail = A.ledger_find_any(request_id=rid_fail)
check('失败也写台账（无图片但保留 request_id/原因，供主动询问溯源）',
      e_fail is not None and e_fail.get('status') == 'failed' and e_fail.get('name') is None,
      str(e_fail and e_fail.get('reason')))
p = post_json('/api/prompt_check', {'request_id': rid_fail}).get_json()
check('ask=true 且 reason=no_image（空帧/未收到画面）',
      p.get('ask') is True and p.get('reason') == 'no_image',
      '%s / %s' % (p.get('ask'), p.get('reason')))
check('空帧询问也带 prompt_id', p.get('prompt_id') == 'pr_' + rid_fail, str(p.get('prompt_id')))


note('E) 同一张画面不重复弹窗（防 2s 轮询刷屏），force=true 可强制重问')
reset_prompt_gate()
j = upload(scene('dark')).get_json()
f_e, rid_e = j.get('filename'), j.get('request_id')
p1 = post_json('/api/prompt_check', {'request_id': rid_e}).get_json()
p2 = post_json('/api/prompt_check', {'request_id': rid_e}).get_json()
p3 = post_json('/api/prompt_check', {'request_id': rid_e, 'force': True}).get_json()
check('首次检查 → ask=true（弹窗）', p1.get('ask') is True, str(p1.get('reason')))
check('同一 request_id 再查 → ask=false（reason=already_asked，不刷屏）',
      p2.get('ask') is False and p2.get('reason') == 'already_asked', str(p2.get('reason')))
check('force=true → 用户手动检查可强制重新询问', p3.get('ask') is True and p3.get('forced') is True,
      str(p3.get('reason')))
check('门控计数可观测（checked/ask 被记录，便于验收）',
      A.prompt_gate['counters']['checked'] >= 3 and A.prompt_gate['counters']['ask'] >= 1,
      str(A.prompt_gate['counters']))


note('F) 用户点【❌ 忽略】→ 台账 user_action=ignored_retake + 30s 冷却（期间不再弹窗，仅后台记录）')
reset_prompt_gate()
j = upload(scene('dark')).get_json()
f_f, rid_f = j.get('filename'), j.get('request_id')
p = post_json('/api/prompt_check', {'request_id': rid_f}).get_json()
check('忽略前：该画面已弹出询问（ask=true）', p.get('ask') is True, str(p.get('reason')))
r = post_json('/api/prompt_action', {'action': 'ignored_retake', 'prompt_id': p['prompt_id'],
                                     'request_id': rid_f, 'filename': f_f, 'source': 'web'})
d = r.get_json()
check('/api/prompt_action(ignored_retake) → 200 + cooldown_active=true',
      r.status_code == 200 and d.get('status') == 'ok' and d.get('cooldown_active') is True,
      '%s / %s' % (r.status_code, d.get('status')))
check('冷却时长 = 30s（返回 cooldown_remaining ≈ 30）',
      29.0 <= float(d.get('cooldown_remaining') or 0) <= 30.0, str(d.get('cooldown_remaining')))
e = entry_by_name(f_f)
check('台账写入 user_action=ignored_retake + 毫秒时间戳 + prompt_id',
      e.get('user_action') == 'ignored_retake' and (e.get('user_action_ts_ms') or 0) > 0
      and e.get('user_action_prompt_id') == p['prompt_id'],
      'prompt_id=%s' % e.get('user_action_prompt_id'))
check('台账写入冷却截止时刻 prompt_cooldown_until_ms（≈30s 后）',
      abs((e.get('prompt_cooldown_until_ms') or 0) - (time.time() + 30) * 1000) < 3000,
      str(e.get('prompt_cooldown_until_ms')))
j2 = upload(scene('dark')).get_json()                 # 冷却期内又来一张不可用画面（新 request_id）
f_f2, rid_f2 = j2.get('filename'), j2.get('request_id')
p2 = post_json('/api/prompt_check', {'request_id': rid_f2}).get_json()
check('冷却期内新的不可用画面 → ask=false 且 reason=cooldown（不弹窗）',
      p2.get('ask') is False and p2.get('reason') == 'cooldown', str(p2.get('reason')))
check('压制计数 suppressed ≥ 1（“只在后台记录”可观测）',
      (p2.get('suppressed') or 0) >= 1, str(p2.get('suppressed')))
p2b = post_json('/api/prompt_check', {'request_id': rid_f2}).get_json()
check('同一张被压制画面再轮询一次 → 计数不虚高（同一张只计 1 次）',
      (p2b.get('suppressed') or 0) == (p2.get('suppressed') or 0), str(p2b.get('suppressed')))
check('被压制的画面本身仍如实判黄（week7 遮挡结论没有被吞掉）',
      (entry_by_name(f_f2) or {}).get('blocked') is True)
check('冷却期内的画面没有被误标 user_action（不会错记到别人身上）',
      (entry_by_name(f_f2) or {}).get('user_action') in (None, ''))
p3 = post_json('/api/prompt_check', {'request_id': rid_f}).get_json()
check('同一张“已忽略”的画面 → reason=handled（永不再问）',
      p3.get('ask') is False and p3.get('reason') == 'handled', str(p3.get('reason')))
st = get_json('/api/status')
check('/api/status 暴露 prompt_state：冷却中 + 剩余秒数 + 压制次数',
      st.get('prompt_state', {}).get('cooldown_active') is True
      and 0 < st['prompt_state']['cooldown_remaining'] <= 30
      and st['prompt_state'].get('suppressed', 0) >= 1,
      'remaining=%s suppressed=%s' % (st['prompt_state'].get('cooldown_remaining'),
                                      st['prompt_state'].get('suppressed')))
note('G) 冷却结束（30s 到点）→ 恢复主动询问')
with A.prompt_lock:
    A.prompt_gate['cooldown_until'] = time.time() - 1          # 模拟 30s 已过去
j3 = upload(scene('dim')).get_json()
f_g, rid_g = j3.get('filename'), j3.get('request_id')
p = post_json('/api/prompt_check', {'request_id': rid_g}).get_json()
check('冷却结束后新的不可用画面 → ask=true（恢复提醒能力）',
      p.get('ask') is True and p.get('reason') == 'low_confidence',
      '%s / %s' % (p.get('ask'), p.get('reason')))
check('冷却状态被惰性解除（cooldown_active=false）', p.get('cooldown_active') is False,
      str(p.get('cooldown_active')))


note('H) 用户点【🔄 确认重拍】→ 立刻发起新的单张采集（retake_of/prompt_id 全链路溯源）')
reset_prompt_gate()
j4 = upload(scene('dark')).get_json()
f_h, rid_h = j4.get('filename'), j4.get('request_id')
p = post_json('/api/prompt_check', {'request_id': rid_h}).get_json()
r = post_json('/api/prompt_action', {'action': 'confirmed_retake', 'prompt_id': p['prompt_id'],
                                     'request_id': rid_h, 'filename': f_h})
d = r.get_json()
check('confirmed_retake → 200 且不进入冷却（用户愿意重拍，无需静默）',
      r.status_code == 200 and d.get('cooldown_active') is False
      and d.get('user_action') == 'confirmed_retake', str(d.get('msg')))
check('台账写入 user_action=confirmed_retake',
      (entry_by_name(f_h) or {}).get('user_action') == 'confirmed_retake')
check('动作响应带 task_state（询问/动作与任务状态机同源）',
      d.get('task_state') in ('IDLE', 'COMPLETED'), str(d.get('task_state')))
# 前端紧接着调用 /api/trigger_capture（新 request_id + retake_of + prompt_id）
idle_task()
A.device_info['last_seen'] = time.time()
rid_new = 'cap_web_test_retake_1'
r = post_json('/api/trigger_capture', {'request_id': rid_new, 'source': 'web',
                                       'retake_of': rid_h, 'prompt_id': p['prompt_id']})
d = r.get_json()
check('后端受理重拍指令并记录 retake_of/prompt_id',
      r.status_code == 200 and d.get('ok') is True and d.get('retake_of') == rid_h
      and d.get('prompt_id') == p['prompt_id'], str(d.get('status')))
check('/api/status.capture 带 retake_of（前端可显示“本次重拍来自哪次采集”）',
      d.get('capture', {}).get('retake_of') == rid_h)
j5 = upload(scene('green')).get_json()
f_new, rid_uploaded = j5.get('filename'), j5.get('request_id')
check('板端回传的新图与重拍的 request_id 一致（没有串台）', rid_uploaded == rid_new,
      '%s vs %s' % (rid_uploaded, rid_new))
e_new = entry_by_name(f_new)
check('新图台账记录 retake_of / prompt_id（重拍链路完整可溯源）',
      e_new.get('retake_of') == rid_h and e_new.get('prompt_id') == p['prompt_id'],
      'retake_of=%s' % e_new.get('retake_of'))
check('重拍出来的画面可用 → 不会再弹窗',
      post_json('/api/prompt_check', {'request_id': rid_new}).get_json().get('ask') is False)
check('重拍链路没有污染原图记录（原图仍保留遮挡判定 + confirmed_retake）',
      (entry_by_name(f_h) or {}).get('user_action') == 'confirmed_retake'
      and (entry_by_name(f_h) or {}).get('blocked') is True)


note('I) 防串台与参数校验：prompt_id 必须与 request_id 匹配')
j6 = upload(scene('dark')).get_json()
f_i, rid_i = j6.get('filename'), j6.get('request_id')
j7 = upload(scene('dark')).get_json()
f_j, rid_j = j7.get('filename'), j7.get('request_id')
r = post_json('/api/prompt_action', {'action': 'ignored_retake', 'prompt_id': 'pr_' + rid_i,
                                     'request_id': rid_j})    # 给 B 的动作带上 A 的询问 id
d = r.get_json()
check('prompt_id/request_id 不匹配 → 409 stale（绝不给 A 弹窗却重拍 B）',
      r.status_code == 409 and d.get('status') == 'stale', str(d.get('msg')))
check('被拒绝的串台动作没有污染任何台账记录',
      (entry_by_name(f_j) or {}).get('user_action') in (None, '')
      and (entry_by_name(f_i) or {}).get('user_action') in (None, ''))
r = post_json('/api/prompt_action', {'action': 'whatever', 'request_id': rid_i})
check('非法 action → 400（只允许 confirmed_retake / ignored_retake）', r.status_code == 400,
      str(r.get_json().get('msg')))
r = post_json('/api/prompt_action', {'action': 'ignored_retake', 'request_id': 'cap_not_exist_9'})
check('未知 request_id → 404 not_found（不认领无主的动作）', r.status_code == 404,
      str(r.get_json().get('msg')))
r = post_json('/api/prompt_check', {'filename': '../photos_ledger.json'})
check('prompt_check 拒绝路径穿越 → 400', r.status_code == 400, str(r.get_json().get('msg')))
r = post_json('/api/prompt_action', {'action': 'ignore', 'filename': f_i})   # 别名 + 仅 filename
check('别名动作（ignore）+ 仅 filename 也能定位（prompt_id 由后端补齐）',
      r.status_code == 200 and r.get_json().get('prompt_id') == 'pr_' + rid_i,
      str(r.get_json().get('prompt_id')))
note('J) /api/status · /api/photos 的 week9 字段 + week8/week7 回归')
reset_prompt_gate()
st = get_json('/api/status')
check('/api/status 带 prompt 决策快照（只读，不改变门控计数）',
      isinstance(st.get('prompt'), dict) and 'ask' in st['prompt'] and 'reason' in st['prompt'])
check('/api/status 带 prompt_policy（冷却 30s / 拒识阈值 0.4 / 语音文案 / 两种动作）',
      st.get('prompt_policy', {}).get('cooldown_seconds') == 30.0
      and st['prompt_policy'].get('low_conf_threshold') == 0.4
      and bool(st['prompt_policy'].get('voice'))
      and st['prompt_policy'].get('actions') == ['confirmed_retake', 'ignored_retake'])
check('status 快照不登记“已询问”（counters.checked 不被 2s 轮询刷高）',
      st.get('prompt_state', {}).get('counters', {}).get('checked', 0) == 0,
      str(st.get('prompt_state', {}).get('counters')))
ph = get_json('/api/photos')['photos']
check('/api/photos 暴露 week9 字段（user_action / retake_of / prompt_id）',
      all(k in ph[0] for k in ('user_action', 'retake_of', 'prompt_id')))
check('week8 推理结论未被 week9 破坏（低照度图仍为 low_confidence 且 score<0.4）',
      (entry_by_name(f_dim) or {}).get('ai_status') == 'low_confidence'
      and (entry_by_name(f_dim) or {}).get('ai_score') < A.INFER_LOW_CONF)
check('week7 遮挡黄条数据仍在（blocked=True + avg_gray<40 未丢）',
      (entry_by_name(f_dark) or {}).get('blocked') is True
      and ((entry_by_name(f_dark) or {}).get('avg_gray') or 999) < 40)
check('week8 人工纠正入口不受影响（correct_label 仍可写回）',
      post_json('/api/correct_label', {'filename': f_dim, 'label': A.AI_LABELS[5],
                                       'note': 'week9 回归'}).status_code == 200)
check('人工纠正后的画面不再被询问重拍（画面已被理解 → reason=ok）',
      post_json('/api/prompt_check', {'request_id': rid_dim}).get_json().get('reason') == 'ok')


note('K) 前端 index.html 静态检查（弹窗/按钮/接口/TTS/标记）')
HTML_PATH = os.path.join(ROOT, 'server', 'templates', 'index.html')
with io.open(HTML_PATH, encoding='utf-8') as f:
    html = f.read()
must = ['id="prompt_mask"', 'id="prompt_retry_btn"', 'id="prompt_ignore_btn"',
        '🔄 确认重拍', '❌ 忽略', 'id="prompt_line"', 'id="prompt_dot"',
        'id="prompt_tts_toggle"', 'function proactivePromptCheck', 'function promptConfirmRetake',
        'function promptIgnore', 'function showProactivePrompt', 'function markIgnoredLocally',
        'function startProCooldown', 'function isIgnoredRetake', 'function renderPromptLine',
        '/api/prompt_check', '/api/prompt_action', 'speechSynthesis', 'SpeechSynthesisUtterance',
        '用户已忽略重拍建议', 'function triggerCapture(retakeOf, promptId)', 'retake_of',
        'prompt_state', 'prompt_policy']
missing = [s for s in must if s not in html]
check('index.html 含主动询问弹窗/按钮/状态行/TTS 开关/接口与标记', not missing,
      '缺失: %s' % missing)
check('确认重拍 → 立即发起新采集（带 retake_of/prompt_id，防串台）',
      'payload.retake_of = retakeOf' in html and 'payload.prompt_id = promptId' in html
      and 'triggerCapture(rid, pid)' in html)
check('忽略标记会立刻重绘（预览 + 画廊卡片）',
      '_capPreviewDirty = true' in html and 'renderGallery(_galleryPhotos)' in html)
js_ok, js_err = True, ''
try:
    import esprima
    for code in re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S | re.I):
        esprima.parseScript(code)
except ImportError:
    js_err = '(esprima 未安装，跳过语法解析)'
except Exception as e:
    js_ok, js_err = False, str(e)
check('index.html 内联 JS 语法解析通过', js_ok, js_err)

print('\n== 汇总 ==')
passed = sum(1 for _, ok, _ in results if ok)
print('  %d/%d PASS' % (passed, len(results)))
for label, ok, extra in results:
    if not ok:
        print('  [FAIL] ' + label + ('  ' + extra if extra else ''))
print('  (临时沙箱: %s)' % SANDBOX)
sys.exit(0 if passed == len(results) else 1)