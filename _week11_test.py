# week11 验证：多源证据 → 派生状态 → 交互上下文（规则引擎 v1.0）
#   ① 三层结构：observations / derived_states / interaction_context（+ policy 统一出口）
#   ② 硬件观测(origin=sensor) 与 模型推断(origin=model) 严格分层，推断一律 origin=inference
#   ③ 冲突解决：运动 + 视野正常 ⇒ “设备正在移动，但视野正常”（R3，info，不升级告警）
#   ④ 只说“画面不可用（疑似遮挡）”，绝不说“设备损坏”；唯一允许“故障”的是板端自报 IMU fail（R2）
#   ⑤ 追问只出选择题；回答绑定当前待确认追问（过期/非法 ⇒ 409/400）
# 用法： D:\Anaconda3\python.exe _week11_test.py
# 原理：把 server/app.py 复制进独立沙箱（自带空 photos/ 与空台账），import 后用 Flask
#       test_client() 打接口；绝不绑定端口、绝不写入真实数据。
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
SANDBOX = os.path.join(ROOT, '_week11_sandbox')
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
assert SANDBOX in A.UPLOAD_FOLDER and A.LEDGER_FILE, '沙箱隔离失败，中止'
print('  规则版本 %s · 运动窗口 %d 条（静止 ≤%.0f%% / 剧烈 >%.0f%%）· 画面有效期 %.0fs · 追问上限 %d'
      % (A.RULE_VERSION, A.CTX_MOTION_WINDOW_SAMPLES, A.CTX_MOTION_STILL_RATIO * 100,
         A.CTX_MOTION_SHAKE_RATIO * 100, A.CTX_VISION_VALID_SEC, A.CTX_MAX_QUESTIONS))

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


def now_ms():
    return int(time.time() * 1000)


def get_json(url):
    r = client.get(url)
    return r.get_json(), r.status_code


def post_json(url, payload):
    return client.post(url, data=json.dumps(payload), content_type='application/json')


def scene(dark=False, size=(320, 240)):
    """dark=True 合成“遮住镜头”的近黑图（灰度 < 40 → 遮挡初判）；否则正常场景图。"""
    rng = np.random.default_rng(11 if dark else 10)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    if dark:
        a[..., :] = 6 + rng.normal(0, 4, (h, w, 3))
    else:
        a[..., 1] = 120 + rng.normal(0, 16, (h, w))
        a[..., 0] = 55 + rng.normal(0, 10, (h, w))
        a[..., 2] = 50 + rng.normal(0, 10, (h, w))
    buf = io.BytesIO()
    Image.fromarray(np.clip(a, 0, 255).astype('uint8')).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def upload(data, collected_at_ms=None, trigger='web'):
    form = {'trigger': trigger, 'image': (io.BytesIO(data), 'photo.jpg')}
    if collected_at_ms is not None:
        form['collected_at_ms'] = str(collected_at_ms)
    return client.post('/api/device/upload_photo', data=form, content_type='multipart/form-data')


def push_imu(mags, last_ago=0.0, source='device'):
    """写 n 条真实采样：mags 为每条 |a| 的近似模长（拆到 az 上，判定只看相对波动）。"""
    with A.imu_lock:
        A.imu_history.clear()
        for i, m in enumerate(mags):
            A.imu_history.append({'t': round(time.time() - last_ago, 3), 'ax': 0.0, 'ay': 0.0, 'az': float(m),
                                  'source': source, 'collected_at_ms': None, 'received_at_ms': now_ms()})
        A.imu_last_real = 0.0 if last_ago is None else (time.time() - last_ago)
    A._set_imu_fail(False)


def set_task(status='IDLE'):
    with A.lock:
        A.task_state.update({'status': status, 'request_id': None, 'task_id': None, 'trigger_source': 'web',
                             'result': None, 'fail_reason': None, 'retake_of': None, 'prompt_id': None,
                             'accepted_at': time.time(), 'last_update': time.time()})


def layer_ids(payload, key='id'):
    return [s[key] for s in payload['derived_states']['items']]


def origin_ok(items):
    return all(i.get('origin') in ('sensor', 'model') for i in items)


def damage_guarded(txt):
    """允许出现“损坏”，但必须处于否定语境（不是设备损坏 / 不包装成“设备损坏”）—— 断言的是“没被升格”。"""
    i = txt.find('损坏')
    while i >= 0:
        seg = txt[max(0, i - 10):i]        # 取“损坏”之前的语境
        if not any(neg in seg for neg in ('不是', '不包装', '不得', '不能', '不判定', '而非')):
            return False
        i = txt.find('损坏', i + 2)
    return True


A.device_info['ip'] = '192.168.4.1'
A.device_info['last_seen'] = time.time()
A.device_info['rssi'] = -57
set_task()
note('A) 三层结构 + 规则版本：observations / derived_states / interaction_context')
d0, code0 = get_json('/api/context')
check('GET /api/context 返回 200 + status=ok', code0 == 200 and d0.get('status') == 'ok', str(code0))
check('接口带规则版本号 rule_version == v1.0', d0.get('rule_version') == A.RULE_VERSION == 'v1.0')
check('三层齐全且顺序固定（①证据 ②推理 ③交互）',
      [l['key'] for l in d0['layers']] == ['observations', 'derived_states', 'interaction_context']
      and all(k in d0 for k in ('observations', 'derived_states', 'interaction_context')))
check('① 证据层每行都带 origin(sensor|model) + 来源 + 时间戳',
      origin_ok(d0['observations']['items'])
      and all(i.get('source') and ('ts_ms' in i) for i in d0['observations']['items']),
      '%d 行（sensor %d / model %d）' % (d0['observations']['count'],
                                         d0['observations']['counts']['sensor'],
                                         d0['observations']['counts']['model']))
check('② 推理层每条都 origin=inference 且回指 rule_id + evidence_ids',
      all(s['origin'] == 'inference' and s['rule_id'] and s['evidence_ids']
          for s in d0['derived_states']['items'])
      and all(r['rule_id'] and r['derived'] for r in d0['derived_states']['applied_rules']))
check('③ 交互层含 已知事实(分层) / 待确认信息 / 追问 / 明确禁止断言',
      d0['interaction_context']['known_facts']['counts']['sensor'] > 0
      and d0['interaction_context']['known_facts']['counts']['model'] > 0
      and d0['interaction_context']['known_facts']['counts']['inference'] > 0
      and len(d0['interaction_context']['pending_confirmation']) >= 1
      and len(d0['interaction_context']['must_not_claim']) >= 4)
check('理由链可审计：命中规则表整条回传（when/derived/severity）',
      all('when' in r and 'derived' in r and 'severity' in r for r in d0['derived_states']['applied_rules']))
check('阈值只在后端：policy 出口含运动/画面/心跳/定位/追问全部参数',
      all(k in d0['policy'] for k in ('motion', 'vision_evidence', 'heartbeat', 'location', 'questions'))
      and d0['policy']['questions']['max_questions'] == A.CTX_MAX_QUESTIONS
      and d0['policy']['vision_evidence']['gray_block_max'] == A.BLOCKED_MAX_GRAY)


note('B) 取景被挡（近黑图）+ 网络在线 + IMU 静止 ⇒ R5“仅画面一路不可用”')
push_imu([9.8, 9.8, 9.8], last_ago=1.0)                    # 静止（ratio = 0）
r_b = upload(scene(dark=True), collected_at_ms=now_ms())   # 遮住镜头：灰度 < 40
jb, rid_b = r_b.get_json(), r_b.get_json().get('request_id')
A.device_info['last_seen'] = time.time()
db, _ = get_json('/api/context')
st_b = [s for s in db['derived_states']['items'] if s['id'] == 'camera_obstructed_but_system_ok']
check('暗图入库：遮挡初判 blocked=True（灰度 %s < %s）' % (jb.get('avg_gray'), A.BLOCKED_MAX_GRAY),
      bool(jb.get('blocked')), 'verdict=%s' % db['observations']['vision']['verdict'])
check('推出派生状态 camera_obstructed_but_system_ok（规则 R5）', bool(st_b))
check('画面这一路：只说“画面不可用（疑似遮挡）”，没有“损坏/故障”字样',
      st_b and '不可用' in st_b[0]['status_label'] and '损坏' not in st_b[0]['status_label']
      and '故障' not in st_b[0]['status_label']
      and '不是设备损坏/硬件故障' in st_b[0]['not_claimed'],
      st_b[0]['status_label'] if st_b else '')
check('没有任何派生状态把遮挡升格成“设备损坏”（出现“损坏”必须处于否定语境）',
      all('损坏' not in s['status_label'] and damage_guarded(s['explanation'])
          for s in db['derived_states']['items'])
      and 'camera_obstructed_but_system_ok' in db['policy']['rules'][4]['derived'])
check('IMU 静止时不会误报“设备在移动”', 'device_moving_vision_ok' not in layer_ids(db))
q_b = [q for q in db['interaction_context']['questions'] if q['kind'] == 'occlusion']
check('③ 交互层给出遮挡歧义的选择题（任务书示例句）',
      bool(q_b) and q_b[0]['question'] == '摄像头似乎被挡住了，是您有意遮挡还是需要重新抓拍？'
      and [o['value'] for o in q_b[0]['options']] == ['intentional_occlusion', 'need_retake', 'not_sure'],
      'ask=%s' % (q_b[0]['ask'] if q_b else None))
check('选择题每项都带 effect（note_only / retake / snooze）',
      all(o.get('effect') in ('note_only', 'retake', 'retry_location', 'snooze') for o in q_b[0]['options']))


note('C) 冲突解决：运动 + 视野正常 ⇒ R3“设备正在移动，但视野正常”（不升级告警）')
push_imu([9.8, 9.8, 9.8, 11.0], last_ago=1.0)              # 中位 9.8 / 最大偏离 1.2 → ratio ≈ 12% → moving
r_c = upload(scene(dark=False), collected_at_ms=now_ms())  # 正常画面 → AI 判常规场景
jc, rid_c = r_c.get_json(), r_c.get_json().get('request_id')
dc, _ = get_json('/api/context')
mv = dc['observations']['imu_motion']
check('IMU 运动口径：level=%s（Δ|a|/基线 = %.1f%%）' % (mv['level'], (mv['ratio'] or 0) * 100),
      mv['level'] in ('moving', 'shaking') and 'device_moving_vision_ok' in layer_ids(dc))
st_c = [s for s in dc['derived_states']['items'] if s['id'] == 'device_moving_vision_ok'][0]
check('状态名就是“设备正在移动，但视野正常”', st_c['status_label'] == '设备正在移动，但视野正常', st_c['status_label'])
check('规则 R3 严重度是 info（运动不是危险、不升级告警）',
      st_c['severity'] == 'info' and st_c['severity_label'] == '信息'
      and all(s['severity'] != 'warning' for s in dc['derived_states']['items']),
      'R3=%s · 本次主结论=%s（%s）' % (st_c['severity'], dc['derived_states']['primary_label'],
                                       dc['derived_states']['primary_severity']))
check('运动 + 视野正常不产生任何 warning 级结论（未被升格成危险/故障）',
      dc['derived_states']['primary_severity'] != 'warning'
      and not any('故障' in s['status_label'] for s in dc['derived_states']['items']))
check('R3 明示“没有断言什么”：不是危险 / 不是设备故障',
      '不是危险状态' in st_c['not_claimed'] and '不是设备故障' in st_c['not_claimed'])
check('冲突层显式给出 motion_vs_vision 的解决口径（resolved_by=R3）',
      any(c['id'] == 'motion_vs_vision' and c['resolved_by'] == 'R3'
          for c in dc['derived_states']['conflicts']),
      '；'.join(c['wording'] for c in dc['derived_states']['conflicts']))
check('运动场景同样不出现“损坏/故障”任何字样',
      all('损坏' not in s['status_label'] and '故障' not in s['status_label'] for s in dc['derived_states']['items']))


note('D) 唯一允许说“故障”的情形：板端自报 IMU fail（R2），且不牵连画面/网络两路')
push_imu([9.8, 9.8, 9.8], last_ago=1.0)
A._set_imu_fail(True, detail='QMA6100P 自检未通过（板端上报）')
upload(scene(dark=False), collected_at_ms=now_ms())               # 画面仍正常
A.device_info['last_seen'] = time.time()
dd, _ = get_json('/api/context')
st_d = [s for s in dd['derived_states']['items'] if s['id'] == 'imu_hardware_fault']
check('板端自报 fail → 派生 imu_hardware_fault（规则 R2）', bool(st_d) and st_d[0]['rule_id'] == 'R2')
check('这条才允许出现“故障”，且只作用于 IMU 这一路',
      st_d and '故障' in st_d[0]['status_label'] and '不是整机损坏' in st_d[0]['not_claimed'],
      st_d[0]['status_label'] if st_d else '')
check('故障未牵连画面：画面正常时不会凭空出现“画面不可用/设备损坏”',
      'camera_obstructed_but_system_ok' not in layer_ids(dd)
      and dd['observations']['vision']['verdict'] == 'ok')
check('冲突层给出 imu_fault_vs_vision_ok（resolved_by=R2，claimed_fault=True）',
      any(c['id'] == 'imu_fault_vs_vision_ok' and c['resolved_by'] == 'R2' and c['claimed_fault']
          for c in dd['derived_states']['conflicts']))
A._set_imu_fail(False)


note('E) 心跳中断 ⇒ R1（历史观测不得冒充当前）+ 断网追问（选择题）')
push_imu([9.8, 9.8, 9.8], last_ago=1.0)
upload(scene(dark=False), collected_at_ms=now_ms())
A.device_info['last_seen'] = time.time() - (A.DEVICE_ONLINE_WINDOW + 5.0)   # 超过心跳窗口
de, _ = get_json('/api/context')
st_e = [s for s in de['derived_states']['items'] if s['id'] == 'device_offline']
check('推出 device_offline（规则 R1，severity=warning）', bool(st_e) and st_e[0]['severity'] == 'warning')
check('R1 措辞：只说“心跳中断”，绝不断言断电/损坏',
      '未收到心跳期间的数据一律按历史观测量对待' in st_e[0]['not_claimed'])
check('冲突层给出 offline_but_fresh（新鲜观测 ≠ 网络在线）',
      any(c['id'] == 'offline_but_fresh' for c in de['derived_states']['conflicts']))
check('断网时给“需要我做什么”的选择题（选项均为可执行动作或静默）',
      any(q['kind'] == 'device_offline' and [o['value'] for o in q['options']] ==
          ['check_device', 'retry_later', 'not_sure'] for q in de['interaction_context']['questions']))
check('待确认信息明示“板端是否真的断电（只能确认收不到心跳）”',
      any('断电' in u for u in de['interaction_context']['pending_confirmation']))


note('F) 追问回答：绑定当前待确认追问；过期 ⇒ 409，非法选项 ⇒ 400（绝不记假回答）')
A.device_info['last_seen'] = time.time()
r_f = upload(scene(dark=True), collected_at_ms=now_ms(), trigger='retry')
jf = r_f.get_json()
df, _ = get_json('/api/context')
q_occ = [q for q in df['interaction_context']['questions'] if q['kind'] == 'occlusion' and q['ask']][0]
check('遮挡追问处于 ask=True 且绑定本次 request_id/filename（可溯源）',
      q_occ['request_id'] == jf['request_id'] and q_occ['filename'] == jf['filename'],
      '%s / %s' % (q_occ['request_id'], q_occ['filename']))
r_bad = post_json('/api/context_answer', {'question_id': q_occ['question_id'], 'choice': '随便选'})
check('非法选项 ⇒ 400 bad_choice（并回传合法选项清单）',
      r_bad.status_code == 400 and r_bad.get_json()['status'] == 'bad_choice',
      str(r_bad.get_json().get('msg')))
r_400 = post_json('/api/context_answer', {'question_id': q_occ['question_id']})
check('缺 choice ⇒ 400 bad_request', r_400.status_code == 400 and r_400.get_json()['status'] == 'bad_request')
ra = post_json('/api/context_answer', {'question_id': q_occ['question_id'], 'choice': 'need_retake',
                                       'request_id': jf['request_id'], 'note': '用户点了“需要重新抓拍”'})
ja = ra.get_json()
check('回答成功：status=ok + 选项回执（label/effect）',
      ra.status_code == 200 and ja['status'] == 'ok' and ja['effect'] == 'retake'
      and ja['choice_label'].startswith('📷'), str(ja.get('msg')))
check('next_action 明确前端要做的事（triggerCapture + retake_of 溯源）',
      ja['next_action'] and ja['next_action']['type'] == 'retake'
      and ja['next_action']['command'] == 'triggerCapture'
      and ja['next_action']['request_id'] == jf['request_id'])
entry_f = A.ledger_find_any(filename=jf['filename'])
check('回答写回台账（只追加 ctx_* 字段，不新建记录）',
      ja['ledger_updated'] is True and entry_f.get('ctx_choice') == 'need_retake'
      and entry_f.get('ctx_effect') == 'retake' and entry_f.get('ctx_rule_version') == A.RULE_VERSION
      and entry_f.get('ai_status') is not None)
r_dup = post_json('/api/context_answer', {'question_id': q_occ['question_id'], 'choice': 'not_sure'})
check('重复回答同一条 ⇒ 409（已作答，不重复记录）',
      r_dup.status_code == 409 and r_dup.get_json()['status'] == 'expired', str(r_dup.status_code))
r_gone = post_json('/api/context_answer', {'question_id': 'q_occlusion_不存在.jpg', 'choice': 'need_retake'})
check('对不存在的追问回答 ⇒ 409（证据已变，不记录）',
      r_gone.status_code == 409 and r_gone.get_json()['status'] == 'expired')
df2, _ = get_json('/api/context')
q_after = [q for q in df2['interaction_context']['questions'] if q['question_id'] == q_occ['question_id']][0]
check('回答后同一追问被压制（ask=False + 原因），但仍回传可解释',
      q_after['ask'] is False and '已作答' in (q_after['suppressed_reason'] or '')
      and q_after['answered_choice'] == 'need_retake')
check('回答历史可追溯（answers 保留 谁/何时/选了什么）',
      any(a['choice'] == 'need_retake' and a['answered_at_ms'] for a in df2['interaction_context']['answers']))


note('G) 可溯源：?request_id= 指定某一次采集（本次 ≠ 最新）')
dg, _ = get_json('/api/context?request_id=%s' % rid_b)
check('指定 request_id 时 topic 绑定该次，画面证据取该次的结论',
      dg['topic']['request_id'] == rid_b and dg['topic']['bound_to_latest'] is False
      and dg['observations']['vision']['request_id'] == rid_b,
      'verdict=%s' % dg['observations']['vision']['verdict'])
check('topic 说明“默认绑定最近一次采集”（可溯源要求）', '最近一次采集' in dg['topic']['note'])
dg2, _ = get_json('/api/context')
check('不带参数 ⇒ 绑定最近一次（bound_to_latest=True）', dg2['topic']['bound_to_latest'] is True)


note('H) 输出 /api/context 样例（写入 _w11_context_sample.json）')
with open(os.path.join(ROOT, '_w11_context_sample.json'), 'w', encoding='utf-8') as f:
    json.dump(dc, f, ensure_ascii=False, indent=2)
print('  样例已保存：_w11_context_sample.json（%d 字节，规则 %s）'
      % (os.path.getsize(os.path.join(ROOT, '_w11_context_sample.json')), dc['rule_version']))

failed = [r for r in results if not r[1]]
print('\n===== week11 结果：%d/%d 通过 =====' % (len(results) - len(failed), len(results)))
for label, _, extra in failed:
    print('  [FAIL] ' + label + ('  ' + extra if extra else ''))
print('结论：' + ('全部通过' if not failed else '存在失败项'))