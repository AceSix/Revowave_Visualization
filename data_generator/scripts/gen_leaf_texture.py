import numpy as np
from scipy.spatial import Voronoi
from PIL import Image, ImageDraw


def voronoi_finite_polygons_2d(vor, radius=None):
    if vor.points.shape[1] != 2:
        raise ValueError("Requires 2D input")

    new_regions = []
    new_vertices = vor.vertices.tolist()

    center = vor.points.mean(axis=0)
    if radius is None:
        radius = np.ptp(vor.points, axis=0).max() * 2

    all_ridges = {}
    for (p1, p2), (v1, v2) in zip(vor.ridge_points, vor.ridge_vertices):
        all_ridges.setdefault(p1, []).append((p2, v1, v2))
        all_ridges.setdefault(p2, []).append((p1, v1, v2))

    for p1, region_idx in enumerate(vor.point_region):
        vertices = vor.regions[region_idx]

        if all(v >= 0 for v in vertices):
            new_regions.append(vertices)
            continue

        ridges = all_ridges[p1]
        new_region = [v for v in vertices if v >= 0]

        for p2, v1, v2 in ridges:
            if v1 >= 0 and v2 >= 0:
                continue

            v = v1 if v1 >= 0 else v2
            tangent = vor.points[p2] - vor.points[p1]
            tangent /= np.linalg.norm(tangent)
            normal = np.array([-tangent[1], tangent[0]])

            midpoint = vor.points[[p1, p2]].mean(axis=0)
            direction = np.sign(np.dot(midpoint - center, normal)) * normal
            far_point = vor.vertices[v] + direction * radius

            new_vertices.append(far_point.tolist())
            new_region.append(len(new_vertices) - 1)

        vs = np.asarray([new_vertices[v] for v in new_region])
        c = vs.mean(axis=0)
        angles = np.arctan2(vs[:, 1] - c[1], vs[:, 0] - c[0])
        new_region = [v for _, v in sorted(zip(angles, new_region))]

        new_regions.append(new_region)

    return new_regions, np.asarray(new_vertices)


def sutherland_hodgman_clip(polygon, bbox):
    xmin, ymin, xmax, ymax = bbox

    def clip_edge(poly, inside, intersect):
        if not poly:
            return []
        output = []
        prev = poly[-1]
        prev_inside = inside(prev)
        for curr in poly:
            curr_inside = inside(curr)
            if curr_inside:
                if not prev_inside:
                    output.append(intersect(prev, curr))
                output.append(curr)
            elif prev_inside:
                output.append(intersect(prev, curr))
            prev = curr
            prev_inside = curr_inside
        return output

    def intersect_left(p1, p2):
        x = xmin
        t = (x - p1[0]) / (p2[0] - p1[0])
        y = p1[1] + t * (p2[1] - p1[1])
        return np.array([x, y])

    def intersect_right(p1, p2):
        x = xmax
        t = (x - p1[0]) / (p2[0] - p1[0])
        y = p1[1] + t * (p2[1] - p1[1])
        return np.array([x, y])

    def intersect_bottom(p1, p2):
        y = ymin
        t = (y - p1[1]) / (p2[1] - p1[1])
        x = p1[0] + t * (p2[0] - p1[0])
        return np.array([x, y])

    def intersect_top(p1, p2):
        y = ymax
        t = (y - p1[1]) / (p2[1] - p1[1])
        x = p1[0] + t * (p2[0] - p1[0])
        return np.array([x, y])

    poly = [np.asarray(p, dtype=float) for p in polygon]
    # poly = clip_edge(poly, lambda p: p[0] >= xmin, intersect_left)
    # poly = clip_edge(poly, lambda p: p[0] <= xmax, intersect_right)
    # poly = clip_edge(poly, lambda p: p[1] >= ymin, intersect_bottom)
    # poly = clip_edge(poly, lambda p: p[1] <= ymax, intersect_top)
    return poly


def generate_tileable_voronoi_texture(
    width=1024,
    height=1024,
    n_points=1000,
    line_width=2,
    seed=2026,
    out_path="tileable_voronoi.png",
):
    rng = np.random.default_rng(seed)

    # Base points in one tile
    base_points = np.column_stack([
        rng.uniform(0, width, n_points),
        rng.uniform(0, height, n_points),
    ])

    # Replicate into 9 tiles so Voronoi neighborhoods wrap across boundaries
    tiled_points = []
    center_indices = []

    idx = 0
    for dx in (-width, 0, width):
        pts = base_points + np.array([dx, 0])
        tiled_points.append(pts)

        if dx == 0:
            center_indices = list(range(idx, idx + n_points))
        idx += n_points

    tiled_points = np.vstack(tiled_points)

    vor = Voronoi(tiled_points)
    regions, vertices = voronoi_finite_polygons_2d(
        vor, radius=max(width, height) * 4
    )

    img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(img)

    bbox = (0, 0, width - 1, height - 1)

    # Only draw cells corresponding to the center tile points
    for i in center_indices:
        region = regions[i]
        polygon = vertices[region]
        clipped = sutherland_hodgman_clip(polygon, bbox)

        if len(clipped) < 2:
            continue

        xy = [(float(p[0]), float(p[1])) for p in clipped]
        xy.append(xy[0])
        draw.line(xy, fill=255, width=line_width, joint="curve")

    img.save(out_path)
    return img


if __name__ == "__main__":
    generate_tileable_voronoi_texture(
        width=1024,
        height=1024,
        n_points=600,
        line_width=2,
        seed=2026,
        out_path="tileable_voronoi.png",
    )