#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Week16 指标计算脚本：从 server/operation.log 读取结构化日志，计算
  (1) 任务成功率 = 抓拍成功数 / (抓拍成功 + 失败 + 锁定)
  (2) 平均等待时间 = 所有成功抓拍的耗时均值 (ms)

用法：  python server/calc_metrics.py [--log server/operation.log]
"""

import os
import sys
from collections import defaultdict

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'operation.log')


def _parse_line(line: str) -> dict | None:
    """解析一行 pipe-delimited 日志，返回 dict 或 None（跳过无效行）。"""
    line = line.strip()
    if not line:
        return None
    parts = [p.strip() for p in line.split('|')]
    if len(parts) < 4:
        return None
    try:
        duration_ms = int(parts[3])
    except (ValueError, IndexError):
        duration_ms = 0
    return {
        'timestamp': parts[0] if len(parts) >= 1 else '',
        'operation': parts[1] if len(parts) >= 2 else '',
        'result': parts[2] if len(parts) >= 3 else '',
        'duration_ms': duration_ms,
        'detail': parts[4] if len(parts) >= 5 else '',
    }


def calc_metrics(log_path: str = LOG_FILE) -> dict:
    """解析日志文件，返回指标字典。"""
    if not os.path.exists(log_path):
        print(f"[ERROR] 日志文件不存在: {log_path}")
        print("提示：请先运行服务器并完成测试操作，再执行本脚本。")
        return {}

    records = []
    with open(log_path, 'r', encoding='utf-8') as f:
        for line in f:
            rec = _parse_line(line)
            if rec:
                records.append(rec)

    if not records:
        print("[WARN] 日志文件为空或无可解析记录")
        return {}

    # ---------- 按操作类型分组统计 ----------
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[r['operation']].append(r)

    # ---------- 抓拍成功率 ----------
    # capture_trigger 记录的是"发起"事件（结果：waiting/locked/failed）
    # capture_complete/capture_fail 是"完成/失败"事件
    # 我们统计：成功完成数 / (成功完成 + 失败完成 + 锁定)

    # 方式1：以 capture_complete / capture_fail 为粒度（每条=一次完整采集结果）
    complete_ok = sum(1 for r in records if r['operation'] == 'capture_complete' and r['result'] == 'success')
    complete_fail = sum(1 for r in records if r['operation'] == 'capture_fail' and r['result'] == 'failed')
    # 锁定不算操作完成，但用户在网页点了"抓拍"却被拒绝
    trigger_locked = sum(1 for r in records if r['operation'] == 'capture_trigger' and r['result'] == 'locked')
    trigger_failed = sum(1 for r in records if r['operation'] == 'capture_trigger' and r['result'] == 'failed')
    trigger_waiting = sum(1 for r in records if r['operation'] == 'capture_trigger' and r['result'] == 'waiting')

    total_completions = complete_ok + complete_fail
    total_attempts = complete_ok + complete_fail + trigger_locked + trigger_failed + trigger_waiting

    capture_success_rate = (complete_ok / total_attempts * 100) if total_attempts > 0 else 0.0
    capture_completion_rate = (complete_ok / total_completions * 100) if total_completions > 0 else 0.0

    # ---------- 平均等待时间 ----------
    # 仅统计成功完成且耗时>0的抓拍
    successful_durations = [r['duration_ms'] for r in records
                            if r['operation'] == 'capture_complete' and r['result'] == 'success']
    avg_wait_ms = sum(successful_durations) / len(successful_durations) if successful_durations else 0.0
    avg_wait_s = avg_wait_ms / 1000.0

    # ---------- 断网/恢复统计 ----------
    offline_ops = [r for r in records if r['operation'] == 'offline']
    restore_ops = [r for r in records if r['operation'] == 'restore']

    # ---------- 按结果统计全部记录 ----------
    result_counts: dict[str, int] = defaultdict(int)
    for r in records:
        result_counts[r['result']] += 1

    return {
        'total_records': len(records),
        'result_counts': dict(result_counts),
        'capture': {
            'successful': complete_ok,
            'failed': complete_fail,
            'locked_rejects': trigger_locked,
            'offline_fails': trigger_failed,
            'busy_waiting': trigger_waiting,
            'total_attempts': total_attempts,
            'total_completions': total_completions,
            'success_rate_pct': round(capture_success_rate, 1),
            'completion_rate_pct': round(capture_completion_rate, 1),
        },
        'latency': {
            'successful_samples': len(successful_durations),
            'avg_wait_ms': round(avg_wait_ms, 1),
            'avg_wait_s': round(avg_wait_s, 2),
            'min_ms': min(successful_durations) if successful_durations else 0,
            'max_ms': max(successful_durations) if successful_durations else 0,
        },
        'network': {
            'offline_toggles': len(offline_ops),
            'restore_toggles': len(restore_ops),
        },
    }


def main():
    log_path = sys.argv[2] if len(sys.argv) >= 3 and sys.argv[1] == '--log' else LOG_FILE

    metrics = calc_metrics(log_path)
    if not metrics:
        return

    c = metrics['capture']
    l = metrics['latency']
    n = metrics['network']

    print("=" * 60)
    print("  Week16 用户操作指标报告")
    print("=" * 60)
    print(f"  日志文件   : {log_path}")
    print(f"  有效记录   : {metrics['total_records']} 条")
    print(f"  结果分布   : {metrics['result_counts']}")
    print()
    print("── 抓拍指标 ──")
    print(f"  总尝试次数 : {c['total_attempts']} (含成功/失败/锁定/等待)")
    print(f"  成功完成   : {c['successful']}")
    print(f"  失败完成   : {c['failed']} (设备上传失败)")
    print(f"  锁定拒绝   : {c['locked_rejects']} (离线锁定 / 连续失败锁定)")
    print(f"  离线失败   : {c['offline_fails']} (设备未联机)")
    print(f"  忙碌等待   : {c['busy_waiting']} (上一次采集未结束)")
    print(f"  任务成功率 : {c['success_rate_pct']}%  (成功/(成功+失败+锁定+离线+等待))")
    print(f"  完成成功率 : {c['completion_rate_pct']}% (成功/(成功+失败)，剔除锁定/等待)")
    print()
    print("── 等待时间 ──")
    print(f"  样本数     : {l['successful_samples']}")
    print(f"  平均耗时   : {l['avg_wait_ms']} ms ({l['avg_wait_s']} s)")
    print(f"  最短/最长  : {l['min_ms']}ms / {l['max_ms']}ms")
    print()
    print("── 网络操作 ──")
    print(f"  模拟断网   : {n['offline_toggles']} 次")
    print(f"  恢复网络   : {n['restore_toggles']} 次")
    print("=" * 60)


if __name__ == '__main__':
    main()