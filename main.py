# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\main.py
###   @Author: AceSix
###   @Date: 2026-03-12 13:07:49
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-30 23:17:41
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import os
import yaml

from data_generator.utils import get_yaml_val

from get_imagery import gen_imagery_textures
from pkl2bin import gen_VIS_footprints
from get_spatial_clusters import train_SGMM
from get_grid_aggregates import gen_grid_aggregates



# CONFIG_FILE_PATH = './yamls/Aude.yaml'
CONFIG_FILE_PATH = './yamls/Userstudy_Jim.yaml'


with open(CONFIG_FILE_PATH, 'r') as f:
    config = yaml.safe_load(f)

OUTPUT_PATH = get_yaml_val(config, 'output/path')
os.makedirs(OUTPUT_PATH, exist_ok=True)


# train_SGMM(CONFIG_FILE_PATH)
gen_VIS_footprints(CONFIG_FILE_PATH)
gen_grid_aggregates(CONFIG_FILE_PATH)
gen_imagery_textures(CONFIG_FILE_PATH)