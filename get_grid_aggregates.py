# -*- coding:utf-8 -*-
###################################################################
###   Grid-based mean aggregation of GEDI footprints.
###
###   Writes <base>_grid_subcluster.bin and <base>_grid_cluster.bin in the
###   same binary layout as pkl2bin.py, so the Unity app loads them the same
###   way as the GMM-based files. Each aggregate spindle is the mean RH profile
###   of all footprints whose ground position falls in one square grid cell,
###   placed at the members' centroid.
###
###   Optional yaml block (defaults shown):
###     aggregation:
###       grid:
###         subcluster_cell_m: 2000
###         cluster_cell_m: 6000
###         min_footprints: 5
###################################################################
import json
import yaml
import numpy as np

from data_generator.utils import get_yaml_val
from pkl2bin import load_area_footprints, make_wave_fn, write_spindle_bin

CONFIG_FILE_PATH = './yamls/Ardeche.yaml'

DEFAULT_SUBCLUSTER_CELL_M = 2000
DEFAULT_CLUSTER_CELL_M = 6000
DEFAULT_MIN_FOOTPRINTS = 5


def grid_mean_aggregate(rhs, lons, lats, elevations, geo_bounds, cell_m, min_footprints):
    """Mean RH per grid cell.

    The grid lives in a local metric frame centred on the scene (the same
    equirectangular approximation the Unity app uses), so cells are square in
    meters. Returns per-cell mean RH, centroid lon/lat, elevation of the member
    footprint nearest the centroid, and the member count.
    """
    c_lon = (geo_bounds[0] + geo_bounds[1]) / 2
    c_lat = (geo_bounds[2] + geo_bounds[3]) / 2
    x = (lons - c_lon) * 111000.0 * np.cos(np.radians(c_lat))
    z = (lats - c_lat) * 111000.0

    ix = np.floor(x / cell_m).astype(np.int64)
    iz = np.floor(z / cell_m).astype(np.int64)
    _, cell_of, counts = np.unique(np.c_[ix, iz], axis=0, return_inverse=True, return_counts=True)
    cell_of = cell_of.ravel()

    order = np.argsort(cell_of, kind='stable')
    starts = np.r_[0, np.cumsum(counts)[:-1]]

    out = {'rh': [], 'lon': [], 'lat': [], 'elev': [], 'count': []}
    for cell, (start, n) in enumerate(zip(starts, counts)):
        if n < min_footprints:
            continue
        members = order[start:start + n]
        lon_c = lons[members].mean()
        lat_c = lats[members].mean()
        d2 = (lons[members] - lon_c) ** 2 + (lats[members] - lat_c) ** 2
        out['rh'].append(rhs[members].mean(0))
        out['lon'].append(lon_c)
        out['lat'].append(lat_c)
        out['elev'].append(elevations[members[np.argmin(d2)]])
        out['count'].append(int(n))
    return out


def gen_grid_aggregates(config_path=CONFIG_FILE_PATH):
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)

    output_path = get_yaml_val(config, 'output/path')
    base_filename = get_yaml_val(config, 'output/base_filename')
    geo_bounds = get_yaml_val(config, 'processing/geo_bounds')
    cell_sizes = {
        'subcluster': float(get_yaml_val(config, 'aggregation/grid/subcluster_cell_m', DEFAULT_SUBCLUSTER_CELL_M)),
        'cluster': float(get_yaml_val(config, 'aggregation/grid/cluster_cell_m', DEFAULT_CLUSTER_CELL_M)),
    }
    min_footprints = int(get_yaml_val(config, 'aggregation/grid/min_footprints', DEFAULT_MIN_FOOTPRINTS))

    footprints = load_area_footprints(config)
    wave_fn = make_wave_fn(config)

    rhs = np.array([fp['rh'] for fp in footprints], dtype=np.float64)
    lons = np.array([fp['lon_lowestmode'] for fp in footprints], dtype=np.float64)
    lats = np.array([fp['lat_lowestmode'] for fp in footprints], dtype=np.float64)
    elevations = np.array([fp['infer_elevation'] for fp in footprints], dtype=np.float64)

    info = {'method': 'grid_mean', 'min_footprints': min_footprints,
            'footprints': int(len(footprints)), 'levels': {}}

    for level in ('subcluster', 'cluster'):
        agg = grid_mean_aggregate(rhs, lons, lats, elevations, geo_bounds,
                                  cell_sizes[level], min_footprints)
        waves, positions = zip(*[wave_fn(rh) for rh in agg['rh']])
        lon_a = np.array(agg['lon'], dtype=np.float32)
        lat_a = np.array(agg['lat'], dtype=np.float32)
        elev_a = np.array(agg['elev'], dtype=np.float32)
        # Aggregates have no instrument position: point the spindle straight up,
        # exactly as pkl2bin does for the GMM clusters.
        out_file = f'{output_path}/{base_filename}_grid_{level}.bin'
        write_spindle_bin(out_file, waves, positions, lon_a, lat_a, elev_a,
                          lon_a, lat_a, elev_a + 1)

        counts = np.array(agg['count'])
        info['levels'][level] = {
            'cell_m': cell_sizes[level],
            'spindles': int(len(counts)),
            'footprints_per_spindle_median': float(np.median(counts)),
            'footprints_per_spindle_mean': float(counts.mean()),
            'footprints_dropped_small_cells': int(len(footprints) - counts.sum()),
        }
        print(f'Grid {level}: cell {cell_sizes[level]:.0f} m -> {len(counts)} spindles '
              f'(median {np.median(counts):.0f} footprints each) -> {out_file}')

    with open(f'{output_path}/{base_filename}_grid_info.json', 'w') as f:
        json.dump(info, f, indent=2)
    return info


if __name__ == "__main__":
    gen_grid_aggregates()
