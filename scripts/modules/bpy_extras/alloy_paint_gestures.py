# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Map native paint tool gestures onto texture-set UVs and the shared paint command boundary."""

from collections import defaultdict
from math import floor
from struct import unpack

from mathutils import Vector, geometry
from mathutils.bvhtree import BVHTree

from . import view3d_utils
from . import alloy_paint_studio as studio


class PaintProjection:
    def __init__(self, context, obj, entry):
        self.region = context.region
        self.view = context.region_data if context.area.type == 'VIEW_3D' else None
        self.matrix = obj.matrix_world.copy()
        self.inverse = self.matrix.inverted_safe()
        mesh = obj.data
        mesh.calc_loop_triangles()
        if not 1 <= len(mesh.loop_triangles) <= 262144:
            raise ValueError("Unsupported triangle count for paint projection")
        self.vertices = [vert.co.copy() for vert in mesh.vertices]
        self.tris = [tuple(tri.vertices) for tri in mesh.loop_triangles]
        uv = mesh.uv_layers[entry["uv"]].uv
        self.uvs = [tuple(tuple(uv[i].vector) for i in tri.loops) for tri in mesh.loop_triangles]
        self.bvh = None
        if self.view is not None:
            self.bvh = BVHTree.FromPolygons(self.vertices, self.tris, all_triangles=True)

    def uv(self, point):
        if self.view is None:
            return tuple(self.region.view2d.region_to_view(*map(round, point))), None
        origin = view3d_utils.region_2d_to_origin_3d(self.region, self.view, point)
        direction = view3d_utils.region_2d_to_vector_3d(self.region, self.view, point)
        hit, _, face, _ = self.bvh.ray_cast(self.inverse @ origin, self.inverse.to_3x3() @ direction)
        if hit is None:
            return None, None
        tri = self.tris[face]
        uv = geometry.barycentric_transform(
            hit, *(self.vertices[i] for i in tri), *(Vector((*uv, 0.0)) for uv in self.uvs[face]),
        )
        return (uv.x, uv.y), face

    def island(self, point):
        uv, face = self.uv(point)
        if uv is None:
            raise ValueError("No UV island under the pointer")
        if face is None:
            vector = Vector(uv)
            face = next((i for i, tri in enumerate(self.uvs)
                         if geometry.intersect_point_tri_2d(vector, *map(Vector, tri))), None)
        if face is None:
            raise ValueError("No UV island under the pointer")
        by_edge = defaultdict(list)
        face_edges = []
        for i, (verts, coords) in enumerate(zip(self.tris, self.uvs, strict=True)):
            ends = [(vertex, uv) for vertex, uv in zip(verts, coords, strict=True)]
            edges = [tuple(sorted((ends[j], ends[(j + 1) % 3]))) for j in range(3)]
            face_edges.append(edges)
            for key in edges:
                by_edge[key].append(i)
        seen = {face}
        pending = [face]
        while pending:
            for key in face_edges[pending.pop()]:
                for candidate in by_edge.pop(key, ()):
                    if candidate not in seen:
                        seen.add(candidate)
                        pending.append(candidate)
        return [self.uvs[i] for i in sorted(seen)]

    def contours(self, screen):
        if self.view is None:
            return [[self.uv(point)[0] for point in screen]]
        projected = [
            view3d_utils.location_3d_to_region_2d(self.region, self.view, self.matrix @ point)
            for point in self.vertices
        ]
        faces = []
        for face, triangle in enumerate(self.tris):
            a, b, c = (projected[i] for i in triangle)
            if a is None or b is None or c is None:
                continue
            center = (a + b + c) / 3
            if _inside(center, screen):
                _, visible = self.uv(center)
                if visible == face:
                    faces.append(self.uvs[face])
        if not faces:
            raise ValueError("No visible paint faces inside the selection")
        return faces


def _inside(point, poly):
    result = False
    for a, b in zip(poly, poly[1:] + poly[:1], strict=True):
        if (a[1] > point[1]) != (b[1] > point[1]):
            result ^= point[0] < a[0] + (b[0] - a[0]) * (point[1] - a[1]) / (b[1] - a[1])
    return result


def _linear_to_display(v):
    v = max(0.0, v)
    return min(1.0, v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)


def sample(context, entry, uv):
    import _alloy

    if uv is None:
        raise ValueError("No painted texel under the pointer")
    u, v = map(floor, uv)
    tile = 1001 + u + 10 * v
    if not 0 <= u < 10 or not 0 <= v < 100 or tile not in entry["tiles"]:
        raise ValueError("No authored UDIM under the pointer")
    channel = entry["channel"]
    image = entry["outputs"][studio.CHANNELS[channel]]
    size = entry["size"]
    xy = (min(size - 1, int((uv[0] - u) * size)), min(size - 1, int((uv[1] - v) * size)))
    r, g, b, _ = unpack("=4f", _alloy.paint_pixels(image, tile, (*xy, 1, 1)))
    paint = context.tool_settings.image_paint
    unified = paint.unified_paint_settings
    target = unified if unified.use_unified_color else paint.brush
    if target is None:
        raise ValueError("Select a paint brush to receive the sampled color")
    target.color = tuple(_linear_to_display(value) for value in (r, g, b)) if channel == 0 else (r, g, b)


def smooth(points):
    if len(points) <= 2:
        return points
    path = [points[0]]
    for i in range(len(points) - 1):
        p0, p1, p2, p3 = (points[min(len(points) - 1, max(0, j))] for j in range(i - 1, i + 3))
        for t in (0.25, 0.5, 0.75, 1.0):
            uv = tuple(
                (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 +
                 (-a + 3 * b - 3 * c + d) * t ** 3) * 0.5
                for a, b, c, d in zip(p0[:2], p1[:2], p2[:2], p3[:2], strict=True)
            )
            path.append((*uv, p1[2] + (p2[2] - p1[2]) * t))
    return path
