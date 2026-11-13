# 前端 JS 语法校验：抽出 index.html 里的内联 <script> 交给 esprima 解析
# 用法： D:\Anaconda3\python.exe _js_check.py
import io, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(HERE, 'server', 'templates', 'index.html')

with io.open(HTML, encoding='utf-8') as f:
    html = f.read()

blocks = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S | re.I)
print('index.html 内联 <script> 数量:', len(blocks))
print('文件行数:', html.count('\n') + 1, '| </html> 结尾:', html.rstrip().endswith('</html>'))

import esprima

rc = 0
for i, code in enumerate(blocks, 1):
    # esprima 目录/行号基于片段，这里把片段前面补空行以便行号可对齐
    head = html[:html.index(code)]
    offset = head.count('\n')
    try:
        esprima.parseScript(code)
        print('  [PASS] script#%d (%d 字符) 语法解析通过' % (i, len(code)))
    except Exception as e:
        rc = 1
        print('  [FAIL] script#%d 语法错误: %s' % (i, e))
        # 尽量给出出错位置附近源码
        line = getattr(e, 'lineNumber', None)
        if line:
            lines = code.split('\n')
            start = max(0, line - 3)
            for n in range(start, min(len(lines), line + 2)):
                print('     %s%d| %s' % ('>' if n + 1 == line else ' ', offset + n + 1, lines[n]))

# ---- 括号/引号/模板串平衡检查（纯词法，可捕获 esprima 之外的编辑事故）----
def balance(src, label):
    stack, i, n = [], 0, len(src)
    pairs = {')': '(', ']': '[', '}': '{'}
    prev = ''                      # 上一个非空白字符，用于判断 '/' 是除号还是正则字面量
    while i < n:
        c = src[i]
        if c == '/' and i + 1 < n and src[i + 1] == '/':
            i = src.find('\n', i)
            if i < 0:
                break
            continue
        if c == '/' and i + 1 < n and src[i + 1] == '*':
            j = src.find('*/', i + 2)
            if j < 0:
                return '%s: 未闭合的块注释 /*' % label
            i = j + 2
            continue
        if c == '/' and prev not in ')]}' and not (prev.isalnum() or prev == '_'):
            # 正则字面量：/(\/|[/'"[])/g 之类，跳到未转义的 '/' 结束处（含 flags）
            i += 1
            in_class = False
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == '[':
                    in_class = True
                elif src[i] == ']':
                    in_class = False
                elif src[i] == '/' and not in_class:
                    break
                elif src[i] == '\n':
                    break            # 不是正则，按除号处理（避免吞掉后续代码）
                i += 1
            i += 1
            prev = '/'
            continue
        if c in '\'"`':
            q, i = c, i + 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == q:
                    break
                if q == '`' and src[i] == '${':
                    i += 1
                    break
                if q == '`' and src[i] == '\n':
                    return '%s: 模板字符串未闭合' % label
                i += 1
            if i >= n:
                return '%s: 字符串 %s 未闭合' % (label, q)
            i += 1
            continue
        if c in '([{':
            stack.append((c, src[:i].count('\n') + 1))
        elif c in ')]}':
            if not stack or stack[-1][0] != pairs[c]:
                return '%s: 第 %d 行多余的 %s' % (label, src[:i].count('\n') + 1, c)
            stack.pop()
        if not c.isspace():
            prev = c
        i += 1
    if stack:
        return '%s: 第 %d 行的 %s 未闭合' % (label, stack[-1][1], stack[-1][0])
    return None

for i, code in enumerate(blocks, 1):
    err = balance(code, 'script#%d' % i)
    print(('  [PASS] script#%d 括号/引号平衡' % i) if not err else ('  [FAIL] ' + err))
    if err:
        rc = 1
sys.exit(rc)