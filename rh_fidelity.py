# -*- coding:utf-8 -*-
###################################################################
###   RH fidelity analysis (TVCG revision, T3 / R3-C3 / R1-C3)
###
###   Compares, per footprint, the raw L1B return waveform with the profile
###   Revowave reconstructs from L2A relative heights (rh2wave) and with the
###   final glyph profile (after resampling and clipping above RH98).
###
###   Input: scene pickles that hold registered raw waveforms, keys
###     y        raw rxwaveform, 512 samples, ground (lowest mode) at index 471
###     rh       RH0..RH100 in meters above the lowest mode
###     prop     L1B properties (rx_sample_count, elevation_bin0/lastbin)
###   Output (in --out): per-footprint metrics CSV, summary JSON, figures.
###
###   Usage: python rh_fidelity.py --out figures/rh_fidelity <scene.pkl> [...]
###################################################################
import os
import json
import pickle
import argparse
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from data_generator.utils import _get_rh2wave, adaptive_downsample

GROUND_INDEX = 471          # index of the lowest mode in the stored 512-sample waveform
CLIP_METERS_ABOVE_RH98 = 5  # same clipping as the glyph pipeline (pkl2bin.py)
NOISE_SIGMAS = 4.0          # raw samples below noise mean + k*sd are treated as noise

h_sample, rh2wave = _get_rh2wave()          # 266 bins, -10..70 m, 0.3 m
DZ = float(h_sample[1] - h_sample[0])
EDGES = np.r_[h_sample - DZ / 2, h_sample[-1] + DZ / 2]


def leading_padding(y):
    """Number of identical leading values (padding added when the waveform was registered)."""
    n = 1
    while n < len(y) and y[n] == y[0]:
        n += 1
    return n if n > 5 else 0


def raw_profile(y, prop, rh, offset_m=0.0):
    """Raw waveform -> noise-removed, unit-sum energy profile on the rh2wave height grid.

    offset_m is one global vertical shift between the stored waveform's zero and
    the L2A RH zero (a registration convention); it is never fitted per footprint.
    """
    y = np.asarray(y, dtype=np.float64)
    count = int(prop['rx_sample_count'])
    step = (prop['geolocation/elevation_bin0'] - prop['geolocation/elevation_lastbin']) / (count - 1)
    heights = (GROUND_INDEX - np.arange(len(y))) * step - offset_m

    pad = leading_padding(y)
    # Noise from the signal-free part above the canopy (above RH100 + 5 m), skipping padding
    noise_idx = np.where((heights > rh[100] + 5) & (np.arange(len(y)) >= pad))[0]
    if len(noise_idx) < 10:
        noise_idx = np.arange(pad, min(pad + 30, len(y)))
    mu, sd = y[noise_idx].mean(), y[noise_idx].std()
    signal = y - mu
    signal[signal < NOISE_SIGMAS * sd] = 0
    signal[:pad] = 0

    # Each raw sample covers [h - step/2, h + step/2]; deposit its energy into the 0.3 m bins
    prof, _ = np.histogram(heights, bins=EDGES, weights=signal)
    total = prof.sum()
    return (prof / total if total > 0 else prof), step


def glyph_profile(rh):
    """What the spindle encodes: rh2wave, adaptive downsampling (threshold 0), clip above RH98+5 m."""
    wave = rh2wave(rh)
    values, _, positions = adaptive_downsample(wave, h_sample, 0)
    values = values.copy()
    values[positions > rh[98] + CLIP_METERS_ABOVE_RH98] = 0
    # Back onto the regular grid so it is comparable bin by bin
    prof = np.interp(h_sample, positions, values, left=0, right=0)
    s = prof.sum()
    return prof / s if s > 0 else prof


def metrics(a, b):
    """Shape similarity between two unit-sum profiles on the same grid."""
    cos = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))
    r = float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else np.nan
    m = 0.5 * (a + b)
    def kl(p, q):
        mask = p > 0
        return float(np.sum(p[mask] * np.log2(p[mask] / q[mask])))
    js = float(np.sqrt(max(0.5 * kl(a, m) + 0.5 * kl(b, m), 0.0)))   # JS distance, base 2, in [0, 1]
    w1 = float(np.sum(np.abs(np.cumsum(a) - np.cumsum(b))) * DZ)       # Earth mover's distance, meters
    return cos, r, js, w1


def energy_height(p, q):
    """Height below which a fraction q of the profile's energy lies."""
    c = np.cumsum(p)
    return float(np.interp(q, c, h_sample)) if c[-1] > 0 else np.nan


def estimate_offset(d, sample=2000, seed=0):
    """Global vertical offset (m) between stored raw waveforms and RH: median best lag over a random sample."""
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(d['y']), min(sample, len(d['y'])), replace=False)
    lags = []
    shifts = np.arange(-40, 41)
    for i in idx:
        rh = np.asarray(d['rh'][i], dtype=np.float64)
        raw, _ = raw_profile(d['y'][i], d['prop'][i], rh)
        if raw.sum() == 0:
            continue
        rec = rh2wave(rh)
        lags.append(shifts[int(np.argmax([np.dot(np.roll(raw, k), rec) for k in shifts]))])
    lags = np.array(lags)
    return float(-np.median(lags) * DZ), lags


def analyse(path, scene, offset_m):
    with open(path, 'rb') as f:
        d = pickle.load(f)
    rows = []
    keep = {}
    for i, (y, rh, prop) in enumerate(zip(d['y'], d['rh'], d['prop'])):
        rh = np.asarray(rh, dtype=np.float64)
        raw0, _ = raw_profile(y, prop, rh)
        raw, step = raw_profile(y, prop, rh, offset_m)
        if raw.sum() == 0:
            continue
        rec = rh2wave(rh)
        glyph = glyph_profile(rh)
        c0, _, js0, w0 = metrics(raw0, rec)
        c1, r1, js1, w1 = metrics(raw, rec)
        c2, r2, js2, w2 = metrics(raw, glyph)
        rows.append(dict(scene=scene, index=i, rh98=rh[98],
                         cos_rh_nooffset=c0, js_rh_nooffset=js0, w1_rh_nooffset_m=w0,
                         cos_rh=c1, r_rh=r1, js_rh=js1, w1_rh_m=w1,
                         cos_glyph=c2, r_glyph=r2, js_glyph=js2, w1_glyph_m=w2,
                         top98_err_m=energy_height(raw, 0.98) - energy_height(rec, 0.98),
                         median_err_m=energy_height(raw, 0.5) - energy_height(rec, 0.5)))
        keep[i] = (np.asarray(y, dtype=np.float64), step)
    return pd.DataFrame(rows), d, keep


def plot_example(df, d, keep, out_png, offset_m):
    """Raw / RH-based / glyph for one representative forested footprint (median W1 among RH98 > 15 m)."""
    forest = df[df.rh98 > 15]
    pick = forest.iloc[(forest.w1_rh_m - forest.w1_rh_m.median()).abs().argsort().iloc[0]]
    i = int(pick['index'])
    rh = np.asarray(d['rh'][i], dtype=np.float64)
    y, step = keep[i]
    raw, _ = raw_profile(y, d['prop'][i], rh, offset_m)
    rec = rh2wave(rh)
    glyph = glyph_profile(rh)
    heights_raw = (GROUND_INDEX - np.arange(len(y))) * step - offset_m

    fig, ax = plt.subplots(1, 3, figsize=(9, 4.2), sharey=True)
    ax[0].plot(y, heights_raw, color='0.2', lw=0.8)
    ax[0].set_title('Raw L1B waveform')
    ax[0].set_xlabel('Return (DN)')
    ax[1].plot(raw / DZ, h_sample, color='0.6', lw=1, label='raw (noise removed)')
    ax[1].plot(rec / DZ, h_sample, color='C0', lw=1.4, label='from RH')
    ax[1].set_title('RH-based profile')
    ax[1].set_xlabel('Energy density (1/m)')
    ax[1].legend(frameon=False, fontsize=8, loc='upper right')
    rad = glyph / glyph.max()
    ax[2].fill_betweenx(h_sample, -rad, rad, color='C2', alpha=0.6, lw=0)
    ax[2].set_title('Glyph contour')
    ax[2].set_xlabel('Radius (normalized)')
    ax[0].set_ylabel('Height above ground (m)')
    ax[0].set_ylim(-8, max(rh[100] + 10, 20))
    for a in ax:
        a.axhline(0, color='0.85', lw=0.8, zorder=0)
    fig.suptitle(f"Footprint {i}: RH98 {rh[98]:.1f} m, cosine {pick.cos_rh:.3f}, EMD {pick.w1_rh_m:.2f} m", fontsize=10)
    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    plt.close(fig)
    return i


def plot_distributions(df, out_png):
    fig, ax = plt.subplots(1, 3, figsize=(10, 3.2))
    for a, col, label in zip(ax, ['cos_rh', 'js_rh', 'w1_rh_m'],
                             ['Cosine similarity', 'Jensen-Shannon distance', "Earth mover's distance (m)"]):
        v = df[col].dropna()
        lo, hi = v.quantile(0.005), v.quantile(0.995)   # axis shows 99% of footprints
        a.hist(v.clip(lo, hi), bins=60, range=(lo, hi), color='C0', alpha=0.85)
        a.axvline(v.median(), color='k', lw=1)
        a.set_xlabel(label)
        a.set_yticks([])
    fig.suptitle(f'Raw L1B vs RH-reconstructed profile, n = {len(df):,} footprints '
                 f'(line = median; axes span the 0.5-99.5th percentiles)', fontsize=10)
    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    plt.close(fig)


def summarize(df):
    out = {'n': int(len(df))}
    for col in ['cos_rh', 'r_rh', 'js_rh', 'w1_rh_m', 'cos_glyph', 'js_glyph', 'w1_glyph_m',
                'top98_err_m', 'median_err_m', 'cos_rh_nooffset', 'js_rh_nooffset', 'w1_rh_nooffset_m']:
        v = df[col].dropna()
        out[col] = {'median': float(v.median()), 'p25': float(v.quantile(.25)), 'p75': float(v.quantile(.75)),
                    'mean': float(v.mean())}
    out['abs_top98_err_m_median'] = float(df.top98_err_m.abs().median())
    out['abs_median_err_m_median'] = float(df.median_err_m.abs().median())
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('pickles', nargs='+')
    ap.add_argument('--out', default='figures/rh_fidelity')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    frames = []
    offsets = {}
    example_done = False
    for path in args.pickles:
        scene = os.path.splitext(os.path.basename(path))[0]
        with open(path, 'rb') as f:
            offset_m, lags = estimate_offset(pickle.load(f))
        offsets[scene] = {'offset_m': offset_m, 'lag_bins_p25': float(np.percentile(lags, 25)),
                          'lag_bins_median': float(np.median(lags)), 'lag_bins_p75': float(np.percentile(lags, 75))}
        print(f'{scene}: global vertical offset {offset_m:.2f} m (lag IQR {np.percentile(lags, [25, 75])} bins)')
        df, d, keep = analyse(path, scene, offset_m)
        frames.append(df)
        print(f'{scene}: {len(df)} footprints analysed')
        if not example_done and (df.rh98 > 15).any():
            i = plot_example(df, d, keep, os.path.join(args.out, 'rh_fidelity_example.png'), offset_m)
            print(f'Example footprint: {scene} #{i}')
            example_done = True
        del d, keep

    all_df = pd.concat(frames, ignore_index=True)
    all_df.to_csv(os.path.join(args.out, 'rh_fidelity_per_footprint.csv'), index=False)
    plot_distributions(all_df, os.path.join(args.out, 'rh_fidelity_distributions.png'))

    summary = {'vertical_offsets': offsets, 'all': summarize(all_df)}
    for scene, g in all_df.groupby('scene'):
        summary[scene] = summarize(g)
    forest = all_df[all_df.rh98 > 15]
    summary['all_rh98_gt_15m'] = summarize(forest)
    with open(os.path.join(args.out, 'rh_fidelity_summary.json'), 'w') as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary['all'], indent=2))
