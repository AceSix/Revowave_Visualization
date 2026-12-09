# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\get_imagery.py
###   @Author: AceSix
###   @Date: 2026-03-11 21:29:52
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-30 23:19:09
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import os
import sys
import yaml
import geopandas as gpd
import numpy as np
import warnings
from tqdm import tqdm
import matplotlib as mpl
import matplotlib.pyplot as plt


from data_generator.utils import french_formation, english_formation
from data_generator.utils import build_spatial_weights, get_yaml_val
from data_generator.imagery_tools import resample_region_landsat, get_tandemx, save_rgba_png, save_rgb_png


CONFIG_FILE_PATH = './yamls/Userstudy_Jim.yaml'



def gen_imagery_textures(config_path = CONFIG_FILE_PATH):
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)

    OUTPUT_PATH = get_yaml_val(config, 'output/path')
    BASE_FILENAME = get_yaml_val(config, 'output/base_filename')
    GEO_BOUNDS = get_yaml_val(config, 'processing/geo_bounds')


    ######################################################
    ################   BDForet polygon  ##################
    ######################################################

    # formation_dir = get_yaml_val(config, 'imagery/Formation/dir')
    # gdf_formation = gpd.read_file(formation_dir).to_crs(epsg=4326)          # WGS84
    # mapping = dict(zip(french_formation, english_formation))
    # gdf_formation["TFV_EN"] = gdf_formation["TFV"].map(mapping)

    # fig, ax = plt.subplots(figsize=(12, 12))

    # fig.patch.set_alpha(0)
    # ax.set_facecolor('none')
    # gdf_formation.plot(column="TFV_EN", ax=ax, legend=False, edgecolor=None, cmap="rainbow")
    # ax.set_xlim(*GEO_BOUNDS[:2])
    # ax.set_ylim(*GEO_BOUNDS[2:])

    # ax.set_axis_off()
    # fig.savefig(f"{OUTPUT_PATH}/{BASE_FILENAME}_TFV.png", bbox_inches="tight", pad_inches=0, dpi=300)


    ######################################################
    ################  Landsat channels  ##################
    ######################################################

    # landsat_dir = get_yaml_val(config, 'imagery/Landsat/dir')
    # rgb_scale = get_yaml_val(config, 'imagery/Landsat/scale')

    # landsat_sources = [os.path.join(landsat_dir, f) for f in get_yaml_val(config, 'imagery/Landsat/files')]
    # merged_rgb, alpha, out_transform = resample_region_landsat(
    #     landsat_sources=landsat_sources,
    #     bounds_wesn=GEO_BOUNDS,
    #     bands=("04", "03", "02"),
    #     out_crs="EPSG:4326",
    #     out_width=int((GEO_BOUNDS[1] - GEO_BOUNDS[0])*111000/15),
    #     out_height=int((GEO_BOUNDS[3] - GEO_BOUNDS[2])*111000/15),
    #     rgb_scale=rgb_scale,
    # )
    # rgba = np.concatenate(
    #     [np.clip(merged_rgb, 0, 1), alpha[..., None]],
    #     axis=-1
    # )
    # save_rgba_png(f"{OUTPUT_PATH}/{BASE_FILENAME}_Landsat.png", rgba)

    # fig, ax = plt.subplots(figsize=(5,5))
    # ax.imshow(rgba, extent=GEO_BOUNDS)

    ######################################################
    ##################  Tandem-X 90m  ####################
    ######################################################
    bounds = []
    dems = []
    tandemx_dir = get_yaml_val(config, 'imagery/TandemX/dir')
    for row in get_yaml_val(config, 'imagery/TandemX/files'):
        dems.append([])
        for f_name in row:
            if f_name == "nan":
                dem_patch = np.zeros((1201, 1201))
            else:
                dem_patch, bounds_patch = get_tandemx(tandemx_dir, f_name, 'DEM')
                bounds.append(bounds_patch)
            dems[-1].append(dem_patch[:-1, :-1])
            
    bounds = np.array(bounds)


    dem_merged = np.concatenate([np.concatenate(row, axis=1) for row in dems], axis=0)
    bounds_merged = [bounds[:, 0].min(), bounds[:, 2].max(), bounds[:, 1].min(), bounds[:, 3].max()]

    H, W = dem_merged.shape

    ratio_top    = (bounds_merged[3] - GEO_BOUNDS[3])/(bounds_merged[3] - bounds_merged[2])
    ratio_bottom = (bounds_merged[3] - GEO_BOUNDS[2])/(bounds_merged[3] - bounds_merged[2])
    ratio_left   = (bounds_merged[0] - GEO_BOUNDS[0])/(bounds_merged[0] - bounds_merged[1])
    ratio_right  = (bounds_merged[0] - GEO_BOUNDS[1])/(bounds_merged[0] - bounds_merged[1])

    dem_in_region = dem_merged[int(ratio_top*H): int(ratio_bottom*H), int(ratio_left*W): int(ratio_right*W)]
    dem_flipped = np.flipud(dem_in_region)
    H, W = dem_flipped.shape
        
    with open(f'{OUTPUT_PATH}/{BASE_FILENAME}_dem.bin', "wb") as f:
        np.array([H, W], dtype=np.int32).tofile(f)
        dem_flipped.astype(np.float32).tofile(f)



    dem_values = dem_in_region[np.isfinite(dem_in_region)]
    dem_min = 0 if np.percentile(dem_values, 1)<0 else np.percentile(dem_values, 1)
    dem_max = np.percentile(dem_values, 99)
    dem_norm = mpl.colors.Normalize(dem_min, dem_max)
    rgb_dem = np.repeat(dem_norm(dem_in_region)[..., np.newaxis], 3, axis=-1)
    save_rgb_png(f"{OUTPUT_PATH}/{BASE_FILENAME}_TandemX.png", rgb_dem)

    fig, ax = plt.subplots(figsize=(9,9))
    ax.imshow(rgb_dem, extent=GEO_BOUNDS, norm=dem_norm)


    
    
if __name__=="__main__":
    gen_imagery_textures('./yamls/Userstudy_Jim.yaml')
    plt.show()