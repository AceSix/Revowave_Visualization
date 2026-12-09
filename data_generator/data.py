# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\data_generator\data.py
###   @Author: AceSix
###   @Date: 2026-03-11 20:32:14
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-23 12:33:44
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################

import pickle
import numpy as np


def load_BDForet_registered(path: str) -> tuple[np.ndarray, np.ndarray]:
    with open(path, 'rb') as f:
        data = pickle.load(f)

    rhs = []
    lngs = []
    lats = []

    for k, v in data.items():
        rhs += [fp['rh'] for fp in v]
        lngs += [fp['lon_lowestmode'] for fp in v]
        lats += [fp['lat_lowestmode'] for fp in v]

    rhs = np.array(rhs)
    lngs = np.array(lngs)
    lats = np.array(lats)
    coords = np.c_[lngs, lats]
    return rhs, coords


def load_pkl_region(path:str) -> tuple[np.ndarray, np.ndarray]:
    with open(path, 'rb') as f:
        data = pickle.load(f)

    rhs = [rh for rh in data['rh']]
    lngs = [prop['geolocation/longitude_bin0'] for prop in data['prop_rh']]
    lats = [prop['geolocation/latitude_bin0'] for prop in data['prop_rh']]

    rhs = np.array(rhs)
    lngs = np.array(lngs)
    lats = np.array(lats)
    coords = np.c_[lngs, lats]
    return rhs, coords
