# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\data_generator\utils.py
###   @Author: AceSix
###   @Date: 2026-03-09 18:16:36
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-19 22:40:05
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import yaml
import numpy as np
from scipy.spatial import cKDTree
import scipy.sparse as sp


def get_yaml_val(d, path, default=None, sep="/"):
    keys = path.split(sep)
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


def _get_rh2wave(start=-10, end=70, step=0.3):
    h_sample = np.arange(start, end, step)[1:]
    def rh2wave(rh):
        signal = np.arange(101)
        h_points = np.interp(np.arange(start, end, step), rh, signal)
        wave = h_points[1:] - h_points[:-1]
        return wave/wave.sum()
    return h_sample, rh2wave 


def build_spatial_weights(coords, k=10, radius=None, mode="knn",
                          kernel="binary", bandwidth=None, include_self=False,
                          row_standardize=True):
    """
    Build sparse spatial weights matrix W (n x n) from coords (n x d).

    mode: "knn" or "radius"
    kernel: "binary" or "gaussian"
    bandwidth: float, used if kernel="gaussian" and mode="radius" or "knn"
    """
    coords = np.asarray(coords, dtype=float)
    n = coords.shape[0]
    tree = cKDTree(coords)

    if mode == "knn":
        # query k+1 if include_self else k+1 and drop self
        qk = k + 1
        dists, idxs = tree.query(coords, k=qk)
        # dists/idxs shape (n, qk)
        if not include_self:
            # first neighbor is self with dist=0
            dists = dists[:, 1:]
            idxs = idxs[:, 1:]
        else:
            dists = dists[:, :k]
            idxs = idxs[:, :k]

        rows = np.repeat(np.arange(n), idxs.shape[1])
        cols = idxs.reshape(-1)
        dd = dists.reshape(-1)

    elif mode == "radius":
        if radius is None:
            raise ValueError("radius must be provided for mode='radius'")
        neigh = tree.query_ball_point(coords, r=radius)
        rows, cols, dd = [], [], []
        for i, js in enumerate(neigh):
            for j in js:
                if (not include_self) and (j == i):
                    continue
                rows.append(i); cols.append(j)
                dd.append(np.linalg.norm(coords[i] - coords[j]))
        rows = np.array(rows, dtype=int)
        cols = np.array(cols, dtype=int)
        dd = np.array(dd, dtype=float)
    else:
        raise ValueError("mode must be 'knn' or 'radius'")

    if kernel == "binary":
        data = np.ones_like(dd, dtype=float)
    elif kernel == "gaussian":
        if bandwidth is None:
            # heuristic: median distance
            bandwidth = np.median(dd) if dd.size else 1.0
        data = np.exp(-(dd ** 2) / (2.0 * bandwidth ** 2))
    else:
        raise ValueError("kernel must be 'binary' or 'gaussian'")

    W = sp.csr_matrix((data, (rows, cols)), shape=(n, n))
    # Remove any accidental explicit zeros
    W.eliminate_zeros()

    if row_standardize:
        rs = np.array(W.sum(axis=1)).ravel()
        rs[rs == 0] = 1.0
        W = sp.diags(1.0 / rs) @ W

    return W



def adaptive_downsample(waveform, heights, similarity_threshold=0, min_segment_length=3):
    # returns tuple of (downsampled_values, segment_lengths, physical_positions)
    downsampled = []
    segment_lengths = []
    physical_positions = []
    
    wave_len = len(waveform)
    
    i = 0
    accumulated_samples = 0
    while i < wave_len:
        current_value = waveform[i]
        segment_length = 1
        
        j = i + 1
        while j < wave_len:
            if abs(waveform[j] - current_value) <= similarity_threshold:
                segment_length += 1
                j += 1
            else:
                break
        
        # calc physical position as percentage of total
        physical_position = heights[i]
        
        if segment_length >= min_segment_length:
            segment_mean = np.mean(waveform[i:i+segment_length])
            # segment_mean = waveform[i]
            downsampled.append(segment_mean)
            segment_lengths.append(segment_length)
            physical_positions.append(physical_position)
            accumulated_samples += segment_length
            i += segment_length
        else:
            downsampled.append(current_value)
            segment_lengths.append(1)
            physical_positions.append(physical_position)
            accumulated_samples += 1
            i += 1
    
    return np.array(downsampled), np.array(segment_lengths), np.array(physical_positions)



french_formation = [
    'Forêt fermée de châtaignier pur',
    'Forêt fermée de chênes décidus purs',
    'Forêt fermée de chênes sempervirents purs',
    'Forêt fermée de feuillus purs en îlots',
    'Forêt fermée de hêtre pur', 
    'Forêt fermée de conifères purs en îlots',
    'Forêt fermée de douglas pur',
    'Forêt fermée de mélèze pur',
    'Forêt fermée de pin d’Alep pur',
    'Forêt fermée de pin laricio ou pin noir pur',
    'Forêt fermée de pin maritime pur',
    'Forêt fermée de pin sylvestre pur',
    'Forêt fermée de pin à crochets ou pin cembro pur',
    'Forêt fermée de robinier pur', 
    'Forêt fermée de sapin ou épicéa',
    'Forêt fermée d’un autre conifère pur autre que pin\xa0',
    'Forêt fermée d’un autre feuillu pur',
    'Forêt fermée d’un autre pin pur',
    'Forêt fermée sans couvert arboré',
    'Forêt fermée à mélange de conifères',
    'Forêt fermée à mélange de conifères prépondérants et feuillus',
    'Forêt fermée à mélange de feuillus',
    'Forêt fermée à mélange de feuillus prépondérants et conifères',
    'Forêt fermée à mélange de pins purs',
    'Forêt fermée à mélange d’autres conifères',
    'Forêt ouverte de conifères purs',
    'Forêt ouverte de feuillus purs',
    'Forêt ouverte sans couvert arboré',
    'Forêt ouverte à mélange de feuillus et conifères',
    'Herbaceous formation', 
    'Lande', 
    'Peupleraie'
]

english_formation = [
'1 Closed pure chestnut forest',
'1 Closed pure deciduous oak forest',
'1 Closed pure evergreen oak forest',
'1 Closed pure broadleaf forest (in patches)',
'1 Closed pure beech forest', 
'5 Closed pure conifer forest (in patches)',
'5 Closed pure Douglas fir forest',
'5 Closed pure larch forest',
'5 Closed pure Aleppo pine forest',
'5 Closed pure Corsican or Austrian pine forest',
'5 Closed pure maritime pine forest',
'5 Closed pure Scots pine forest',
'5 Closed pure mountain pine or Swiss pine forest',
'1 Closed pure black locust forest', 
'5 Closed fir or spruce forest',
'5 Closed pure forest of other conifers (excluding pines)',
'1 Closed pure forest of other broadleaf species',
'5 Closed pure forest of other pine species',
'3 Closed forest without tree cover',
'4 Closed mixed conifer forest',
'4 Closed mixed forest (predominantly conifers)',
'2 Closed mixed broadleaf forest',
'2 Closed mixed forest (predominantly broadleaf species)',
'4 Closed mixed pine forest',
'4 Closed mixed forest of other conifers',
'4 Open pure conifer forest',
'2 Open pure broadleaf forest',
'3 Open forest without tree cover',
'3 Open mixed broadleaf and conifer forest', 
'3 Herbaceous formation', 
'3 Heathland',
'3 Poplar plantation'
]