# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\data_generator\imagery_tools.py
###   @Author: AceSix
###   @Date: 2026-03-09 22:30:10
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-30 19:59:06
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################

import numpy as np
import pyproj
from pyproj import Transformer
from PIL import Image


import rasterio
from rasterio.crs import CRS
from rasterio.merge import merge
from rasterio.transform import from_bounds
from rasterio.warp import calculate_default_transform, reproject, Resampling, transform_bounds



def save_rgba_png(path, rgba):
    rgba8 = (np.clip(rgba, 0, 1) * 255).astype(np.uint8)
    img = Image.fromarray(rgba8, mode="RGBA")
    img.save(path)

def save_rgb_png(path, rgba):
    rgba8 = (np.clip(rgba, 0, 1) * 255).astype(np.uint8)
    img = Image.fromarray(rgba8, mode="RGB")
    img.save(path)
    
def read_band(file_path):
    """Reads a single Landsat band."""
    with rasterio.open(file_path) as src:
        return src.read(1), src.meta, src.transform, src.crs, src.bounds


def composite_rgb(red_path, green_path, blue_path):
    """Creates an RGB composite from Landsat bands."""
    red, meta, trans, crs, bounds = read_band(red_path)
    green, _, _, _, _ = read_band(green_path)
    blue, _, _, _, _ = read_band(blue_path)

    # Stack bands to create RGB composite
    rgb = np.dstack([red, green, blue])
    return rgb, meta, trans, crs.to_string(), bounds


def landsat_coord_convert(x, y, src_crs="EPSG:32633", trg_crs="EPSG:4326"):
    transformer = Transformer.from_crs(src_crs, trg_crs, always_xy=True)
    x2, y2 = transformer.transform(x, y)
    return x2, y2


def resample_region_landsat(landsat_sources, bounds_wesn, bands=("04", "03", "02"), out_crs="EPSG:4326", 
                            out_width=2048, out_height=2048, resampling=Resampling.cubic, rgb_scale=None,):

    W, E, S, N = bounds_wesn
    dst_crs = CRS.from_string(out_crs)
    dst_transform = from_bounds(W, S, E, N, out_width, out_height)

    accum = np.zeros((3, out_height, out_width), dtype=np.float32)
    weight = np.zeros((out_height, out_width), dtype=np.float32)

    for landsat_src in landsat_sources:
        red_band   = f"{landsat_src}.v2.0.B{bands[0]}.tif"
        green_band = f"{landsat_src}.v2.0.B{bands[1]}.tif"
        blue_band  = f"{landsat_src}.v2.0.B{bands[2]}.tif"

        rgb, meta, src_transform, src_crs, landsat_bound = composite_rgb(red_band, green_band, blue_band)

        # Convert to channel-first for rasterio
        src_rgb = np.moveaxis(rgb, -1, 0).astype(np.float32)

        # Build source validity mask
        # Adjust this if your nodata convention is different
        # valid_mask = np.isfinite(src_rgb).all(axis=0).astype(np.float32)
        valid_mask = (src_rgb.min(0)>-1000).astype(np.float32)

        # Reproject RGB into destination canvas
        dst_rgb = np.zeros((3, out_height, out_width), dtype=np.float32)
        for c in range(3):
            reproject(
                source=src_rgb[c],
                destination=dst_rgb[c],
                src_transform=src_transform,
                src_crs=src_crs,
                dst_transform=dst_transform,
                dst_crs=dst_crs,
                resampling=resampling,
                src_nodata=np.nan,
                dst_nodata=0,
            )

        # Reproject mask too
        dst_mask = np.zeros((out_height, out_width), dtype=np.float32)
        reproject(
            source=valid_mask,
            destination=dst_mask,
            src_transform=src_transform,
            src_crs=src_crs,
            dst_transform=dst_transform,
            dst_crs=dst_crs,
            resampling=Resampling.nearest,
            src_nodata=0,
            dst_nodata=0,
        )

        dst_mask = (dst_mask > 0.5).astype(np.float32)

        dst_rgb[np.isnan(dst_rgb)] = 0

        accum += dst_rgb * dst_mask[None, :, :]
        weight += dst_mask

    weight_safe = np.where(weight > 0, weight, 1.0)
    mosaic = accum / weight_safe[None, :, :]
    alpha = (weight > 0).astype(np.float32)

    if rgb_scale is not None:
        mosaic = mosaic / rgb_scale

    mosaic = np.moveaxis(mosaic, 0, -1)  # (H, W, 3)
    return mosaic, alpha, dst_transform



def merge_naip_items(items, crop_bounds):
    srcs = []
    try:
        # Open all rasters
        for item in items:
            href = item.assets["image"].href
            srcs.append(rasterio.open(href))

        # Merge (native CRS)
        src_crs = srcs[0].crs

        crop_bounds_src = transform_bounds(
            "EPSG:4326",
            src_crs,
            *crop_bounds
        )
        mosaic, out_transform = merge(srcs, bounds=crop_bounds_src, res=(5.0, 5.0))

        # Reproject to EPSG:4326
        dst_crs = "EPSG:4326"

        transform, width, height = calculate_default_transform(
            src_crs,
            dst_crs,
            mosaic.shape[2],
            mosaic.shape[1],
            *rasterio.transform.array_bounds(
                mosaic.shape[1],
                mosaic.shape[2],
                out_transform
            )
        )

        reprojected = np.zeros((mosaic.shape[0], height, width), dtype=mosaic.dtype)

        for i in range(mosaic.shape[0]):
            reproject(
                source=mosaic[i],
                destination=reprojected[i],
                src_transform=out_transform,
                src_crs=src_crs,
                dst_transform=transform,
                dst_crs=dst_crs,
                resampling=Resampling.bilinear
            )

        profile = srcs[0].profile.copy()
        profile.update(
            driver="GTiff",
            height=height,
            width=width,
            transform=transform,
            crs=dst_crs,
            count=reprojected.shape[0],
        )

        return {
            "count": reprojected.shape[0],
            "height": height,
            "width": width,
            "crs": dst_crs,
            "transform": transform,
            "mosaic": reprojected,
            "profile": profile,
        }

    finally:
        for src in srcs:
            src.close()
            

def get_region_landsat(landsat_src, bounds, bands=['04', '03', '02']):
    red_band   = f"{landsat_src}.v2.0.B{bands[0]}.tif"
    green_band = f"{landsat_src}.v2.0.B{bands[1]}.tif"
    blue_band  = f"{landsat_src}.v2.0.B{bands[2]}.tif"

    rgb, meta, trans, crs, landsat_bound = composite_rgb(red_band, green_band, blue_band)

    # bounds = [W, E, S, N] in EPSG:4326
    W, E, S, N = bounds

    # Convert the four geographic corners into image pixel coords
    corners_lonlat = [
        (W, N),  # top-left
        (W, S),  # bottom-left
        (E, S),  # bottom-right
        (E, N),  # top-right
    ]

    pixel_corners = []
    for lon, lat in corners_lonlat:
        x, y = landsat_coord_convert(lon, lat, "EPSG:4326", crs)
        col, row = ~trans * (x, y)   # IMPORTANT: col first, row second
        pixel_corners.append((col, row))

    cols = [c for c, r in pixel_corners]
    rows = [r for c, r in pixel_corners]

    col_start = int(np.floor(min(cols)))
    col_end   = int(np.ceil(max(cols)))
    row_start = int(np.floor(min(rows)))
    row_end   = int(np.ceil(max(rows)))

    # Clip to image bounds
    row_start = np.clip(row_start, 0, rgb.shape[0])
    row_end   = np.clip(row_end,   0, rgb.shape[0])
    col_start = np.clip(col_start, 0, rgb.shape[1])
    col_end   = np.clip(col_end,   0, rgb.shape[1])

    cropped = rgb[row_start:row_end, col_start:col_end]

    # Convert cropped pixel bounds back to geographic extent for imshow
    # imshow extent = [xmin, xmax, ymin, ymax] = [W, E, S, N]
    left,  top    = trans * (col_start, row_start)
    right, bottom = trans * (col_end,   row_end)

    W2, N2 = landsat_coord_convert(left,  top,    crs, "EPSG:4326")
    E2, S2 = landsat_coord_convert(right, bottom, crs, "EPSG:4326")

    return cropped, [W2, E2, S2, N2]


def get_tandemx(source, tandemx_src, product='EDEM_W84'):
    with rasterio.open(f'{source}/{tandemx_src}_V01_C/{product}/{tandemx_src}_{product}.tif') as src:
        data = src.read(1)
        region_bounds = src.bounds
    return data, region_bounds
