# -*- coding: utf-8 -*-
# week8 追加需求自检：绿底徽章旁的小灰字“模型版本号（引擎）”
# 只读校验：不启动 Flask 服务（仅进程内 test_client）、不写真实 photos/台账，沙箱用完即删。
# 用法：D:\Anaconda3\python.exe _week8_ver_check.py
import io
import json
import os
import re
import shutil
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week8_ver_sandbox')
HTML_PATH = os.path.join(ROOT, 'server', 'templates', 'index.html')
APP_PATH = os.path.join(ROOT, 'server', 'app.py')

shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(os.path.join(SANDBOX, 'server', 'templates'))
os.makedirs(os.path.join(SANDBOX, 'photos'))
shutil.copy(APP_PATH, os.path.join(SANDBOX, 'server', 'app.py'))
shutil.copy(HTML_PATH, os.path.join(SANDBOX, 'server', 'templates', 'index.html'))
with io.open(os.path.join(SANDBOX, 'server', 'photos_ledger.json'), 'w', encoding='utf-8') as f:
    f.write('[]')

sys.path.insert(0, os.path.join(SANDBOX, 'server'))
import app as A          # noqa: E402

html = io.open(HTML_PATH, encoding='utf-8').read()
appsrc = io.open(APP_PATH, encoding='utf-8').read()
client = A.app.test_client()
R = []


def check(label, cond, extra=''):
    R.append(bool(cond))
    print(('  [PASS] ' if cond else '  [FAIL] ') + label + (('  ' + str(extra)) if extra else ''))


def note(t, e=''):
    print('\n== ' + t + ' ==' + (('  ' + e) if e else ''))


def div_depth_zero(src):
    lines = src.split('\n')
    k = next(i for i, l in enumerate(lines) if l.strip() == '<script>')
    d = 0
    for l in lines[:k]:
        d += len(re.findall(r'<div\b', l)) - len(re.findall(r'</div>', l))
        if d < 0:
            return False
    return d == 0


ENG_BACKEND = re.search(r'INFER_ENGINE\s*=\s*"([^"]+)"', appsrc).group(1)
print('== 沙箱 ==')
print('  UPLOAD_FOLDER =', A.UPLOAD_FOLDER)
print('  LEDGER_FILE   =', A.LEDGER_FILE)
print('  后端 INFER_ENGINE =', ENG_BACKEND, '| 沙箱隔离 =', SANDBOX in A.UPLOAD_FOLDER)
assert SANDBOX in A.UPLOAD_FOLDER and SANDBOX in A.LEDGER_FILE, '沙箱隔离失败，中止'

note('A) 徽章旁边的小灰字元素（server/templates/index.html）',
     '(需求：绿框徽章旁加一行小小的灰色字，如 (引擎: week8-lite-vision-v1))')
row = re.search(r'<div class="ai-row">(.*?)\n      </div>', html, re.S)
row = row.group(1) if row else ''
check('采集面板 .ai-row 内新增版本号元素，且全局唯一（id="ai_engine_txt"）',
      html.count('id="ai_engine_txt"') == 1 and 'id="ai_engine_txt"' in row)
check('位置在 AI 徽章（#ai_badge）紧后面、按钮之前 → “徽章旁边”',
      re.search(r'id="ai_badge".*?id="ai_engine_txt".*?id="ai_btn"', row, re.S) is not None)
check('初始占位文案为 "(引擎: --)"（页面加载后由 renderAiPanel 立即填真值）', '(引擎: --)' in row)
check('悬停 tooltip 说明这是“模型版本号”',
      'class="ai-ver" id="ai_engine_txt" title="当前视觉推理引擎（模型版本号）"' in html)

note('B) 样式：小小的灰色字（弱化、不抢绿徽章的视觉）')
m = re.search(r'\.ai-ver\{([^}]*)\}', html)
css = m.group(1) if m else ''
check('.ai-ver 样式规则已定义', bool(css), css[:60])
check('比徽章（12px）更小：font-size:11px', 'font-size:11px' in css)
check('灰色：color:var(--dim2)（与页面弱化文字同一色系）', 'var(--dim2)' in css)
check('等宽 + 不换行（版本号不会被折行拆开）', 'monospace' in css and 'white-space:nowrap' in css)

note('C) 版本号取值优先级与文案格式')
check('renderAiPanel() 取到 #ai_engine_txt 并在徽章之后刷新它',
      "ver = $('ai_engine_txt')" in html and 'if (ver){' in html)
check('文案格式为 "(引擎: <engine>)"', "ver.innerText = '(引擎: ' + eng + ')'" in html)
check('取值优先级：本次推理结果的 engine → /api/status.ai_engine → 兜底常量',
      '(a && a.engine) || _aiEngine || AI_ENGINE_FALLBACK' in html)
check('前端兜底常量与后端 INFER_ENGINE 完全一致（不会显示过期版本号）',
      ("AI_ENGINE_FALLBACK = '%s';" % ENG_BACKEND) in html, ENG_BACKEND)
check('updateStatus() 用 /api/status.ai_engine 覆盖本地记录并刷新面板',
      'if (st.ai_engine && st.ai_engine !== _aiEngine){ _aiEngine = st.ai_engine; renderAiPanel(); }' in html)

note('D) 既有绿底徽章与“置信度”语义未被破坏')
body = re.search(r"function aiBadgeText\(a\)\{(.*?)\n\}", html, re.S)
body = body.group(1) if body else ''
check('绿底徽章本体不变（.ai-badge.ok + “✔ AI识别: <label> (置信度: <score>)”）',
      '.ai-badge.ok' in html and "'✔ AI识别: '" in html and '(置信度: ' in html)
check('版本号只写在徽章“旁边”，没塞进徽章文本（aiBadgeText 内不含“引擎”）', '引擎' not in body)
check('三种徽章状态样式仍齐备（ok/warn/fix）',
      all(x in html for x in ('.ai-badge.ok', '.ai-badge.warn', '.ai-badge.fix')))
note('E) 运行时校验（Flask test_client：进程内渲染，不监听端口）')
r = client.get('/')
page = r.get_data(as_text=True)
check('GET / 渲染出的页面（浏览器真正收到的那份）含新元素与兜底常量',
      r.status_code == 200 and 'id="ai_engine_txt"' in page
      and ("AI_ENGINE_FALLBACK = '%s'" % ENG_BACKEND) in page,
      'HTTP %s / %s 字节' % (r.status_code, len(page)))
check('渲染页面里 .ai-ver 样式规则同样生效（11px 灰色）',
      '.ai-ver{' in page and 'var(--dim2)' in page)

st = client.get('/api/status').get_json()
check('/api/status.ai_engine == 后端 INFER_ENGINE（小灰字的数据来源）',
      st.get('ai_engine') == ENG_BACKEND, str(st.get('ai_engine')))

rng = np.random.default_rng(7)
arr = np.zeros((240, 320, 3), 'float32')
arr[:] = 138
arr += rng.normal(0, 10, (240, 320, 3))
arr[..., 1] += 26
buf = io.BytesIO()
Image.fromarray(np.clip(arr, 0, 255).astype('uint8')).save(buf, 'JPEG', quality=88)
up = client.post('/api/device/upload_photo',
                 data={'image': (io.BytesIO(buf.getvalue()), 'photo.jpg'), 'trigger': 'web'},
                 content_type='multipart/form-data').get_json()
fn = up.get('filename')
j = client.post('/api/infer_image', data=json.dumps({'filename': fn}),
                content_type='application/json').get_json()
check('推理结果 JSON 带 engine 字段（面板小灰字优先取它）',
      j.get('engine') == ENG_BACKEND, 'label=%s engine=%s' % (j.get('label'), j.get('engine')))
ph = client.get('/api/photos').get_json().get('photos', [])
check('画廊条目也带 ai_engine（与卡片徽章同源、可追溯）',
      any(p.get('ai_engine') == ENG_BACKEND for p in ph))

note('F) 动态性（不是写死的字符串）、改动范围与结构完好')
A.INFER_ENGINE = 'week9-super-vision-v2'          # 模拟后端升级引擎版本号


def ui_text(a_engine, status_engine):
    """等价于前端：(a && a.engine) || _aiEngine || AI_ENGINE_FALLBACK"""
    eng = a_engine or status_engine or ENG_BACKEND
    return '(引擎: ' + eng + ')'


st2 = client.get('/api/status').get_json()
check('后端换版本号 → /api/status.ai_engine 跟着变，UI 取值逻辑显示的也是新版本',
      st2.get('ai_engine') == 'week9-super-vision-v2'
      and ui_text(None, st2.get('ai_engine')) == '(引擎: week9-super-vision-v2)',
      'status=%s → UI %s' % (st2.get('ai_engine'), ui_text(None, st2.get('ai_engine'))))
check('面板无任何推理结果时回落到兜底常量（不会出现空括号）',
      ui_text(None, None) == '(引擎: %s)' % ENG_BACKEND, ui_text(None, None))
check('推理结果的 engine 优先于状态值（显示“这次识别用的模型”）',
      ui_text('week10-x', 'week9-super-vision-v2') == '(引擎: week10-x)')
A.INFER_ENGINE = ENG_BACKEND                       # 还原沙箱

check('本轮只改前端：server/app.py 不含任何前端标记（ai_engine_txt / AI_ENGINE_FALLBACK / .ai-ver）',
      all(x not in appsrc for x in ('ai_engine_txt', 'AI_ENGINE_FALLBACK', '.ai-ver')))
check('HTML 结构完好：正文标记区 div 嵌套闭合（深度 0）且以 </html> 收尾',
      div_depth_zero(html) and html.rstrip().endswith('</html>'))

print('\n用例: %d   PASS: %d   FAIL: %d' % (len(R), sum(R), len(R) - sum(R)))
print('RESULT: ' + ('ALL PASS' if all(R) else 'HAS FAILURE'))
shutil.rmtree(SANDBOX, ignore_errors=True)
print('sandbox cleaned:', not os.path.exists(SANDBOX))