# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\pkl2bin.py
###   @Author: AceSix
###   @Date: 2026-03-09 15:28:24
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-30 22:15:23
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import os
import sys
import yaml
import pickle
import numpy as np
import warnings
from tqdm import tqdm

from data_generator.utils import _get_rh2wave, adaptive_downsample, get_yaml_val
h_sample, rh2wave = _get_rh2wave()


warnings.filterwarnings("ignore", category=DeprecationWarning)

CONFIG_FILE_PATH = './yamls/Ardeche.yaml'


########################################################################################
############################     shared helpers              ###########################
########################################################################################

def load_area_footprints(config):
    """Loads the footprint pickle named in the yaml and keeps those inside processing/geo_bounds."""
    FP_FILE = config.get('input', {}).get('footprint_file')
    FP_FILE_TYPE = get_yaml_val(config, 'input/footprint_format')
    GEO_BOUNDS = config.get('processing', {}).get('geo_bounds')
    assert len(GEO_BOUNDS)==4, f"geo bounds error"

    with open(FP_FILE, 'rb') as f:
        data = pickle.load(f)

    footprints = []
    if FP_FILE_TYPE=='BDForet_registered':
        for k, v in data.items():
            footprints += v
    else:
        for rh, prop in zip(data['rh'], data['prop_rh']):
            prop['rh'] = rh

            if prop['geolocation/digital_elevation_model'] > 0:
                prop['infer_elevation'] = prop['geolocation/digital_elevation_model']
            else:
                prop['infer_elevation'] = prop['elev_lowestmode']
            footprints.append(prop)

    def area_filter(fp):
        lat = fp['lat_lowestmode']
        lng = fp['lon_lowestmode']
        return (lng >= GEO_BOUNDS[0]) & (lng <= GEO_BOUNDS[1]) & (lat >= GEO_BOUNDS[2]) & (lat <= GEO_BOUNDS[3])

    return list(filter(area_filter, footprints))


def make_wave_fn(config):
    """Returns rh -> (downsampled waveform values, physical positions), using the yaml's processing settings."""
    proc_config = config.get('processing', {})
    ADAPTIVE_THRESHOLD = proc_config.get('adaptive_threshold', 0)
    CLIP_METERS_ABOVE_RH98 = proc_config.get('clip_meters_above_rh98', 5)
    APPLY_SQUARE_ROOT = proc_config.get('apply_square_root', False)

    def gen_downsampled_wave_from_rh(rh):
        waveform = rh2wave(rh)
        # Adaptive downsampling of raw waveform
        downsampled_values, segment_lengths, physical_positions = adaptive_downsample(waveform, h_sample, ADAPTIVE_THRESHOLD)
        # apply square root
        if APPLY_SQUARE_ROOT:
            downsampled_values = np.sqrt(downsampled_values + 1e-6)
        # clip spindles
        clip_height_above_ground = rh[98] + CLIP_METERS_ABOVE_RH98
        downsampled_values[physical_positions>clip_height_above_ground] = 0
        return downsampled_values, physical_positions

    return gen_downsampled_wave_from_rh


def write_spindle_bin(path, waves, positions, lons, lats, elevs, inst_lons, inst_lats, inst_alts):
    """Writes spindles in the layout read by Unity's BinaryParser."""
    sample_counts = np.array([len(ds) for ds in waves]).astype(np.int32)
    waves = np.concatenate(waves, 0).astype(np.float32)
    positions = np.concatenate(positions, 0).astype(np.float32)

    N = len(sample_counts)
    with open(path, "wb") as f:
        np.array([N], dtype=np.int32).tofile(f)
        sample_counts.tofile(f)

        waves.tofile(f)
        positions.tofile(f)

        np.asarray(lons, dtype=np.float32).tofile(f)
        np.asarray(lats, dtype=np.float32).tofile(f)
        np.asarray(elevs, dtype=np.float32).tofile(f)
        np.asarray(inst_lons, dtype=np.float32).tofile(f)
        np.asarray(inst_lats, dtype=np.float32).tofile(f)
        np.asarray(inst_alts, dtype=np.float32).tofile(f)


########################################################################################
############################     main conversion             ###########################
########################################################################################

def gen_VIS_footprints(config_path = CONFIG_FILE_PATH):
    # ====== START YAML STUFF ======
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)

    # processing config
    proc_config = config.get('processing', {})
    ADAPTIVE_THRESHOLD = proc_config.get('adaptive_threshold', 0)
    GEO_BOUNDS = proc_config.get('geo_bounds')
    assert len(GEO_BOUNDS)==4, f"geo bounds error"
    CLIP_METERS_ABOVE_RH98 = proc_config.get('clip_meters_above_rh98', 5)

    # output config
    output_config = config.get('output', {})
    OUTPUT_PATH = output_config.get('path')
    BASE_FILENAME = output_config.get('base_filename')
    if not OUTPUT_PATH or not BASE_FILENAME:
        print("Output error")
        sys.exit(1)

    # output filename
    OUTPUT_FILENAME = f'{BASE_FILENAME}'


    # ====== END YAML STUFF ======

    # Print stats
    if ADAPTIVE_THRESHOLD == 0:
        print(f'Adaptive sampling threshold: \t{ADAPTIVE_THRESHOLD} (off)')
    else:
        print(f'Adaptive sampling threshold: \t{ADAPTIVE_THRESHOLD}')
    print(f'Meters clipped above RH98: \t{CLIP_METERS_ABOVE_RH98}m')

    def area_filter_lnglat(lng, lat):
        return (lng >= GEO_BOUNDS[0]) & (lng <= GEO_BOUNDS[1]) & (lat >= GEO_BOUNDS[2]) & (lat <= GEO_BOUNDS[3])

    ########################################################################################
    ############################     extract footprint data      ###########################
    ########################################################################################
    footprints = load_area_footprints(config)
    gen_downsampled_wave_from_rh = make_wave_fn(config)
    downsampled, positions = [], []

    for fp in tqdm(footprints):
        downsampled_values, physical_positions = gen_downsampled_wave_from_rh(fp['rh'])
        downsampled.append(downsampled_values)
        positions.append(physical_positions)

    longitudes = np.array([fp['lon_lowestmode'] for fp in footprints]).astype(np.float32)
    latitudes = np.array([fp['lat_lowestmode'] for fp in footprints]).astype(np.float32)
    elevations = np.array([fp['infer_elevation'] for fp in footprints]).astype(np.float32)
    instrument_lons = np.array([fp['geolocation/longitude_instrument'] for fp in footprints]).astype(np.float32)
    instrument_lats = np.array([fp['geolocation/latitude_instrument'] for fp in footprints]).astype(np.float32)
    instrument_alts = np.array([fp['geolocation/altitude_instrument'] for fp in footprints]).astype(np.float32)

    write_spindle_bin(f'{OUTPUT_PATH}/{OUTPUT_FILENAME}.bin', downsampled, positions,
                      longitudes, latitudes, elevations,
                      instrument_lons, instrument_lats, instrument_alts)

    print(f'\nOutput path: \t\t\t{OUTPUT_PATH}')
    print(f'Output filename: \t\t{OUTPUT_FILENAME}')



    ########################################################################################
    ############################      extract cluster data       ###########################
    ########################################################################################

    CLUSTER_FILE = f"{OUTPUT_PATH}/SGMM_{BASE_FILENAME}.pkl"
    with open(CLUSTER_FILE, 'rb') as f:
        cluster_data = pickle.load(f)
    norm_params = cluster_data['norm_params']
    clusters = cluster_data['clusters']
    sub_clusters = cluster_data['sub_clusters']

    coords = np.c_[longitudes, latitudes]


    for cluster_set, cluster_out_path in [(clusters, 'cluster'), (sub_clusters, 'subcluster')]:
        c_longitudes, c_latitudes, c_elevations = [], [], []
        c_downsampled, c_positions = [], []

        for i, c_fp in enumerate(cluster_set):
            c_coords = c_fp["mu_s"]*norm_params[1] + norm_params[0]

            if not area_filter_lnglat(c_coords[0], c_coords[1]):
                continue

            c_longitudes.append(c_coords[0])
            c_latitudes.append(c_coords[1])

            closest = np.linalg.norm(coords - c_coords, axis=1).argmin()
            c_elevations.append(elevations[closest])

            downsampled_values, physical_positions = gen_downsampled_wave_from_rh(c_fp['rh_center'])
            c_downsampled.append(downsampled_values)
            c_positions.append(physical_positions)

        c_longitudes = np.array(c_longitudes).astype(np.float32)
        c_latitudes = np.array(c_latitudes).astype(np.float32)
        c_elevations = np.array(c_elevations).astype(np.float32)
        c_elevations_sim = c_elevations + 1

        write_spindle_bin(f'{OUTPUT_PATH}/{OUTPUT_FILENAME}_{cluster_out_path}.bin', c_downsampled, c_positions,
                          c_longitudes, c_latitudes, c_elevations,
                          c_longitudes, c_latitudes, c_elevations_sim)


if __name__=="__main__":
    gen_VIS_footprints()
