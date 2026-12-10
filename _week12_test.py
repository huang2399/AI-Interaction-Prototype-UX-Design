# week12 用户交互提醒偏好（/api/preferences：记住用户选择 + config_version + 持久化 + 恢复默认）
# 用法： D:\Anaconda3\python.exe _week12_test.py
# 原理：与 week9/week11 同款沙箱 —— 把 server/app.py 复制进独立目录（自带空 photos/ 与空台账），
#       import 后用 Flask test_client() 打接口 + 直接查内存台账 / 落盘 JSON，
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
SANDBOX = os.path.join(ROOT, '_week12_sandbox')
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
print('  PREF_FILE     =', A.PREF_FILE)
assert SANDBOX in A.UPLOAD_FOLDER and SANDBOX in A.LEDGER_FILE and SANDBOX in A.PREF_FILE, \
    '沙箱隔离失败，中止'
print('  偏好默认 %s（版本 %s）· 选项 %s' % (A.PREF_DEFAULT, A.PREF_VERSION_DEFAULT, A.PREF_ORDER))

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


def scene(kind, size=(320, 240)):
    """合成真实可解码的场景图：dark=遮挡(灰度极低) / green=正常彩色场景"""
    rng = np.random.default_rng(11)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    if kind == 'dark':                       # 镜头被遮住（week7 blocked：灰度 < 40）
        a[:] = 15
        a += rng.normal(0, 4, (h, w, 3))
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
    """把主动询问门控恢复成“刚启动”状态，让每个场景互相独立。"""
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


def pref_file():
    with open(A.PREF_FILE, encoding='utf-8') as f:
        return json.load(f)


def save_pref(v, note_txt=None):
    return post_json('/api/preferences',
                     {'action': 'save', 'preference': v, 'note': note_txt}).get_json()


# ---- 预置：设备在线、无锁定、无残留任务 ----
A.device_info['ip'] = '192.168.4.1'
A.device_info['last_seen'] = time.time()
idle_task()

note('A) /api/preferences 默认口径 + 独立持久化文件（不被台账消费者污染）')
d0 = get_json('/api/preferences')
check('默认偏好 = low_conf_only，config_version = v1（v1 恒为默认配置）',
      d0.get('preference') == 'low_conf_only' and d0.get('config_version') == 'v1'
      and d0.get('default_config_version') == 'v1' and d0.get('is_default') is True,
      '%s / %s' % (d0.get('preference'), d0.get('config_version')))
check('三个选项齐全（always_ask / low_conf_only / never_ask），文案与影响说明都来自后端',
      [c['value'] for c in d0.get('choices', [])] == A.PREF_ORDER
      and all(c.get('desc') and c.get('label') for c in d0['choices']),
      str([c['value'] for c in d0.get('choices', [])]))
check('默认偏好允许弹窗且遵守静默期（week9 行为不变）',
      d0['effect']['popup'] is True and d0['effect']['respect_cooldown'] is True
      and '必查本配置' in d0['effect']['against_week9'])
check('偏好独立持久化：server/preferences.json（原子写入），不塞进 photos_ledger.json',
      d0['storage']['file'] == 'preferences.json' and d0['storage']['exists'] is True
      and 'photos_ledger.json' in d0['storage']['note']
      and 'replace' in d0['storage']['atomic'], str(d0['storage']['file']))
check('默认配置也落盘（重启不丢），台账仍是纯台账（/api/photos 照常）',
      pref_file().get('preference') == 'low_conf_only' and pref_file().get('config_version') == 'v1'
      and isinstance((get_json('/api/photos') or {}).get('photos'), list))
check('默认态不编造历史（history/events 为空，撤回不可用）',
      d0['history_count'] == 0 and d0['event_count'] == 0 and d0['undo']['available'] is False)


note('B) 保存 never_ask → 新 config_version + 立即落盘（可审计）')
r = save_pref('never_ask', '演示：关闭主动提醒')
check('保存成功并产生【新】版本 v2（上一版 v1 进历史）',
      r.get('changed') is True and r.get('config_version') == 'v2'
      and r.get('previous_config_version') == 'v1' and r.get('persisted') is True,
      str(r.get('msg')))
check('历史按时间倒序：当前 v2（never_ask / 用户保存）在前（默认 v1 不入历史，按需合成）',
      [h['config_version'] for h in r.get('history', [])] == ['v2']
      and r['history'][0]['preference'] == 'never_ask' and r['history'][0]['source'] == 'user'
      and r.get('history_count') == 1,
      str([h['config_version'] for h in r['history']]))
f = pref_file()
check('落盘内容含 preference/config_version/history/events（重启可恢复）',
      f.get('preference') == 'never_ask' and f.get('config_version') == 'v2'
      and len(f.get('history') or []) == 1
      and any(e['kind'] == 'pref_change' for e in (f.get('events') or []))
      and any(e['kind'] == 'user_action' and e.get('memory_key') == 'saved' for e in f['events']))
check('日志写明“用户修改了偏好”以及影响范围（谁改的 / 改成什么 / 影响哪一步）',
      any('用户修改了偏好' in e['text'] for e in r.get('events', []))
      and any('用户修改了偏好' in e['text'] and '弹窗之前' in (e.get('detail') or '')
              for e in r['events']))


note('C) never_ask 生效：判定照旧，但【不弹窗】—— 只亮黄条 + 后台记录')
reset_prompt_gate()
j = upload(scene('dark')).get_json()
f_dark, rid_dark = j.get('filename'), j.get('request_id')
e_dark = entry_by_name(f_dark)
p = post_json('/api/prompt_check', {'request_id': rid_dark, 'filename': f_dark}).get_json()
check('week7 遮挡黄条数据照旧（blocked=True / avg_gray<40 未被偏好影响）',
      e_dark.get('blocked') is True and (e_dark.get('avg_gray') or 999) < 40,
      'gray=%s' % e_dark.get('avg_gray'))
check('ask=False 且 reason=pref_never_ask（偏好优先于自动打扰策略）',
      p.get('ask') is False and p.get('reason') == 'pref_never_ask' and p.get('pref_suppressed') is True,
      '%s / %s' % (p.get('ask'), p.get('reason')))
check('真实判定原因仍可追溯（verdict_reason=blocked 不被偏好覆盖）',
      p.get('verdict_reason') == 'blocked' and bool(p.get('detail')), str(p.get('verdict_reason')))
check('note 写清“绝不弹窗 / 只亮黄条 + 后台记录”与依据配置',
      '绝不弹窗' in (p.get('note') or '') and '配置 v2' in (p.get('note') or ''), str(p.get('note')))
check('不弹窗 ⇒ 不返回标题/正文（前端根本没机会弹窗）',
      p.get('title') is None and p.get('msg') is None, '%s / %s' % (p.get('title'), p.get('msg')))
check('决策里回传偏好与版本（展示与判定同源）',
      p.get('preference') == 'never_ask' and p.get('config_version') == 'v2'
      and p.get('pref_popup_allowed') is False)
check('按偏好压制会被记账（suppressed≥1，且原因标为 pref_never_ask）',
      (p.get('suppressed') or 0) >= 1 and A.prompt_gate['suppressed_last']['reason'] == 'pref_never_ask',
      str(p.get('suppressed')))
check('不打扰 ≠ 改数据：台账 user_action 仍为空（没有偷偷替用户做决定）',
      (e_dark.get('user_action') or None) is None and e_dark.get('user_action_ts_ms') is None)
check('重复检查不会刷高弹窗计数（counters.ask 仍为 0）',
      A.prompt_gate['counters']['ask'] == 0, str(A.prompt_gate['counters']))


note('D) never_ask 同时关闭 week11 追问（只展示不追问，绝不静默吞掉歧义）')
ctx = get_json('/api/context?filename=' + f_dark)
qs = (ctx.get('interaction_context') or {}).get('questions') or []
q_occ = [q for q in qs if q.get('kind') == 'occlusion']
check('遮挡追问依然回传（问题本身不被隐藏，仍可回看）', len(q_occ) == 1, 'questions=%d' % len(qs))
check('所有追问 ask=False，且原因指向用户偏好（偏好是追问的第 0 层闸门）',
      bool(qs) and all(q.get('ask') is False for q in qs)
      and all('偏好' in (q.get('suppressed_reason') or '') for q in qs),
      str(q_occ and q_occ[0].get('suppressed_reason')))
check('askable_count = 0（前端据此不渲染任何“要你回答”的追问按钮）',
      ctx['interaction_context'].get('askable_count') == 0)
check('/api/context 的 policy.questions 暴露当前偏好（前端不写死口径）',
      (ctx.get('policy', {}).get('questions', {}).get('preference') or {}).get('preference') == 'never_ask'
      and (ctx.get('interaction_context', {}).get('preference') or {}).get('config_version') == 'v2')


note('E) 决策链路可回放：改偏好 → 触发抓拍失败 → 系统检查偏好 → 决定')
d1 = get_json('/api/preferences')
ld = d1.get('last_decision') or {}
chain = [x.get('text') or '' for x in (ld.get('chain') or [])]
check('链路含四步且顺序正确（改偏好 → 触发抓拍失败 → 系统检查偏好 → 决定）',
      any('修改了偏好' in t for t in chain) and any('触发抓拍失败' in t for t in chain)
      and any('系统检查偏好' in t for t in chain) and '决定不弹窗' in (chain[-1] if chain else ''),
      str(chain))
check('链路每一步都带后端时间戳（HH:MM:SS），可审计',
      bool(chain) and all(len(x.get('time') or '') == 8 for x in ld.get('chain') or []))
check('chain_text 是同一份链路的单行摘要（便于复制到实验报告）',
      bool(ld.get('chain_text')) and ld['chain_text'].startswith(ld['chain'][0]['time']),
      str(ld.get('chain_text'))[:120])
check('last_decision 绑定本次采集与依据配置（request_id / config_version / 判定原因）',
      ld.get('request_id') == rid_dark and ld.get('config_version') == 'v2'
      and ld.get('verdict_reason') == 'blocked' and ld.get('preference') == 'never_ask')
check('“系统记住了什么”被记账：因偏好被压制的打扰 ≥1',
      (d1.get('memory') or {}).get('blocked_by_pref', 0) >= 1, str(d1.get('memory')))
check('决策日志四类 kind 齐全（改偏好/触发判定/查偏好/决定），最新一条是决定',
      {'pref_change', 'capture_verdict', 'pref_check', 'decision'} <= {e['kind'] for e in d1['events']}
      and d1['events'][-1]['kind'] == 'decision',
      str(sorted({e['kind'] for e in d1['events']})))


note('F) always_ask：连“忽略后的 30s 静默期”也照样提醒（用户明确要求总提醒）')
r = save_pref('always_ask')
check('保存为 v3，历史保留 v2（never_ask）与 v1（默认）',
      r.get('config_version') == 'v3' and [h['config_version'] for h in r['history']] == ['v3', 'v2'],
      str([h['config_version'] for h in r['history']]))
reset_prompt_gate()
j2 = upload(scene('dark')).get_json()
f2, rid2 = j2.get('filename'), j2.get('request_id')
p1 = post_json('/api/prompt_check', {'request_id': rid2}).get_json()
check('首次检查仍会弹窗（ask=true / reason=blocked）',
      p1.get('ask') is True and p1.get('reason') == 'blocked', str(p1.get('reason')))
a = post_json('/api/prompt_action', {'action': 'ignored_retake', 'request_id': rid2}).get_json()
check('忽略后进入 30s 静默期（week9 冷却机制照旧工作）',
      a.get('cooldown_active') is True and a.get('cooldown_seconds') == 30.0, str(a.get('msg')))
check('已处理的同一张画面不再询问（week9 去重语义不变，与偏好无关）',
      post_json('/api/prompt_check', {'request_id': rid2, 'force': True}).get_json().get('reason') == 'handled')
j2b = upload(scene('dark')).get_json()
f2b, rid2b = j2b.get('filename'), j2b.get('request_id')
p2 = post_json('/api/prompt_check', {'request_id': rid2b}).get_json()
check('偏好「总是提醒」不受静默期限制 → 静默期内的新画面仍然弹窗（cooldown_overridden=true）',
      p2.get('ask') is True and p2.get('cooldown_overridden') is True and p2.get('reason') == 'blocked',
      '%s / %s / %s' % (p2.get('ask'), p2.get('reason'), p2.get('cooldown_overridden')))
check('note 说清“为什么照样弹”（偏好覆盖静默期，用户明确要求总提醒）',
      '总提醒' in (p2.get('note') or '') and '静默期' in (p2.get('note') or ''), str(p2.get('note')))
check('覆盖决定也写进链路（依据配置 v3）',
      (get_json('/api/preferences').get('last_decision') or {}).get('config_version') == 'v3')


note('G) 恢复默认：偏好回到 low_conf_only 且 config_version 重置为 v1（历史仍保留）')
r = post_json('/api/preferences', {'action': 'restore_default'}).get_json()
check('恢复默认成功：preference=low_conf_only 且 config_version 重置为 v1',
      r.get('changed') is True and r.get('preference') == 'low_conf_only'
      and r.get('config_version') == 'v1' and r.get('previous_config_version') == 'v3', str(r.get('msg')))
check('历史不丢：v1（本次恢复）/v3/v2 共 3 条，倒序',
      r.get('history_count') == 3 and [h['config_version'] for h in r['history']] == ['v1', 'v3', 'v2'],
      str([h['config_version'] for h in r['history']]))
check('恢复默认后可用「撤回」回到刚被覆盖的 v3（always_ask）',
      r['undo']['available'] is True and r['undo']['target_version'] == 'v3'
      and r['undo']['target_preference'] == 'always_ask')
reset_prompt_gate()
j3 = upload(scene('dark')).get_json()
f3, rid3 = j3.get('filename'), j3.get('request_id')
p = post_json('/api/prompt_check', {'request_id': rid3}).get_json()
check('week9 行为回归：默认偏好下遮挡图照旧弹窗（ask=true / reason=blocked）',
      p.get('ask') is True and p.get('reason') == 'blocked', str(p.get('reason')))
post_json('/api/prompt_action', {'action': 'ignored_retake', 'request_id': rid3})
j3b = upload(scene('dark')).get_json()
f3b, rid3b = j3b.get('filename'), j3b.get('request_id')
p = post_json('/api/prompt_check', {'request_id': rid3b}).get_json()
check('week9 行为回归：默认偏好下 30s 静默期内新画面也不弹窗（reason=cooldown）',
      p.get('ask') is False and p.get('reason') == 'cooldown', str(p.get('reason')))


note('H) 版本化：撤回 / 回退到历史版本 —— 每次都生成【新】版本，历史一律保留')
r = post_json('/api/preferences', {'action': 'undo'}).get_json()
check('撤回上一次修改：偏好回到 v3 的 always_ask，并生成新版本 v4（undo_of=v3）',
      r.get('changed') is True and r.get('preference') == 'always_ask'
      and r.get('config_version') == 'v4' and r.get('undo_of') == 'v3', str(r.get('msg')))
check('撤回本身也留痕（v1/v3/v2 都还在，新增 v4）',
      r.get('history_count') == 4 and [h['config_version'] for h in r['history']] == ['v4', 'v1', 'v3', 'v2'],
      str([h['config_version'] for h in r['history']]))
r = post_json('/api/preferences', {'action': 'rollback', 'version': 'v2'}).get_json()
check('回退到历史版本 v2：偏好恢复 never_ask，且生成新版本 v5（不覆盖历史）',
      r.get('changed') is True and r.get('preference') == 'never_ask'
      and r.get('config_version') == 'v5' and r.get('rollback_to') == 'v2', str(r.get('msg')))
check('版本历史完整可查（v5/v4/v1/v3/v2 共 5 条，倒序，来源标注齐全）',
      [h['config_version'] for h in r['history']] == ['v5', 'v4', 'v1', 'v3', 'v2']
      and all(h.get('source_label') and h.get('changed_at') and h.get('preference') for h in r['history']),
      str([h['config_version'] for h in r['history']]))
check('回退后 never_ask 立即生效（同一张画面也不再弹窗）',
      post_json('/api/prompt_check', {'request_id': rid3}).get_json().get('reason') == 'pref_never_ask')


note('I) 幂等与错误码（绝不产生空版本 / 绝不接受非法偏好）')
w0 = get_json('/api/preferences')['storage']['writes']
r = save_pref('never_ask')
check('保存与当前相同的偏好 → changed=false，不新建版本、不写盘',
      r.get('changed') is False and r.get('already') is True
      and r.get('config_version') == 'v5' and r['storage']['writes'] == w0, str(r.get('msg')))
r = post_json('/api/preferences', {'action': 'save', 'preference': 'ask_everything'})
check('非法偏好 → 400 且不改动配置（附合法选项）',
      r.status_code == 400 and r.get_json().get('status') == 'bad_request'
      and get_json('/api/preferences')['preference'] == 'never_ask', str(r.get_json().get('msg')))
r = post_json('/api/preferences', {'action': 'nonsense'})
check('非法 action → 400（明确列出允许的动作）',
      r.status_code == 400 and 'save' in (r.get_json().get('msg') or ''), str(r.get_json().get('msg')))
r = post_json('/api/preferences', {'action': 'rollback', 'version': 'v99'})
check('回退不存在的版本 → 404 且列出可用版本（绝不猜测）',
      r.status_code == 404 and r.get_json().get('status') == 'not_found'
      and 'v5' in (r.get_json().get('msg') or ''), str(r.get_json().get('msg')))
check('GET /api/preferences 幂等（多次读不改任何状态）',
      get_json('/api/preferences')['rev'] == get_json('/api/preferences')['rev']
      and pref_file()['rev'] == get_json('/api/preferences')['rev'])


note('J) 持久化：模拟“重启”（清空内存后从 preferences.json 重新载入）')
f = pref_file()
check('落盘文件 = 最新配置（never_ask / v5 / 历史 5 条 / 记忆非空 / schema_version=1）',
      f['preference'] == 'never_ask' and f['config_version'] == 'v5' and f['rev'] >= 5
      and len(f['history']) == 5 and bool(f['memory']) and f['schema_version'] == 1
      and bool(f['last_decision']), 'hist=%d rev=%s' % (len(f['history']), f['rev']))
with A.pref_lock:                       # 模拟重启：把内存状态清回“出厂默认”（文件不动）
    A.pref_state.update({'config_version': A.PREF_VERSION_DEFAULT, 'preference': A.PREF_DEFAULT,
                         'source': 'default', 'updated_at': None, 'updated_at_ms': None, 'note': '',
                         'rev': 0, 'history': [], 'events': [], 'memory': {},
                         'last_decision': None, 'writes': 0})
ok = A._pref_load()
after = get_json('/api/preferences')
check('重启后从文件恢复：偏好 / 版本 / 历史 / 日志 / 记忆一个都不少',
      ok is True and after['preference'] == 'never_ask' and after['config_version'] == 'v5'
      and after['history_count'] == 5 and after['event_count'] == len(f['events'])
      and bool(after['memory']),
      '%s / %s / hist=%s events=%s' % (after['preference'], after['config_version'],
                                       after['history_count'], after['event_count']))
check('恢复后 never_ask 依然生效（重启不会偷偷放宽打扰策略）',
      post_json('/api/prompt_check', {'request_id': rid3}).get_json().get('reason') == 'pref_never_ask')


note('K) /api/status 暴露偏好（轻量快照）且 week9 策略字段完整')
w1 = get_json('/api/preferences')['storage']['writes']
st = get_json('/api/status')
check('status.preferences 带 config_version / preference / source（状态行与面板同源）',
      (st.get('preferences') or {}).get('config_version') == 'v5'
      and st['preferences'].get('preference') == 'never_ask'
      and bool(st['preferences'].get('preference_label')))
check('status.preference_policy 说明默认值与三个选项（前端不写死）',
      st.get('preference_policy', {}).get('default_config_version') == 'v1'
      and st['preference_policy'].get('choices') == A.PREF_ORDER
      and st['preference_policy'].get('endpoint') == '/api/preferences')
check('week9 prompt_policy 未被动过（冷却 30s / 阈值 0.4 / 语音 / 两种动作）',
      st['prompt_policy']['cooldown_seconds'] == 30.0
      and st['prompt_policy']['low_conf_threshold'] == 0.4
      and bool(st['prompt_policy']['voice'])
      and st['prompt_policy']['actions'] == ['confirmed_retake', 'ignored_retake'])
check('status.prompt 决策快照同样带偏好字段（前端据此只亮黄条）',
      st['prompt'].get('preference') == 'never_ask' and st['prompt'].get('pref_popup_allowed') is False
      and st['prompt'].get('reason') == 'pref_never_ask', str(st['prompt'].get('reason')))
check('status 的只读快照不会写盘（register=False 不落盘）',
      st['preferences']['storage']['writes'] == w1 and get_json('/api/preferences')['storage']['writes'] == w1)


note('L) “系统记住了什么”：用户动作也进同一份记忆（可回看用户习惯）')
save_pref('low_conf_only')                  # 回到默认（便于下面能正常弹窗 + 追问）
save_pref('always_ask')
mem = get_json('/api/preferences')['memory']
check('偏好操作被记住：saved≥2 / restore_default≥1 / undo≥1 / rollback≥1',
      mem.get('saved', 0) >= 2 and mem.get('restore_default', 0) >= 1
      and mem.get('undo', 0) >= 1 and mem.get('rollback', 0) >= 1, str(mem))
check('忽略重拍建议被记住（ignored_retake ≥ 1）', mem.get('ignored_retake', 0) >= 1, str(mem))
check('按偏好压制的打扰被记住（blocked_by_pref ≥ 1）', mem.get('blocked_by_pref', 0) >= 1, str(mem))
reset_prompt_gate()
j4 = upload(scene('dark')).get_json()
f4, rid4 = j4.get('filename'), j4.get('request_id')
post_json('/api/prompt_check', {'request_id': rid4})
post_json('/api/prompt_action', {'action': 'ignored_retake', 'request_id': rid4})
j5 = upload(scene('dark')).get_json()
f5, rid5 = j5.get('filename'), j5.get('request_id')
post_json('/api/prompt_check', {'request_id': rid5})
r = post_json('/api/prompt_action', {'action': 'confirmed_retake', 'request_id': rid5}).get_json()
mem = get_json('/api/preferences')['memory']
check('确认重拍被记住（confirmed_retake ≥ 1）', mem.get('confirmed_retake', 0) >= 1, str(r.get('msg')))
check('人工纠正被记住（corrected_label ≥ 1）',
      post_json('/api/correct_label', {'filename': f5, 'label': A.AI_LABELS[5],
                                       'note': 'week12 回归'}).status_code == 200
      and get_json('/api/preferences')['memory'].get('corrected_label', 0) >= 1)
ctx = get_json('/api/context?filename=' + f4)
q_occ = [q for q in (ctx['interaction_context'].get('questions') or [])
         if q.get('kind') == 'occlusion' and q.get('ask')]
check('默认/总是提醒偏好下遮挡追问照旧可答（week11 未被破坏）', len(q_occ) == 1, str(len(q_occ)))
ra = post_json('/api/context_answer', {'question_id': q_occ[0]['question_id'], 'choice': 'not_sure',
                                      'filename': f4}).get_json()
mem2 = get_json('/api/preferences')['memory']
check('回答追问被记住（answered_question / snoozed 各 +1）',
      ra.get('status') == 'ok' and mem2.get('answered_question', 0) >= 1
      and mem2.get('snoozed', 0) >= 1, str(ra.get('effect')))
ctx2 = get_json('/api/context?filename=' + f4)
q_after = [q for q in ctx2['interaction_context']['questions']
           if q['question_id'] == q_occ[0]['question_id']][0]
check('追问回答后的静默期照旧生效（week11 行为不变：ask=False + 已作答）',
      q_after.get('ask') is False and q_after.get('answered_choice') == 'not_sure',
      str(q_after.get('suppressed_reason')))
d = get_json('/api/preferences')
check('“系统记住了什么”在日志里逐条可查（memory_key / memory_count 标注）',
      any(e.get('memory_key') and int(e.get('memory_count') or 0) >= 1 for e in d['events']))
check('记忆计数自洽（memory_total = 各项之和，且 ≥ 8 次用户动作）',
      d['memory_total'] == sum(int(v) for v in (d['memory'] or {}).values()) and d['memory_total'] >= 8,
      'total=%s' % d['memory_total'])


note('M) 前端 index.html 静态检查（偏好卡片 / 三选项 / 保存·恢复默认 / 版本与日志 / 状态行联动）')
HTML_PATH = os.path.join(ROOT, 'server', 'templates', 'index.html')
with io.open(HTML_PATH, encoding='utf-8') as fh:
    html = fh.read()
must = ['id="pref_card"', 'id="pref_opts"', 'id="pref_save_btn"', 'id="pref_default_btn"',
        'id="pref_undo_btn"', 'id="pref_ver_pill"', 'id="pref_state_pill"', 'id="pref_log"',
        'id="pref_chain"', 'id="pref_history"', 'id="pref_memory"', 'id="pref_storage_line"',
        'id="pref_poll_pill"', 'function loadPreferences', 'function savePreference',
        'function restorePreferenceDefault', 'function undoPreference', 'function rollbackPreference',
        'function renderPreferencePanel', 'function prefPickChoice', "'/api/preferences'",
        'config_version', 'pref_popup_allowed', '已被用户偏好关闭', '恢复默认', '决策日志',
        '版本历史', '系统记住了什么', '只亮黄条', '在弹窗【之前】会先读这份偏好']
missing = [s for s in must if s not in html]
check('index.html 含偏好卡片/三选项/保存·恢复默认·撤回·回退/版本与日志区', not missing,
      '缺失: %s' % missing)
flat = html.replace(' ', '')
check('四种动作都送到 /api/preferences（前端不自己改配置，后端是唯一权威）',
      "action:'save'" in flat and "action:'restore_default'" in flat
      and "action:'undo'" in flat and "action:'rollback'" in flat)
check('只渲染后端原文（选项文案取 choices/desc，偏好与版本取 preference_short/config_version）',
      'd.choices' in html and 'c.desc' in html and 'preference_short' in html
      and 'config_version' in html)
check('偏好面板 2s 轮询且不打断点击（草稿 _prefDirty 不被重绘冲掉）',
      'setInterval(loadPreferences, PREF_POLL_MS)' in html and '_prefPointerDown' in html
      and '_prefDirty' in html and 'prefSignature' in html)
check('week9 状态行与偏好联动（关闭提醒时明确显示“不弹窗 / 只亮黄条”）',
      '已被用户偏好关闭' in html and 'prefLine(pref.config_version)' in html
      and 'popupAllowed === false' in html)
check('决策链路区展示“为什么没弹窗”（chain 逐条回放 + chain_text 摘要）',
      'ld.chain' in html and 'pref-chain-r' in html)


note('汇总')
passed = len([1 for _, okk, _ in results if okk])
print('\n== 结果 ==  %d/%d 通过' % (passed, len(results)))
bad = [(l, e) for l, okk, e in results if not okk]
for l, e in bad:
    print('  [FAIL] ' + l + ('  ' + e if e else ''))
sys.exit(0 if not bad else 1)