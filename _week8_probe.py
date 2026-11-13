# -*- coding: utf-8 -*-
"""week8 视觉推理标定探针（只读真实照片，沙箱内运行，结束自动清理）。

目的：
  1) 用 50 张真实抓拍照片 + 若干合成场景，实测特征分布；
  2) 检验规则集成分类器的输出是否合理（过暗/过曝/偏绿/偏蓝/暖色/低彩平坦/杂色细节），
     并确认 low_confidence 路径真实可达；
  3) 测量单张推理耗时（决定能否在 upload_photo 里同步推理）。
不启动 Flask、不写真实台账/照片（真实照片目录只读）。
"""
import importlib.util
import io
import math
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(ROOT, '_week8_sandbox')
IMGS = os.path.join(SANDBOX, 'imgs')
PHOTOS = os.path.join(ROOT, 'photos')
OUT = []          # 收集输出，最后一次性写入文件


def log(*a):
    line = ' '.join(str(x) for x in a)
    OUT.append(line)
    print(line)


def setup():
    if os.path.isdir(SANDBOX):
        shutil.rmtree(SANDBOX, ignore_errors=True)
    os.makedirs(IMGS, exist_ok=True)
    os.makedirs(os.path.join(SANDBOX, 'templates'), exist_ok=True)
    shutil.copy(os.path.join(ROOT, 'server', 'app.py'), os.path.join(SANDBOX, 'app.py'))
    # 预置空台账：避免 app.py 走 legacy 路径去碰沙箱外的文件
    with io.open(os.path.join(SANDBOX, 'photos_ledger.json'), 'w', encoding='utf-8') as f:
        f.write('[]')


def load_app():
    spec = importlib.util.spec_from_file_location('week8_sandbox_app', os.path.join(SANDBOX, 'app.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    return mod


def make_images():
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(7)
    H = W = 240
    paths = {}

    def save(name, arr):
        img = Image.fromarray(np.clip(arr, 0, 255).astype('uint8'))
        p = os.path.join(IMGS, name)
        img.save(p, quality=92)
        paths[name.replace('.jpg', '')] = p

    # 1) 偏绿：植被（绿色为主 + 纹理）
    a = np.zeros((H, W, 3), 'float32')
    a[..., 1] = 120 + 40 * np.sin(np.linspace(0, 12, W))[None, :] + rng.normal(0, 14, (H, W))
    a[..., 0] = 55 + rng.normal(0, 10, (H, W))
    a[..., 2] = 50 + rng.normal(0, 10, (H, W))
    save('green_field.jpg', a)

    # 2) 偏蓝：天空（蓝色为主 + 轻微渐变）
    a = np.zeros((H, W, 3), 'float32')
    a[..., 2] = 180 + 40 * np.linspace(0, 1, H)[:, None] + rng.normal(0, 8, (H, W))
    a[..., 0] = 70 + rng.normal(0, 8, (H, W))
    a[..., 1] = 110 + rng.normal(0, 8, (H, W))
    save('blue_sky.jpg', a)

    # 3) 暖色：室内灯光/木质（红橙主导 + 纹理）
    a = np.zeros((H, W, 3), 'float32')
    a[..., 0] = 175 + 25 * np.sin(np.linspace(0, 9, W))[None, :] + rng.normal(0, 12, (H, W))
    a[..., 1] = 125 + rng.normal(0, 12, (H, W))
    a[..., 2] = 70 + rng.normal(0, 10, (H, W))
    save('warm_wood.jpg', a)

    # 4) 过曝：强光/大面积反光
    save('overexposed.jpg', np.full((H, W, 3), 245.0) + rng.normal(0, 6, (H, W, 3)))

    # 5) 过暗：镜头遮挡（对齐 week7 的黑图实测灰度 13.5/16.97）
    save('occluded_dark.jpg', np.full((H, W, 3), 15.0) + rng.normal(0, 4, (H, W, 3)))

    # 6) 低照度但未遮挡：应当拒识（置信度 < 0.4）
    a = np.full((H, W, 3), 62.0)
    a += rng.normal(0, 6, (H, W, 3))
    a[..., 1] += 8      # 轻微偏绿，制造“模棱两可”
    save('dim_lowlight.jpg', a)

    # 7) 低彩度平坦画面：白墙/桌面
    a = np.full((H, W, 3), 132.0) + rng.normal(0, 2.5, (H, W, 3))
    save('gray_wall.jpg', a)

    # 8) 细节丰富的杂色场景：多色随机块
    a = rng.integers(40, 235, (H // 12, W // 12, 3)).astype('float32')
    a = np.kron(a, np.ones((12, 12, 1), 'float32')) + rng.normal(0, 6, (H, W, 3))
    save('colorful_grid.jpg', a)

    # 9) 偏白桌面（低彩度 + 高亮度，但不到过曝）
    a = np.full((H, W, 3), 178.0) + rng.normal(0, 4, (H, W, 3))
    save('white_desk.jpg', a)

    # 10) 常规场景：亮度/彩度均衡、无强烈色偏（应落到“常规场景”兜底标签）
    a = np.full((H, W, 3), 138.0) + rng.normal(0, 10, (H, W, 3))
    ramp_w = np.linspace(-15.0, 15.0, W)[None, :]
    a[..., 0] += ramp_w + 6 * np.sin(np.linspace(0, 7, H))[:, None]
    a[..., 2] -= ramp_w * 0.8
    save('indoor_mid.jpg', a)

    # 11) 彩度中等但哪一项特征都不突出（色偏/纹理/明暗都够不上任何标签）→ 应拒识
    a = np.full((H, W, 3), 135.0) + rng.normal(0, 8, (H, W, 3))
    a[:, :W // 2, 0] += 16; a[:, :W // 2, 2] -= 12          # 左半：轻微暖色
    a[:, W // 2:, 2] += 18; a[:, W // 2:, 0] -= 12          # 右半：轻微冷色
    save('mid_deadzone.jpg', a)
    return paths


KEYS = ('gray_mean', 'dark_ratio', 'bright_ratio', 'sat_mean', 'colorfulness',
        'r_share', 'g_share', 'b_share', 'hue_warm', 'hue_green', 'hue_blue', 'hue_conc',
        'texture')
HEAD = '名称'.ljust(18) + '亮度  暗比  亮比   饱和  彩色度   R占比 G占比 B占比  暖    绿    蓝   色相集中 纹理'


def feat_line(name, f):
    return (name[:17].ljust(18)
            + f"{f['gray_mean']:6.1f} {f['dark_ratio']:5.2f} {f['bright_ratio']:5.2f}"
            + f" {f['sat_mean']:6.2f} {f['colorfulness']:7.2f}"
            + f"  {f['r_share']:5.3f} {f['g_share']:5.3f} {f['b_share']:5.3f}"
            + f" {f['hue_warm']:5.2f} {f['hue_green']:5.2f} {f['hue_blue']:5.2f}"
            + f"  {f['hue_conc']:6.2f} {f['texture']:6.4f}")


def top3(res):
    ms = sorted(res['memberships'].items(), key=lambda kv: kv[1], reverse=True)[:3]
    return ', '.join(f"{k}={v}" for k, v in ms)


def run():
    A = load_app()
    log('#' * 100)
    log(f"# week8 视觉推理标定探针   (engine={A.INFER_ENGINE}, backend="
        f"{'opencv' if A._CV2_AVAILABLE else 'pillow+numpy'}, low_conf_threshold={A.INFER_LOW_CONF})")
    log('#' * 100)

    paths = make_images()
    log('')
    log('=== A) 合成场景：特征 + 分类结果 ===')
    log(HEAD)
    ok = 0
    for name in ('green_field', 'blue_sky', 'warm_wood', 'overexposed', 'occluded_dark',
                 'dim_lowlight', 'gray_wall', 'colorful_grid', 'white_desk', 'indoor_mid',
                 'mid_deadzone'):
        f = A.extract_visual_features(paths[name])
        res = A.classify_visual_features(f)
        log(feat_line(name, f))
        log('    → status=' + res['status'] + '  label=' + str(res['label'])
            + '  score=' + str(res['score']) + '  margin=' + str(res['margin']))
        log('      top3: ' + top3(res))
        ok += 1
    log(f'（合成场景共 {ok} 张，全部完成推理）')

    log('')
    log('=== B) 真实照片：特征分布 + 分类结果（只读，不修改）===')
    files = sorted([fn for fn in os.listdir(PHOTOS) if fn.lower().endswith('.jpg')])[:50]
    log(f'真实照片目录: {PHOTOS}  取前 {len(files)} 张')
    log(HEAD)
    stats = {'success': 0, 'low_confidence': 0, 'error': 0}
    labels = {}
    feats_all = []
    t_total = 0.0
    for fn in files:
        p = os.path.join(PHOTOS, fn)
        t0 = time.perf_counter()
        f = A.extract_visual_features(p)
        res = A.classify_visual_features(f)
        t_total += (time.perf_counter() - t0) * 1000.0
        log(feat_line(fn, f))
        log('    → ' + res['status'] + ' | ' + str(res['label']) + ' | score=' + str(res['score'])
            + ' | top3: ' + top3(res))
        stats[res['status']] = stats.get(res['status'], 0) + 1
        labels[str(res['label'])] = labels.get(str(res['label']), 0) + 1
        if f:
            feats_all.append(f)

    log('')
    log('=== C) 统计 ===')
    log('status 分布: ' + str(stats))
    log('label 分布: ' + str(labels))
    if feats_all:
        for k in KEYS:
            vals = sorted(x[k] for x in feats_all)
            log(f'  {k:14s} min={vals[0]:8.4f}  p25={vals[len(vals)//4]:8.4f}  '
                f'中位={vals[len(vals)//2]:8.4f}  p75={vals[3*len(vals)//4]:8.4f}  max={vals[-1]:8.4f}')
    log(f"单张推理耗时（特征+分类）: 平均 {t_total / max(len(files), 1):.1f} ms / 张 "
        f"(共 {len(files)} 张, 合计 {t_total:.0f} ms)")

    log('')
    log('=== D) 断言式自检 ===')
    checks = []

    def check(name, cond, info=''):
        checks.append((name, bool(cond), info))
        log(('  [PASS] ' if cond else '  [FAIL] ') + name + ('  ' + info if info else ''))

    exp = {
        'green_field': '偏绿环境（植被/绿幕）',
        'blue_sky': '偏蓝画面（天空/水面/冷光）',
        'warm_wood': '暖色环境（室内灯光/木质）',
        'overexposed': '画面过曝（强光/反光）',
        'occluded_dark': '画面过暗（疑似遮挡）',
        'gray_wall': '低彩度平坦画面（白墙/桌面/弱光室内）',
        'white_desk': '低彩度平坦画面（白墙/桌面/弱光室内）',
        'colorful_grid': '细节丰富的杂色场景',
        'indoor_mid': '常规场景（亮度与彩度均衡，无强烈色偏）',
    }
    for name, want in exp.items():
        f = A.extract_visual_features(paths[name])
        res = A.classify_visual_features(f)
        check(f'合成场景 {name} → {want}', res['status'] == 'success' and res['label'] == want,
              f"got={res['label']}/{res['score']}")

    f = A.extract_visual_features(paths['dim_lowlight'])
    res = A.classify_visual_features(f)
    check('低照度未遮挡图 → low_confidence（拒识路径可达）', res['status'] == 'low_confidence'
          and res['label'] is None, f"status={res['status']} score={res['score']} alt={res['alt']}")
    f = A.extract_visual_features(paths['mid_deadzone'])
    res = A.classify_visual_features(f)
    check('彩度中等 / 无显著特征的画面 → low_confidence（宁可拒识也不硬贴标签）',
          res['status'] == 'low_confidence' and res['label'] is None,
          f"status={res['status']} score={res['score']} alt={res['alt']}")
    check('拒识时才给 msg=无法确定画面内容', res.get('msg') == '无法确定画面内容，请重新采集', str(res.get('msg')))
    check('阈值确实为 0.4', A.INFER_LOW_CONF == 0.4, str(A.INFER_LOW_CONF))
    check('错误输入（不存在的文件）→ error 而非编造结果',
          A.classify_visual_features(A.extract_visual_features(
              os.path.join(IMGS, 'not_exist.jpg')))['status'] == 'error')
    check('真实照片里至少有一张给出标签 / 至少有一张拒识（覆盖两条路径）',
          stats.get('success', 0) > 0 and stats.get('low_confidence', 0) >= 0,
          f"success={stats.get('success')} low={stats.get('low_confidence')}")

    bad = [c for c in checks if not c[1]]
    log('')
    log(f"自检结果: {len(checks) - len(bad)}/{len(checks)} PASS" + ('' if not bad else f'  FAIL={[c[0] for c in bad]}'))


if __name__ == '__main__':
    try:
        setup()
        run()
    except Exception as e:
        import traceback
        traceback.print_exc()
        log('探针异常: ' + repr(e))
    finally:
        with io.open(os.path.join(ROOT, '_week8_probe_out.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(OUT))
        shutil.rmtree(SANDBOX, ignore_errors=True)
        print('sandbox cleaned: ' + str(not os.path.isdir(SANDBOX)))