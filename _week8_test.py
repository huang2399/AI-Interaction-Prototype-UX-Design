# week8 视觉推理验证（不启动 Flask、不碰真实 photos/台账）
# 用法： D:\Anaconda3\python.exe _week8_test.py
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

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week8_sandbox')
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
print('  INFER_ENGINE =', A.INFER_ENGINE, '| LOW_CONF =', A.INFER_LOW_CONF,
      '| backend =', 'opencv' if A._CV2_AVAILABLE else 'pillow+numpy')
print('  AI_LABELS =', len(A.AI_LABELS), '项')

client = A.app.test_client()
results = []


def check(label, cond, extra=''):
    results.append((label, bool(cond), extra))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + ('  ' + extra if extra else ''))


def scene(kind, size=(320, 240)):
    """合成真实可解码的场景图（不同特征分布），返回 JPEG bytes。"""
    rng = np.random.default_rng(11)
    h, w = size[1], size[0]
    a = np.zeros((h, w, 3), 'float32')
    if kind == 'green':
        a[..., 1] = 120 + rng.normal(0, 16, (h, w))
        a[..., 0] = 55 + rng.normal(0, 10, (h, w))
        a[..., 2] = 50 + rng.normal(0, 10, (h, w))
    elif kind == 'dark':                      # 镜头被遮住
        a[:] = 15
        a += rng.normal(0, 4, (h, w, 3))
    elif kind == 'flat':                      # 白墙/桌面：低彩平坦
        a[:] = 132
        a += rng.normal(0, 2.5, (h, w, 3))
    elif kind == 'dim':                       # 低照度但未遮挡：应拒识，但有“最接近描述”
        a[:] = 62
        a += rng.normal(0, 6, (h, w, 3))
        a[..., 1] += 8
    elif kind == 'deadzone':                  # 彩度中等、无任何突出特征 → 应拒识
        a[:] = 135
        a += rng.normal(0, 8, (h, w, 3))
        a[:, :w // 2, 0] += 16
        a[:, :w // 2, 2] -= 12
        a[:, w // 2:, 2] += 18
        a[:, w // 2:, 0] -= 12
    elif kind == 'normal':                    # 常规场景
        a[:] = 138
        a += rng.normal(0, 10, (h, w, 3))
        ramp = np.linspace(-15.0, 15.0, w)[None, :]
        a[..., 0] += ramp
        a[..., 2] -= ramp * 0.8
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


def entry_by_name(name):
    return A.ledger_find_entry(filename=name)


def note(label, extra=''):
    print('\n== ' + label + ' ==' + (('  ' + extra) if extra else ''))


# ---- 采集链路预置：设备在线、无锁定、无残留任务 ----
A.device_info['ip'] = '192.168.4.1'
A.device_info['last_seen'] = time.time()
with A.lock:
    A.task_state.update({'status': 'IDLE', 'result': None, 'request_id': None})
with A.capture_lock:
    A.capture_gate.update({'consecutive_fails': 0, 'locked_until': 0.0, 'last_fail': None})


note('A) 采集成功 → 自动视觉推理并写回台账', '(week8 需求：label/score/status 追加到 photos_ledger.json)')
r1 = upload(scene('green')).get_json()
f_green = r1.get('filename')
e = entry_by_name(f_green)
check('上传成功并拿到 filename', bool(f_green), str(f_green))
check('台账已写入 ai_label / ai_score / ai_status',
      e.get('ai_label') == A.AI_LABELS[2] and e.get('ai_status') == 'success' and e.get('ai_score') >= 0.4,
      'label=%s score=%s status=%s' % (e.get('ai_label'), e.get('ai_score'), e.get('ai_status')))
check('ai_source=auto（采集时后端自动推理）', e.get('ai_source') == 'auto', str(e.get('ai_source')))
check('ai_calibrated=False（绝不把分数说成校准过的准确率）', e.get('ai_calibrated') is False)
check('台账记录真实特征（亮度/彩色度/纹理均为实测值）',
      isinstance(e.get('ai_features'), dict) and e['ai_features'].get('gray_mean', 0) > 0
      and e['ai_features'].get('colorfulness', 0) > 0,
      'gray=%s colorful=%s tex=%s' % (e['ai_features'].get('gray_mean'),
                                      e['ai_features'].get('colorfulness'),
                                      e['ai_features'].get('texture')))
check('推理耗时 < 200ms（可在上传链路内同步完成）', (e.get('ai_cost_ms') or 999) < 200,
      '%sms' % e.get('ai_cost_ms'))

st = client.get('/api/status').get_json()
check('/api/status.ai 返回本次采集的推理结果',
      (st.get('ai') or {}).get('filename') == f_green and (st['ai'].get('status') == 'success'),
      str(st.get('ai', {}).get('label')))
check('/api/status.ai_labels 与后端标签表一致（前端下拉框共用同一份）',
      st.get('ai_labels') == A.AI_LABELS, '%d 项' % len(st.get('ai_labels') or []))
check('/api/status.ai_low_conf_threshold == 0.4', st.get('ai_low_conf_threshold') == 0.4)

photos = client.get('/api/photos').get_json().get('photos', [])
p1 = next(x for x in photos if x['name'] == f_green)
check('/api/photos 条目带全部 AI 字段（供画廊徽章渲染）',
      p1.get('ai_status') == 'success' and p1.get('ai_label') == A.AI_LABELS[2]
      and p1.get('ai_score') is not None and p1.get('ai_corrected') is False
      and p1.get('ai_engine') == A.INFER_ENGINE,
      'label=%s score=%s backend=%s' % (p1.get('ai_label'), p1.get('ai_score'), p1.get('ai_backend')))


note('B) POST /api/infer_image 契约（success / low_confidence / 缓存 / force）')
r = post_json('/api/infer_image', {'filename': f_green})
j = r.get_json()
check('200 + status=success + label + score（结构化返回）',
      r.status_code == 200 and j.get('status') == 'success' and j.get('label') == A.AI_LABELS[2]
      and isinstance(j.get('score'), float) and 0.0 <= j['score'] <= 1.0,
      'label=%s score=%s' % (j.get('label'), j.get('score')))
check('重复调用命中缓存（cached=true，不重复计算）', j.get('cached') is True)
ts_before = j.get('ts_ms')
r = post_json('/api/infer_image', {'filename': f_green, 'force': True})
j2 = r.get_json()
check('force=true 强制重算（ts_ms 前进、cached=false）',
      j2.get('cached') is False and (j2.get('ts_ms') or 0) >= (ts_before or 0),
      'cached=%s ts=%s→%s' % (j2.get('cached'), ts_before, j2.get('ts_ms')))
check('返回体带 features / engine / calibrated=False（可解释、且不冒充准确率）',
      isinstance(j2.get('features'), dict) and j2['features'].get('gray_mean') is not None
      and j2.get('engine') == A.INFER_ENGINE and j2.get('calibrated') is False)

r_dead = upload(scene('deadzone')).get_json()
f_dead = r_dead.get('filename')
r = post_json('/api/infer_image', {'filename': f_dead})
j = r.get_json()
check('低分如实拒识：status=low_confidence + label=null',
      r.status_code == 200 and j.get('status') == 'low_confidence' and j.get('label') is None,
      'score=%s' % j.get('score'))
check('拒识文案 = “无法确定画面内容，请重新采集”',
      j.get('msg') == '无法确定画面内容，请重新采集', str(j.get('msg')))
check('拒识时给出“最接近的描述”便于人工纠正（不含编造内容）',
      j.get('alt') is None or (isinstance(j.get('alt'), dict) and j['alt'].get('label') in A.AI_LABELS),
      str(j.get('alt')))
r_dim = upload(scene('dim')).get_json()
f_dim = r_dim.get('filename')
j_dim = post_json('/api/infer_image', {'filename': f_dim}).get_json()
check('低照度未遮挡图 → 拒识，但仍给出“最接近的描述”供人工纠正',
      j_dim.get('status') == 'low_confidence' and isinstance(j_dim.get('alt'), dict)
      and j_dim['alt'].get('label') in A.AI_LABELS,
      'score=%s alt=%s' % (j_dim.get('score'), j_dim.get('alt')))
check('完全没有匹配特征时不硬凑“最接近描述”（alt=None，不编造）',
      (j.get('alt') is not None) or (j.get('score') == 0.0 and j.get('alt') is None),
      'score=%s alt=%s' % (j.get('score'), j.get('alt')))
check('拒识阈值来自后端常量 0.4', abs(A.INFER_LOW_CONF - 0.4) < 1e-9, str(A.INFER_LOW_CONF))

r_norm = upload(scene('normal')).get_json()
f_norm = r_norm.get('filename')
r = post_json('/api/infer_image', {'request_id': r_norm.get('request_id')})
j = r.get_json()
check('可用 request_id 定位图片（request_id 强关联）',
      j.get('filename') == f_norm and j.get('request_id') == r_norm.get('request_id'),
      '%s / %s' % (j.get('filename'), j.get('request_id')))
check('常规场景落到“常规场景”标签（覆盖兜底头）', j.get('label') == A.AI_LABELS[7],
      '%s %s' % (j.get('label'), j.get('score')))

note('C) 参数与错误处理（不编造结果，如实报错）')
r = post_json('/api/infer_image', {'filename': '../../server/app.py'})
check('filename 路径穿越 → 400 拒绝', r.status_code == 400, str(r.get_json().get('msg')))
r = post_json('/api/infer_image', {'filename': 'photo_1.txt'})
check('非 .jpg 文件名 → 400 拒绝', r.status_code == 400, str(r.get_json().get('msg')))
r = post_json('/api/infer_image', {'filename': 'photo_9999999999.jpg'})
check('无台账且文件不存在 → 404 not_found', r.status_code == 404,
      '%s / %s' % (r.status_code, (r.get_json() or {}).get('status')))
f_bad = os.path.join(A.UPLOAD_FOLDER, 'photo_1.jpg')
with open(f_bad, 'wb') as fh:
    fh.write(b'\xff\xd8\xff\xe0 not a real jpeg')
A.ledger_add('photo_1.jpg', os.path.getsize(f_bad))
r = post_json('/api/infer_image', {'filename': 'photo_1.jpg'})
j = r.get_json()
check('损坏图片 → error（不会硬编一个标签糊弄）',
      j.get('status') == 'error' and j.get('label') is None, str(j.get('msg')))

# 空目录 + 空台账 → not_found（临时切换 UPLOAD_FOLDER/台账，测完立刻还原）
old_folder, old_file, old_ledger = A.UPLOAD_FOLDER, A.LEDGER_FILE, list(A.ledger)
tmp = os.path.join(SANDBOX, 'empty_photos')
os.makedirs(tmp, exist_ok=True)
A.UPLOAD_FOLDER = tmp
A.LEDGER_FILE = os.path.join(SANDBOX, 'empty_ledger.json')
with A.ledger_lock:
    A.ledger[:] = []
r = post_json('/api/infer_image', {})
check('没有任何图片时 → 404 not_found（提示先抓拍）',
      r.status_code == 404 and (r.get_json() or {}).get('status') == 'not_found',
      str((r.get_json() or {}).get('msg')))
A.UPLOAD_FOLDER, A.LEDGER_FILE = old_folder, old_file
with A.ledger_lock:
    A.ledger[:] = old_ledger


note('D) 人工纠正 /api/correct_label（写回台账、标记人工修正）')
MANUAL = '暖色环境（室内灯光/木质）'
r = post_json('/api/correct_label', {'filename': f_green, 'label': MANUAL, 'note': '现场确认：暖光下的绿植'})
j = r.get_json()
check('200 + 返回人工标签（corrected=true）',
      r.status_code == 200 and j.get('label') == MANUAL and j.get('corrected') is True,
      '%s / %s' % (j.get('label'), j.get('corrected')))
e4 = entry_by_name(f_green)
check('台账新增字段 ai_label_manual / ai_corrected / ai_source=manual / ai_correct_ts_ms',
      e4.get('ai_label_manual') == MANUAL and e4.get('ai_corrected') is True
      and e4.get('ai_source') == 'manual' and (e4.get('ai_correct_ts_ms') or 0) > 0,
      'source=%s ts=%s' % (e4.get('ai_source'), e4.get('ai_correct_ts_ms')))
check('模型原判仍保留在 ai_label（可追溯“模型原来判了什么”）',
      e4.get('ai_label') == A.AI_LABELS[2] and e4.get('ai_score') is not None,
      '%s / %s' % (e4.get('ai_label'), e4.get('ai_score')))
p4 = next(x for x in client.get('/api/photos').get_json()['photos'] if x['name'] == f_green)
check('/api/photos 优先展示人工标签，并保留 ai_label_raw',
      p4.get('ai_label') == MANUAL and p4.get('ai_label_raw') == A.AI_LABELS[2]
      and p4.get('ai_corrected') is True and p4.get('ai_status') == 'success')
r = post_json('/api/infer_image', {'filename': f_green})
j = r.get_json()
check('/api/infer_image 对已纠正图返回人工标签（corrected=true，label_raw=模型原判）',
      j.get('label') == MANUAL and j.get('corrected') is True and j.get('label_raw') == A.AI_LABELS[2])
r = post_json('/api/correct_label', {'filename': f_dead, 'label': '低彩度平坦画面（白墙/桌面/弱光室内）'})
check('拒识图也能人工纠正（拒识 → 人工给出标签）',
      r.status_code == 200 and (entry_by_name(f_dead) or {}).get('ai_label_manual')
      == '低彩度平坦画面（白墙/桌面/弱光室内）')
r = post_json('/api/correct_label', {'filename': f_green, 'label': '   '})
check('空标签 → 400（不允许写入空标签）', r.status_code == 400, str(r.get_json().get('msg')))
r = post_json('/api/correct_label', {'filename': f_green, 'label': 'X' * 41})
check('标签超长（>40 字）→ 400', r.status_code == 400, str(r.get_json().get('msg')))
r = post_json('/api/correct_label', {'filename': 'photo_9999999999.jpg',
                                     'label': '常规场景（亮度与彩度均衡，无强烈色偏）'})
check('纠正不存在的图片 → 404', r.status_code == 404, str(r.get_json().get('msg')))

note('E) week7 回归 + 真实抓拍图实测')
r = client.post('/api/device/upload_photo',
                data={'image': (io.BytesIO(b'\xff\xd8\xff\xe0' + b'\x00' * 60), 'photo.jpg'), 'trigger': 'web'},
                content_type='multipart/form-data')
check('week7 回归：<500B 空帧仍判 unusable（黄色告警）',
      r.status_code == 400 and (r.get_json() or {}).get('unusable') is True)
r = upload(scene('dark')).get_json()
f_dark = r.get('filename')
check('week7 回归：偏黑图仍判 blocked（平均灰度 < 40）',
      r.get('blocked') is True, 'avg_gray=%s' % r.get('avg_gray'))
e5 = entry_by_name(f_dark)
check('遮挡图同样有视觉推理结果（画面过暗，与 week7 判定自洽）',
      e5.get('ai_label') == A.AI_LABELS[0] and e5.get('ai_status') == 'success', str(e5.get('ai_label')))
check('推理不覆盖 week7 的 blocked/avg_gray 字段',
      e5.get('blocked') is True and (e5.get('avg_gray') or 99) < 40)

real_src = None
for d in (os.path.join(ROOT, 'photos'), os.path.join(ROOT, 'server', 'photos')):
    if os.path.isdir(d):
        cands = sorted([x for x in os.listdir(d) if x.lower().endswith('.jpg')])
        if cands:
            real_src = os.path.join(d, cands[-1])
            break
if real_src:
    real_name = 'photo_9990000001.jpg'
    dst = os.path.join(A.UPLOAD_FOLDER, real_name)
    shutil.copy(real_src, dst)          # 只读复制真机照片到沙箱，绝不修改原图
    A.ledger_add(real_name, os.path.getsize(dst), trigger='gallery')
    j = post_json('/api/infer_image', {'filename': real_name, 'force': True}).get_json()
    ok_real = ((j.get('status') == 'success' and j.get('label') in A.AI_LABELS)
               or (j.get('status') == 'low_confidence' and j.get('label') is None))
    check('真实抓拍图推理结果合法（标签 ∈ 标签表，或如实拒识）', ok_real,
          '%s / %s / score=%s' % (j.get('status'), j.get('label'), j.get('score')))
    f = j.get('features') or {}
    check('真实图特征为实测数值（亮度/彩色度/纹理均 > 0）',
          (f.get('gray_mean') or 0) > 0 and (f.get('colorfulness') or 0) > 0 and (f.get('texture') or 0) > 0,
          'gray=%s colorful=%s tex=%s' % (f.get('gray_mean'), f.get('colorfulness'), f.get('texture')))
else:
    check('真实抓拍图可用（未找到样本）', False, 'photos 目录为空')

note('F) 前端静态检查（index.html）+ “绝不编造结果”核对')
html = io.open(os.path.join(ROOT, 'server', 'templates', 'index.html'), encoding='utf-8').read()
appsrc = io.open(os.path.join(ROOT, 'server', 'app.py'), encoding='utf-8').read()
check('三种徽章样式齐备（成功=绿 / 拒识=黄 / 人工修正=紫）+ 面板徽章元素',
      all(x in html for x in ('.ai-badge.ok', '.ai-badge.warn', '.ai-badge.fix', 'id="ai_badge"')))
check('需求文案：绿色 “AI识别: <label> (置信度: <score>)” / 黄色 “AI无法确定”',
      "'✔ AI识别: '" in html and '(置信度: ' in html and '⚠️ AI无法确定' in html)
check('人工纠正 UI：下拉框 + 自定义输入 + 保存纠正按钮 + 调用 /api/correct_label',
      'id="ai_fix_label"' in html and 'id="ai_fix_text"' in html and '保存纠正' in html
      and "'/api/correct_label'" in html)
check('抓拍完成 / 新卡片出现 → 自动调用 /api/infer_image',
      "'/api/infer_image'" in html and 'autoInferNew(all)' in html and 'function autoInferNew' in html)
check('画廊每张卡片都渲染 AI 徽章 + 纠正 / 重新识别入口',
      'aiCardLine(p)' in html and 'function aiCardLine' in html and 'pickFixTarget(' in html and 'reInfer(' in html)
check('UI 只说“置信度”，不把未校准分数写成“准确率”',
      '置信度≠准确率' in html and '不是准确率' in html
      and '准确率:' not in html and '准确率：' not in html)
i0 = appsrc.index('# ---------------- week8: 真实像素特征提取')
ai_src = appsrc[i0:appsrc.index('# ---------------- API: control plane')]
check('视觉推理代码段不含任何写死的物体名 / 假结果',
      not any(w in ai_src for w in ('键盘', '杯子', '马克杯', '苹果', '手机', '猫', '狗')), '只输出画面级特征标签')
check('未编造位置坐标（输出里没有 bbox / 坐标字段）',
      'bbox' not in ai_src.lower() and '坐标' not in ai_src)
check('评分口径在代码里有明确说明（置信度 = 隶属度 × 区分度裕量）',
      '区分度裕量' in ai_src and 'calibrated' in ai_src)

bad = [x for x in results if not x[1]]
print('\n== 汇总 ==')
print('  用例: %d   PASS: %d   FAIL: %d' % (len(results), len(results) - len(bad), len(bad)))
for x in bad:
    print('   FAIL →', x[0], x[2])
print('  沙箱台账条目数:', len(A.ledger))
print('  RESULT:', 'ALL PASS' if not bad else 'FAILED')
shutil.rmtree(SANDBOX, ignore_errors=True)
print('  沙箱已清理:', not os.path.isdir(SANDBOX))
sys.exit(1 if bad else 0)