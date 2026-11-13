# 只读分析：统计 server/photos 里每张图的平均灰度（用于校准遮挡阈值）
import glob, os, json
from PIL import Image

GRAY_SAMPLE = 64
d = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server', 'photos')
files = sorted(glob.glob(os.path.join(d, '*.jpg')), key=os.path.getmtime)
print(f"共 {len(files)} 张")
rows = []
for p in files:
    try:
        with Image.open(p) as im:
            g = im.convert("L").resize((GRAY_SAMPLE, GRAY_SAMPLE))
            hist = g.histogram()
        total = sum(hist) or 1
        mean = sum(i * c for i, c in enumerate(hist)) / total
        dark16 = sum(hist[:16]) / total
        dark40 = sum(hist[:40]) / total
        rows.append((mean, dark16, dark40, os.path.getsize(p), os.path.basename(p)))
    except Exception as e:
        print("ERR", p, e)

rows.sort()
print(f"{'avg_gray':>8} {'dark<16':>8} {'dark<40':>8} {'bytes':>9}  name")
for mean, d16, d40, sz, n in rows:
    print(f"{mean:8.2f} {d16:8.3f} {d40:8.3f} {sz:9d}  {n}")

# 台账里已有的 blocked / avg_gray 记录
led = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'server', 'photos_ledger.json')
if os.path.exists(led):
    with open(led, 'r', encoding='utf-8') as f:
        entries = json.load(f)
    print("\n--- 台账中带 blocked/avg_gray 的记录 ---")
    for e in entries[-12:]:
        print(f"  {e.get('name')} status={e.get('status')} blocked={e.get('blocked')} "
              f"unusable={e.get('unusable')} avg_gray={e.get('avg_gray')} size={e.get('size')} "
              f"reason={e.get('reason')}")