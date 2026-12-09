# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\download_naip.py
###   @Author: AceSix
###   @Date: 2026-03-25 19:15:41
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-25 19:46:26
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import yaml
import numpy as np
from PIL import Image
import rasterio

import pystac_client
import planetary_computer
import stackstac

from data_generator.utils import get_yaml_val
from data_generator.imagery_tools import merge_naip_items, save_rgb_png


CONFIG_FILE_PATH = './yamls/Aude.yaml'

def download_naip(config_path = CONFIG_FILE_PATH):
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    
    OUTPUT_PATH = get_yaml_val(config, 'output/path')
    BASE_FILENAME = get_yaml_val(config, 'output/base_filename')
    GEO_BOUNDS = get_yaml_val(config, 'processing/geo_bounds')


    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1"
    )

    search = catalog.search(
        collections=["naip"],
        bbox=[GEO_BOUNDS[0], GEO_BOUNDS[2], GEO_BOUNDS[1], GEO_BOUNDS[3]],
        datetime="2021-01-01/2023-12-31"
    )

    items = list(search.items())
    items = [planetary_computer.sign(item) for item in items]

    result = merge_naip_items(items, [GEO_BOUNDS[0], GEO_BOUNDS[2], GEO_BOUNDS[1], GEO_BOUNDS[3]])
    img = np.transpose(result['mosaic'], (1, 2, 0))

    save_rgb_png(f"{OUTPUT_PATH}/{BASE_FILENAME}_NAIP.png", img)
    
    
if __name__=="__main__":
    download_naip('./yamls/Userstudy_Joe.yaml')
    # plt.show()