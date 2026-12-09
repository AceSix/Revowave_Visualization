# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\get_spatial_clusters.py
###   @Author: AceSix
###   @Date: 2026-03-11 20:17:10
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-30 20:19:44
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import sys
import yaml
import pickle
import numpy as np
from sklearn.decomposition import PCA

from data_generator.SpatialClustering import SpatialGaussianMixtureModel
from data_generator.utils import build_spatial_weights, get_yaml_val
from data_generator.data import load_BDForet_registered, load_pkl_region

BASE_CLUSTER_SIZE = 40
CONFIG_FILE_PATH = './yamls/Ardeche.yaml'


def train_SGMM(config_path = CONFIG_FILE_PATH):
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)

    # input config
    FP_FILE = get_yaml_val(config, 'input/footprint_file')
    FP_FILE_TYPE = get_yaml_val(config, 'input/footprint_format')


    if FP_FILE_TYPE=='BDForet_registered':
        rhs, coords = load_BDForet_registered(FP_FILE)
    elif FP_FILE_TYPE=='pkl_region':
        rhs, coords = load_pkl_region(FP_FILE)
    OUTPUT_PATH = get_yaml_val(config, 'output/path')


    ### train hierarchical Spatial GMM on PCA latents
    pca_model = PCA(n_components=6).fit(rhs)
    # pca_model = CovariancePCA(6).fit(_cov(rhs) - 1e-6*rhs.T @ L @ rhs)
    latents = pca_model.transform(rhs)
    print(pca_model.explained_variance_ratio_)


    norm_params = [coords.mean(0), coords.std(0).mean(), latents.mean(0), latents.std(0)] 
    norm_coords = (coords - norm_params[0])/norm_params[1]
    norm_latents = (latents - norm_params[2])/norm_params[3]


    cluster_num = int(len(rhs)//BASE_CLUSTER_SIZE//10)

    model = SpatialGaussianMixtureModel(
            n_components=cluster_num,
            max_iter=200,
            tol=1e-4,
            chunk_size=10000,
            standardize=False,
            spatial_scale=1.2,
            feature_scale=1.0,
            verbose=1,
            random_state=0,
        ).fit(norm_coords, norm_latents)


    labels = model.predict(norm_coords, norm_latents)

    clusters = []
    sub_clusters = []
    for l in np.unique(labels):
        flag = labels==l
        if np.sum(flag)<30:
            continue

        clusters.append({
            "mu_s" : model.mu_s_[l],
            "sigma_s" : model.Sigma_s_[l],
            "mu_x" : model.mu_x_[l],
            "var_x" : model.var_x_[l],
            "rh_center" : rhs[flag].mean(0)
        })

        sub_n = np.sum(flag)//BASE_CLUSTER_SIZE
        sub_n = max(sub_n, 1)
        sub_model = SpatialGaussianMixtureModel(
            n_components=sub_n,
            max_iter=100,
            tol=1e-4,
            chunk_size=10000,
            standardize=False,
            spatial_scale=1.2,
            feature_scale=1.0,
            verbose=0,
            random_state=0,
        ).fit(norm_coords[flag], norm_latents[flag])

        sub_labels = sub_model.predict(norm_coords[flag], norm_latents[flag])
        for s_l in np.unique(sub_labels):
            s_flag = sub_labels==s_l
            if np.sum(s_flag)<5:
                continue
            
            sub_clusters.append({
                "mu_s" : sub_model.mu_s_[s_l],
                "sigma_s" : sub_model.Sigma_s_[s_l],
                "mu_x" : sub_model.mu_x_[s_l],
                "var_x" : sub_model.var_x_[s_l],
                "rh_center" : rhs[flag][s_flag].mean(0)
            })

    print(f'Cluster numbers: {len(clusters)} {len(sub_clusters)}')

    sub_model_merged = SpatialGaussianMixtureModel(
            n_components=len(sub_clusters),
            max_iter=100,
            tol=1e-4,
            chunk_size=10000,
            standardize=False,
            # optionally tune relative influence:
            spatial_scale=1.2,
            feature_scale=1.0,
            verbose=0,
            random_state=0,
        )
    sub_model_merged.mu_s_ = np.array([c['mu_s'] for c in sub_clusters])
    sub_model_merged.Sigma_s_ = np.array([c['sigma_s'] for c in sub_clusters])
    sub_model_merged.mu_x_ = np.array([c['mu_x'] for c in sub_clusters])
    sub_model_merged.var_x_ = np.array([c['var_x'] for c in sub_clusters])

    sub_labels_merged = sub_model_merged.predict(norm_coords, norm_latents)

    output = {
            'norm_params':norm_params,
            'labels':labels,
            'sub_labels':sub_labels_merged,
            'clusters':clusters,
            'sub_clusters':sub_clusters,
        }

    BASE_FILENAME = get_yaml_val(config, 'output/base_filename')
    with open(f"{OUTPUT_PATH}/SGMM_{BASE_FILENAME}.pkl", 'wb') as f:
        pickle.dump(output, f, protocol=pickle.HIGHEST_PROTOCOL)

    return output
    

if __name__=="__main__":
    _ = train_SGMM()