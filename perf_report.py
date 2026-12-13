# -*- coding:utf-8 -*-
###################################################################
###   Turns the Unity benchmark output (<data>/perf/*_summary.csv and
###   *_system.json, written by PerformanceLogger) into a LaTeX table
###   for the paper, one row per scene x condition.
###
###   Usage: python perf_report.py <perf folder or summary.csv> [...] [--out table.tex]
###################################################################
import os
import glob
import json
import argparse
import pandas as pd


def collect(paths):
    files = []
    for p in paths:
        files += sorted(glob.glob(os.path.join(p, '*_summary.csv'))) if os.path.isdir(p) else [p]
    frames, systems = [], []
    for f in files:
        df = pd.read_csv(f)
        sys_file = f.replace('_summary.csv', '_system.json')
        info = json.load(open(sys_file)) if os.path.exists(sys_file) else {}
        df.insert(0, 'site', info.get('site', os.path.basename(f)))
        frames.append(df)
        systems.append(info)
    return pd.concat(frames, ignore_index=True), systems


def latex(df):
    level = {'footprints': 'Footprints', 'clusters': 'Clusters', 'subclusters': 'Sub-clusters'}
    lines = [r'\begin{tabular}{llllrrrrr}', r'\toprule',
             r'Scene & Level & Aggregation & Texture & Spindles & Mean FPS & 1\% low FPS & Median ms & 99th pct ms \\',
             r'\midrule']
    for _, r in df.iterrows():
        lines.append(f"{str(r.site).replace('_', chr(92) + '_')} & {level.get(r.level, r.level)} & {r.aggregation} & {r.texture} & "
                     f"{int(r.spindles):,} & {r.mean_fps:.0f} & {r.low1pct_fps:.0f} & {r.median_ms:.2f} & {r.p99_ms:.2f} \\\\")
    lines += [r'\bottomrule', r'\end{tabular}']
    return '\n'.join(lines)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('inputs', nargs='+')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    df, systems = collect(args.inputs)
    cols = ['site', 'level', 'aggregation', 'texture', 'spindles', 'mean_fps', 'low1pct_fps',
            'median_ms', 'p99_ms', 'fps_sd_across_repeats', 'mean_draw_calls', 'mean_triangles']
    print(df[cols].to_string(index=False))
    for s in systems:
        if s:
            print(f"\n{s['site']}: {s['gpu']} | {s['cpu']} | {s['ram_mb']} MB RAM | {s['screen']} "
                  f"(render scale {s['render_scale']}) | Unity {s['unity_version']} | "
                  f"editor={s['is_editor']} dev_build={s['development_build']} tiling={s['tiling']} | "
                  f"load {s['data_load_s']}s, mesh build {s['mesh_build_s']}s")
            if s.get('is_editor'):
                print('  Note: measured in the Editor. Use a standalone build for the paper numbers.')
    tex = latex(df)
    if args.out:
        open(args.out, 'w').write(tex + '\n')
        print(f'\nWrote {args.out}')
    else:
        print('\n' + tex)
