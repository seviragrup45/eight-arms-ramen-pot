#!/usr/bin/env python3
"""Procedural pure-stdlib 1024x1024 PNG generator: Eight Arms, One Ramen Pot."""

from __future__ import annotations

import math
import os
import random
import struct
import sys
import zlib

WIDTH = 1024
HEIGHT = 1024
DEFAULT_OUTPUT = "/output/entry.png"


def clamp01(v: float) -> float:
    if v < 0.0:
        return 0.0
    if v > 1.0:
        return 1.0
    return v


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_rgb(
    c1: tuple[float, float, float],
    c2: tuple[float, float, float],
    t: float,
) -> tuple[float, float, float]:
    return (
        c1[0] + (c2[0] - c1[0]) * t,
        c1[1] + (c2[1] - c1[1]) * t,
        c1[2] + (c2[2] - c1[2]) * t,
    )


def bezier_point(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    mt = 1.0 - t
    mt2 = mt * mt
    t2 = t * t
    return (
        mt2 * mt * p0[0] + 3.0 * mt2 * t * p1[0] + 3.0 * mt * t2 * p2[0] + t2 * t * p3[0],
        mt2 * mt * p0[1] + 3.0 * mt2 * t * p1[1] + 3.0 * mt * t2 * p2[1] + t2 * t * p3[1],
    )


def bezier_tangent(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    mt = 1.0 - t
    return (
        3.0 * mt * mt * (p1[0] - p0[0])
        + 6.0 * mt * t * (p2[0] - p1[0])
        + 3.0 * t * t * (p3[0] - p2[0]),
        3.0 * mt * mt * (p1[1] - p0[1])
        + 6.0 * mt * t * (p2[1] - p1[1])
        + 3.0 * t * t * (p3[1] - p2[1]),
    )


class Canvas:
    """Fast bounding-box RGB rasterizer backed by a flat bytearray."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT) -> None:
        self.w = width
        self.h = height
        self.buf = bytearray(width * height * 3)

    def _blend_px(self, idx: int, r: float, g: float, b: float, a: float) -> None:
        if a <= 0.002:
            return
        buf = self.buf
        if a >= 0.998:
            buf[idx] = 0 if r < 0 else (255 if r > 255 else int(r))
            buf[idx + 1] = 0 if g < 0 else (255 if g > 255 else int(g))
            buf[idx + 2] = 0 if b < 0 else (255 if b > 255 else int(b))
        else:
            inv = 1.0 - a
            nr = buf[idx] * inv + r * a
            ng = buf[idx + 1] * inv + g * a
            nb = buf[idx + 2] * inv + b * a
            buf[idx] = 0 if nr < 0 else (255 if nr > 255 else int(nr))
            buf[idx + 1] = 0 if ng < 0 else (255 if ng > 255 else int(ng))
            buf[idx + 2] = 0 if nb < 0 else (255 if nb > 255 else int(nb))

    def fill_vgrad(
        self,
        y0: int,
        y1: int,
        top_rgb: tuple[float, float, float],
        bot_rgb: tuple[float, float, float],
    ) -> None:
        w = self.w
        y0 = max(0, y0)
        y1 = min(self.h, y1)
        span = max(1, y1 - y0 - 1)
        buf = self.buf
        row_bytes = w * 3
        for y in range(y0, y1):
            t = (y - y0) / span
            r = int(lerp(top_rgb[0], bot_rgb[0], t))
            g = int(lerp(top_rgb[1], bot_rgb[1], t))
            b = int(lerp(top_rgb[2], bot_rgb[2], t))
            row = bytes((r, g, b)) * w
            start = y * row_bytes
            buf[start : start + row_bytes] = row

    def rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        color: tuple[float, float, float],
        alpha: float = 1.0,
        bottom_color: tuple[float, float, float] | None = None,
        radius: float = 0.0,
    ) -> None:
        w, h = self.w, self.h
        ix0 = max(0, int(math.floor(x0 - 1)))
        iy0 = max(0, int(math.floor(y0 - 1)))
        ix1 = min(w, int(math.ceil(x1 + 1)))
        iy1 = min(h, int(math.ceil(y1 + 1)))
        if ix0 >= ix1 or iy0 >= iy1:
            return
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        hw = max(0.5, 0.5 * (x1 - x0) - radius)
        hh = max(0.5, 0.5 * (y1 - y0) - radius)
        span_y = max(1.0, y1 - y0)
        buf = self.buf
        stride = w * 3
        r0, g0, b0 = color
        bc = bottom_color if bottom_color is not None else color
        r1, g1, b1 = bc
        sqrt = math.sqrt

        for y in range(iy0, iy1):
            py = y + 0.5
            ty = clamp01((py - y0) / span_y)
            cr = r0 + (r1 - r0) * ty
            cg = g0 + (g1 - g0) * ty
            cb = b0 + (b1 - b0) * ty
            dy = abs(py - cy) - hh
            ady = dy if dy > 0.0 else 0.0
            ady2 = ady * ady
            row_idx = y * stride
            if radius <= 0.0 and dy <= -1.0 and alpha >= 0.998:
                sx0 = max(ix0, int(math.ceil(x0)))
                sx1 = min(ix1, int(math.floor(x1)))
                if sx0 < sx1:
                    buf[row_idx + sx0 * 3 : row_idx + sx1 * 3] = (
                        bytes((int(cr), int(cg), int(cb))) * (sx1 - sx0)
                    )
                for x in range(ix0, sx0):
                    dx = abs(x + 0.5 - cx) - hw
                    cov = clamp01(0.5 - max(dx, dy))
                    if cov > 0.0:
                        self._blend_px(row_idx + x * 3, cr, cg, cb, cov * alpha)
                for x in range(sx1, ix1):
                    dx = abs(x + 0.5 - cx) - hw
                    cov = clamp01(0.5 - max(dx, dy))
                    if cov > 0.0:
                        self._blend_px(row_idx + x * 3, cr, cg, cb, cov * alpha)
                continue
            for x in range(ix0, ix1):
                dx = abs(x + 0.5 - cx) - hw
                if radius > 0.0:
                    adx = dx if dx > 0.0 else 0.0
                    dist = sqrt(adx * adx + ady2) + min(max(dx, dy), 0.0) - radius
                else:
                    dist = max(dx, dy)
                cov = 0.5 - dist
                if cov <= 0.0:
                    continue
                if cov > 1.0:
                    cov = 1.0
                idx = row_idx + x * 3
                a = cov * alpha
                if a >= 0.998:
                    buf[idx] = int(cr)
                    buf[idx + 1] = int(cg)
                    buf[idx + 2] = int(cb)
                else:
                    inv = 1.0 - a
                    buf[idx] = int(buf[idx] * inv + cr * a)
                    buf[idx + 1] = int(buf[idx + 1] * inv + cg * a)
                    buf[idx + 2] = int(buf[idx + 2] * inv + cb * a)

    def radial_glow(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        color: tuple[float, float, float],
        intensity: float = 0.5,
        falloff: float = 2.0,
        additive: bool = True,
    ) -> None:
        w, h = self.w, self.h
        ix0 = max(0, int(cx - rx))
        iy0 = max(0, int(cy - ry))
        ix1 = min(w, int(cx + rx + 1))
        iy1 = min(h, int(cy + ry + 1))
        if ix0 >= ix1 or iy0 >= iy1:
            return
        irx2 = 1.0 / max(1.0, rx * rx)
        iry2 = 1.0 / max(1.0, ry * ry)
        cr, cg, cb = color
        buf = self.buf
        stride = w * 3
        is_sq = abs(falloff - 2.0) < 0.05
        sqrt = math.sqrt
        for y in range(iy0, iy1):
            dy = y + 0.5 - cy
            dy2 = dy * dy * iry2
            if dy2 >= 1.0:
                continue
            row_idx = y * stride
            span_x = sqrt((1.0 - dy2) / irx2)
            sx0 = max(ix0, int(cx - span_x))
            sx1 = min(ix1, int(cx + span_x + 1))
            for x in range(sx0, sx1):
                dx = x + 0.5 - cx
                d2 = dx * dx * irx2 + dy2
                if d2 >= 1.0:
                    continue
                t = 1.0 - d2 if is_sq else (1.0 - sqrt(d2)) ** falloff
                a = t * intensity
                if a <= 0.002:
                    continue
                idx = row_idx + x * 3
                if additive:
                    nr = buf[idx] + cr * a
                    ng = buf[idx + 1] + cg * a
                    nb = buf[idx + 2] + cb * a
                    buf[idx] = 255 if nr > 255 else int(nr)
                    buf[idx + 1] = 255 if ng > 255 else int(ng)
                    buf[idx + 2] = 255 if nb > 255 else int(nb)
                else:
                    if a > 1.0:
                        a = 1.0
                    inv = 1.0 - a
                    buf[idx] = int(buf[idx] * inv + cr * a)
                    buf[idx + 1] = int(buf[idx + 1] * inv + cg * a)
                    buf[idx + 2] = int(buf[idx + 2] * inv + cb * a)

    def shadow_multiply(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        strength: float = 0.5,
        tint: tuple[float, float, float] = (24.0, 12.0, 14.0),
    ) -> None:
        self.radial_glow(cx, cy, rx, ry, tint, intensity=strength, falloff=1.65, additive=False)

    def ellipse(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        color: tuple[float, float, float],
        alpha: float = 1.0,
        angle: float = 0.0,
        highlight_color: tuple[float, float, float] | None = None,
        shadow_color: tuple[float, float, float] | None = None,
        light_dir: tuple[float, float] = (-0.55, -0.75),
        feather: float = 1.15,
    ) -> None:
        w, h = self.w, self.h
        ca = math.cos(-angle)
        sa = math.sin(-angle)
        pad = feather + 2.0
        ext_x = math.hypot(rx * math.cos(angle), ry * math.sin(angle)) + pad
        ext_y = math.hypot(rx * math.sin(angle), ry * math.cos(angle)) + pad
        ix0 = max(0, int(cx - ext_x))
        iy0 = max(0, int(cy - ext_y))
        ix1 = min(w, int(cx + ext_x + 1))
        iy1 = min(h, int(cy + ext_y + 1))
        if ix0 >= ix1 or iy0 >= iy1:
            return
        irx = 1.0 / max(0.5, rx)
        iry = 1.0 / max(0.5, ry)
        r_min = min(rx, ry)
        inv_f = r_min / max(0.5, feather)
        cr0, cg0, cb0 = color
        use_shade = highlight_color is not None or shadow_color is not None
        hc = highlight_color if highlight_color is not None else color
        sc = shadow_color if shadow_color is not None else color
        lx, ly = light_dir
        llen = math.hypot(lx, ly) or 1.0
        lx /= llen
        ly /= llen
        buf = self.buf
        stride = w * 3
        sqrt = math.sqrt

        for y in range(iy0, iy1):
            py = y + 0.5 - cy
            row_idx = y * stride
            for x in range(ix0, ix1):
                px = x + 0.5 - cx
                ux = (px * ca - py * sa) * irx
                uy = (px * sa + py * ca) * iry
                d2 = ux * ux + uy * uy
                if d2 > 1.25:
                    continue
                d = sqrt(d2)
                cov = (1.0 - d) * inv_f + 0.5
                if cov <= 0.0:
                    continue
                if cov > 1.0:
                    cov = 1.0
                if use_shade:
                    nl = ux * lx + uy * ly
                    if nl > 0.0:
                        t = clamp01(nl * 0.95)
                        cr = cr0 + (hc[0] - cr0) * t
                        cg = cg0 + (hc[1] - cg0) * t
                        cb = cb0 + (hc[2] - cb0) * t
                    else:
                        t = clamp01(-nl * 0.95)
                        cr = cr0 + (sc[0] - cr0) * t
                        cg = cg0 + (sc[1] - cg0) * t
                        cb = cb0 + (sc[2] - cb0) * t
                else:
                    cr, cg, cb = cr0, cg0, cb0
                idx = row_idx + x * 3
                a = cov * alpha
                if a >= 0.998:
                    buf[idx] = 0 if cr < 0 else (255 if cr > 255 else int(cr))
                    buf[idx + 1] = 0 if cg < 0 else (255 if cg > 255 else int(cg))
                    buf[idx + 2] = 0 if cb < 0 else (255 if cb > 255 else int(cb))
                else:
                    inv = 1.0 - a
                    nr = buf[idx] * inv + cr * a
                    ng = buf[idx + 1] * inv + cg * a
                    nb = buf[idx + 2] * inv + cb * a
                    buf[idx] = 0 if nr < 0 else (255 if nr > 255 else int(nr))
                    buf[idx + 1] = 0 if ng < 0 else (255 if ng > 255 else int(ng))
                    buf[idx + 2] = 0 if nb < 0 else (255 if nb > 255 else int(nb))

    def ellipse_ring(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        thickness: float,
        color: tuple[float, float, float],
        alpha: float = 1.0,
        angle: float = 0.0,
        y_start: float | None = None,
        y_end: float | None = None,
    ) -> None:
        w, h = self.w, self.h
        ca = math.cos(-angle)
        sa = math.sin(-angle)
        pad = thickness + 3.0
        ext_x = math.hypot(rx * math.cos(angle), ry * math.sin(angle)) + pad
        ext_y = math.hypot(rx * math.sin(angle), ry * math.cos(angle)) + pad
        ix0 = max(0, int(cx - ext_x))
        iy0 = max(0, int(cy - ext_y))
        ix1 = min(w, int(cx + ext_x + 1))
        iy1 = min(h, int(cy + ext_y + 1))
        if y_start is not None:
            iy0 = max(iy0, int(y_start))
        if y_end is not None:
            iy1 = min(iy1, int(y_end))
        if ix0 >= ix1 or iy0 >= iy1:
            return
        irx = 1.0 / max(0.5, rx)
        iry = 1.0 / max(0.5, ry)
        r_avg = 0.5 * (rx + ry)
        half_t = thickness * 0.5
        cr, cg, cb = color
        buf = self.buf
        stride = w * 3
        sqrt = math.sqrt
        for y in range(iy0, iy1):
            py = y + 0.5 - cy
            row_idx = y * stride
            for x in range(ix0, ix1):
                px = x + 0.5 - cx
                ux = (px * ca - py * sa) * irx
                uy = (px * sa + py * ca) * iry
                d = abs(sqrt(ux * ux + uy * uy) - 1.0) * r_avg
                if d > half_t + 1.1:
                    continue
                cov = clamp01(half_t + 0.65 - d)
                if cov <= 0.0:
                    continue
                idx = row_idx + x * 3
                a = cov * alpha
                inv = 1.0 - a
                buf[idx] = int(buf[idx] * inv + cr * a)
                buf[idx + 1] = int(buf[idx + 1] * inv + cg * a)
                buf[idx + 2] = int(buf[idx + 2] * inv + cb * a)

    def capsule(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        r0: float,
        r1: float | None = None,
        color: tuple[float, float, float] = (255.0, 255.0, 255.0),
        alpha: float = 1.0,
        feather: float = 1.15,
    ) -> None:
        if r1 is None:
            r1 = r0
        w, h = self.w, self.h
        pad = max(r0, r1) + feather + 1.5
        ix0 = max(0, int(min(x0, x1) - pad))
        iy0 = max(0, int(min(y0, y1) - pad))
        ix1 = min(w, int(max(x0, x1) + pad + 1))
        iy1 = min(h, int(max(y0, y1) + pad + 1))
        if ix0 >= ix1 or iy0 >= iy1:
            return
        dx = x1 - x0
        dy = y1 - y0
        l2 = dx * dx + dy * dy
        inv_l2 = 1.0 / l2 if l2 > 1e-6 else 0.0
        cr, cg, cb = color
        inv_f = 1.0 / max(0.5, feather)
        buf = self.buf
        stride = w * 3
        sqrt = math.sqrt
        for y in range(iy0, iy1):
            py = y + 0.5
            row_idx = y * stride
            py0 = py - y0
            for x in range(ix0, ix1):
                px = x + 0.5
                t = ((px - x0) * dx + py0 * dy) * inv_l2
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                cx = x0 + dx * t
                cy = y0 + dy * t
                r = r0 + (r1 - r0) * t
                dist = sqrt((px - cx) ** 2 + (py - cy) ** 2) - r
                cov = (0.5 - dist) * inv_f
                if cov <= 0.0:
                    continue
                if cov > 1.0:
                    cov = 1.0
                idx = row_idx + x * 3
                a = cov * alpha
                if a >= 0.998:
                    buf[idx] = int(cr)
                    buf[idx + 1] = int(cg)
                    buf[idx + 2] = int(cb)
                else:
                    inv = 1.0 - a
                    buf[idx] = int(buf[idx] * inv + cr * a)
                    buf[idx + 1] = int(buf[idx + 1] * inv + cg * a)
                    buf[idx + 2] = int(buf[idx + 2] * inv + cb * a)

    def polyline(
        self,
        pts: list[tuple[float, float]],
        radius: float,
        color: tuple[float, float, float],
        alpha: float = 1.0,
        radius_end: float | None = None,
    ) -> None:
        if len(pts) < 2:
            return
        n = len(pts) - 1
        r_end = radius if radius_end is None else radius_end
        for i in range(n):
            r0 = lerp(radius, r_end, i / n)
            r1 = lerp(radius, r_end, (i + 1) / n)
            self.capsule(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], r0, r1, color, alpha)

    def polygon(
        self,
        pts: list[tuple[float, float]],
        color: tuple[float, float, float],
        alpha: float = 1.0,
        bottom_color: tuple[float, float, float] | None = None,
    ) -> None:
        if len(pts) < 3:
            return
        min_y = max(0, int(math.floor(min(p[1] for p in pts))))
        max_y = min(self.h - 1, int(math.ceil(max(p[1] for p in pts))))
        span_y = max(1.0, max_y - min_y)
        r0, g0, b0 = color
        bc = bottom_color if bottom_color is not None else color
        r1, g1, b1 = bc
        w = self.w
        buf = self.buf
        stride = w * 3
        n = len(pts)
        sub_offsets = (0.25, 0.75)
        for y in range(min_y, max_y + 1):
            ty = clamp01((y + 0.5 - min_y) / span_y)
            cr = r0 + (r1 - r0) * ty
            cg = g0 + (g1 - g0) * ty
            cb = b0 + (b1 - b0) * ty
            row_idx = y * stride
            cov_row: dict[int, float] = {}
            for so in sub_offsets:
                sy = y + so
                xs: list[float] = []
                j = n - 1
                for i in range(n):
                    yi = pts[i][1]
                    yj = pts[j][1]
                    if (yi < sy <= yj) or (yj < sy <= yi):
                        xi = pts[i][0]
                        xj = pts[j][0]
                        xs.append(xi + (sy - yi) * (xj - xi) / (yj - yi))
                    j = i
                xs.sort()
                for k in range(0, len(xs) - 1, 2):
                    xa = max(0.0, xs[k])
                    xb = min(float(w), xs[k + 1])
                    if xb <= xa:
                        continue
                    ixa = int(xa)
                    ixb = int(xb)
                    if ixa == ixb:
                        cov_row[ixa] = cov_row.get(ixa, 0.0) + (xb - xa) * 0.5
                    else:
                        cov_row[ixa] = cov_row.get(ixa, 0.0) + (ixa + 1.0 - xa) * 0.5
                        if ixb < w:
                            cov_row[ixb] = cov_row.get(ixb, 0.0) + (xb - ixb) * 0.5
                        for mx in range(ixa + 1, ixb):
                            cov_row[mx] = cov_row.get(mx, 0.0) + 0.5
            for x, c in cov_row.items():
                a = c * alpha
                if a <= 0.004:
                    continue
                idx = row_idx + x * 3
                if a >= 0.998:
                    buf[idx] = int(cr)
                    buf[idx + 1] = int(cg)
                    buf[idx + 2] = int(cb)
                else:
                    inv = 1.0 - a
                    buf[idx] = int(buf[idx] * inv + cr * a)
                    buf[idx + 1] = int(buf[idx + 1] * inv + cg * a)
                    buf[idx + 2] = int(buf[idx + 2] * inv + cb * a)

    def bezier_tapered(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        p3: tuple[float, float],
        r_start: float,
        r_end: float,
        color: tuple[float, float, float],
        alpha: float = 1.0,
        steps: int = 44,
        offset_normal: float = 0.0,
        bulge: float = 0.0,
        t_min: float = 0.0,
        t_max: float = 1.0,
        feather: float = 1.15,
    ) -> None:
        prev = None
        prev_r = r_start
        for i in range(steps + 1):
            t = lerp(t_min, t_max, i / steps)
            px, py = bezier_point(p0, p1, p2, p3, t)
            tx, ty = bezier_tangent(p0, p1, p2, p3, t)
            tl = math.hypot(tx, ty) or 1.0
            nx, ny = -ty / tl, tx / tl
            r = lerp(r_start, r_end, t ** 0.88) + bulge * math.sin(math.pi * t)
            ox = px + nx * offset_normal * r
            oy = py + ny * offset_normal * r
            if prev is not None:
                self.capsule(prev[0], prev[1], ox, oy, prev_r, r, color, alpha, feather=feather)
            prev = (ox, oy)
            prev_r = r

    def vignette(self, strength: float = 0.50, warm_edge: tuple[float, float, float] = (14, 7, 10)) -> None:
        w, h = self.w, self.h
        cx = w * 0.5
        cy = h * 0.46
        inv_rx = 1.0 / (w * 0.60)
        inv_ry = 1.0 / (h * 0.60)
        er, eg, eb = warm_edge
        buf = self.buf
        stride = w * 3
        for y in range(h):
            dy = (y - cy) * inv_ry
            dy2 = dy * dy
            row_idx = y * stride
            for x in range(w):
                dx = (x - cx) * inv_rx
                d2 = dx * dx + dy2
                if d2 <= 0.40:
                    continue
                t = (d2 - 0.40) / 1.10
                if t > 1.0:
                    t = 1.0
                a = t * t * strength
                inv = 1.0 - a
                idx = row_idx + x * 3
                buf[idx] = int(buf[idx] * inv + er * a)
                buf[idx + 1] = int(buf[idx + 1] * inv + eg * a)
                buf[idx + 2] = int(buf[idx + 2] * inv + eb * a)


# ---------------------------------------------------------------------------
# Color Palette (Rich late-night ramen stall: warm gold/coral vs cool indigo)
# ---------------------------------------------------------------------------
BG_TOP = (16, 12, 22)
BG_BOT = (72, 34, 22)

OCTO_SHADOW = (106, 22, 30)
OCTO_DARK = (162, 38, 34)
OCTO_CORE = (228, 72, 42)
OCTO_LIGHT = (252, 134, 76)
OCTO_RIM = (255, 206, 126)
OCTO_BELLY = (248, 204, 158)
OCTO_BELLY_SHAD = (212, 154, 114)
OCTO_CUP_RIM = (255, 232, 198)
OCTO_CUP_INNER = (182, 82, 62)

BROTH_DEEP = (168, 78, 16)
BROTH_MID = (234, 146, 30)
BROTH_GLOW = (255, 218, 98)
NOODLE_SHADOW = (190, 130, 38)
NOODLE_BASE = (248, 206, 98)
NOODLE_HILITE = (255, 244, 186)

CREAM = (248, 238, 220)
CREAM_SHAD = (202, 184, 156)
LANTERN_GLOW = (255, 182, 76)
INDIGO = (24, 42, 76)
TEAL = (34, 108, 108)
SCALLION_DARK = (28, 114, 44)
SCALLION_BRIGHT = (114, 218, 82)


def draw_steam_wisp(
    c: Canvas,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    base_r: float = 24.0,
    peak_r: float = 50.0,
    color: tuple[float, float, float] = (255, 244, 222),
    alpha: float = 0.24,
    puffs: int = 16,
) -> None:
    """Lush, curling translucent steam plume with warm translucent core."""
    for i in range(puffs):
        t = i / max(1, puffs - 1)
        x, y = bezier_point(p0, p1, p2, p3, t)
        env = math.sin(math.pi * clamp01(t * 0.90 + 0.06))
        r = lerp(base_r, peak_r, env) * (0.86 + 0.24 * math.sin(i * 1.7))
        a = alpha * (0.35 + 0.85 * env) * (1.0 - 0.50 * t)
        c.radial_glow(x, y, r, r * 1.12, color, intensity=a, falloff=2.1, additive=False)


def draw_background(c: Canvas, rng: random.Random) -> None:
    # Deeper moody evening indigo-espresso upper wall warming toward counter
    c.fill_vgrad(0, 680, BG_TOP, BG_BOT)

    # Vertical cedar wall paneling slats with warm/cool variation
    for x in range(0, WIDTH, 64):
        shade = rng.uniform(-7, 7)
        c.rect(
            x + 2,
            88,
            x + 61,
            665,
            (max(8, 36 + shade), max(8, 22 + shade * 0.4), max(10, 26 + shade * 0.4)),
            bottom_color=(78 + shade, 38 + shade * 0.5, 22 + shade * 0.3),
            alpha=0.90,
        )
        c.rect(x, 88, x + 3, 665, (14, 9, 14), alpha=0.88)
        for _ in range(3):
            gx = x + rng.uniform(10, 52)
            c.capsule(
                gx, rng.uniform(96, 300), gx + rng.uniform(-2, 2), rng.uniform(350, 650),
                rng.uniform(0.9, 1.9), color=(112, 60, 32), alpha=0.11,
            )

    # Diagonal subtle volumetric lantern light cones warming the dark room
    c.polygon([(55, 210), (170, 210), (390, 690), (-40, 690)], (255, 168, 66), alpha=0.045)
    c.polygon([(850, 215), (968, 215), (1080, 690), (660, 690)], (255, 178, 72), alpha=0.048)

    # Warm ambient pool behind central octopus & steaming broth
    c.radial_glow(512, 525, 580, 360, (255, 142, 46), intensity=0.26, falloff=1.75)
    c.radial_glow(112, 190, 300, 270, (255, 138, 42), intensity=0.38, falloff=1.85)
    c.radial_glow(912, 190, 310, 275, (255, 162, 56), intensity=0.38, falloff=1.85)

    # Overhead dark timber rafters & warm cedar crossbeam
    c.rect(0, 0, WIDTH, 92, (18, 10, 14), bottom_color=(42, 22, 18))
    c.rect(0, 82, WIDTH, 108, (74, 38, 22), bottom_color=(36, 18, 14))
    c.rect(0, 82, WIDTH, 86, (168, 98, 46), alpha=0.52)

    # Corner indigo noren curtains (simple wave motif, NO text!)
    for (nx0, nx1) in ((0, 152), (872, 1024)):
        c.rect(nx0, 96, nx1, 206, (18, 30, 56), bottom_color=(32, 54, 92), alpha=0.94, radius=4)
        c.rect(nx0, 196, nx1, 204, CREAM_SHAD, alpha=0.52)
        mid = (nx0 + nx1) * 0.5
        c.ellipse_ring(mid - 34, 176, 28, 16, 3.0, (226, 210, 182), alpha=0.38, y_end=180)
        c.ellipse_ring(mid + 34, 176, 28, 16, 3.0, (226, 210, 182), alpha=0.38, y_end=180)

    # Layered back kitchen shelves packed with ceramic & spice props
    draw_back_shelf(c, 12, 434, 305, side="left")
    draw_back_shelf(c, 718, 434, 296, side="right")
    draw_back_shelf(c, 720, 336, 288, side="upper_right")


def draw_back_shelf(c: Canvas, x0: float, y: float, w: float, side: str) -> None:
    x1 = x0 + w
    c.rect(x0, y + 14, x1, y + 36, (14, 7, 10), alpha=0.54)
    c.polygon([(x0 + 24, y + 14), (x0 + 44, y + 14), (x0 + 24, y + 48)], (36, 18, 14), alpha=0.92)
    c.polygon([(x1 - 24, y + 14), (x1 - 44, y + 14), (x1 - 24, y + 48)], (36, 18, 14), alpha=0.92)
    c.rect(x0, y, x1, y + 16, (136, 74, 34), bottom_color=(62, 30, 16), radius=2)
    c.rect(x0 + 2, y, x1 - 2, y + 4, (218, 138, 66), alpha=0.58)

    if side == "left":
        for i in range(4):
            by = y - 14 - i * 16
            c.ellipse(x0 + 54, by + 6, 35, 11, (228, 214, 188), shadow_color=(142, 122, 98))
            c.ellipse(x0 + 54, by - 4, 33, 8, (42, 68, 108) if i % 2 else (182, 68, 42))
        c.rect(x0 + 108, y - 82, x0 + 146, y, (62, 40, 28), bottom_color=(32, 20, 14), radius=10)
        c.rect(x0 + 119, y - 102, x0 + 135, y - 78, (50, 32, 22), radius=3)
        c.rect(x0 + 110, y - 54, x0 + 144, y - 28, (228, 200, 150), alpha=0.88)
        c.ellipse(x0 + 127, y - 41, 6.5, 6.5, (194, 54, 36))
        c.capsule(x0 + 116, y - 76, x0 + 116, y - 10, 2.2, color=(255, 220, 160), alpha=0.25)
        c.rect(x0 + 164, y - 56, x0 + 202, y, (186, 60, 36), bottom_color=(108, 28, 16), radius=8)
        c.rect(x0 + 167, y - 64, x0 + 199, y - 54, (40, 28, 22), radius=3)
    elif side == "right":
        for i in range(3):
            by = y - 14 - i * 17
            c.ellipse(x0 + 228, by + 6, 38, 11, (226, 212, 186), shadow_color=(136, 118, 94))
            c.ellipse(x0 + 228, by - 4, 36, 8, TEAL if i % 2 else (198, 86, 40))
        c.ellipse(x0 + 146, y - 34, 33, 35, (92, 54, 34), highlight_color=(172, 110, 62), shadow_color=(32, 18, 12))
        c.rect(x0 + 124, y - 72, x0 + 168, y - 58, (60, 36, 24), radius=3)
        c.rect(x0 + 126, y - 74, x0 + 166, y - 68, (232, 200, 140), alpha=0.82)
        c.rect(x0 + 72, y - 58, x0 + 104, y, (168, 44, 32), bottom_color=(94, 22, 16), radius=8)
        c.rect(x0 + 74, y - 65, x0 + 102, y - 56, (224, 186, 120), radius=2)
    else:
        # Upper right bamboo strainer clearly visible to the right of hanging slips
        c.ellipse(x0 + 236, y - 40, 38, 38, (198, 154, 86), shadow_color=(112, 76, 36), highlight_color=(236, 198, 126))
        c.ellipse(x0 + 236, y - 40, 30, 30, (150, 110, 56))
        for k in range(-2, 3):
            c.capsule(x0 + 236 + k * 10, y - 64, x0 + 236 + k * 10, y - 16, 1.3, color=(108, 74, 34), alpha=0.58)
            c.capsule(x0 + 212, y - 40 + k * 10, x0 + 260, y - 40 + k * 10, 1.3, color=(108, 74, 34), alpha=0.58)
        for i, col in enumerate(((184, 58, 42), (48, 86, 114), (198, 142, 46))):
            tx = x0 + 48 + i * 44
            c.rect(tx, y - 46, tx + 34, y, col, bottom_color=(col[0] * 0.52, col[1] * 0.52, col[2] * 0.52), radius=5)
            c.rect(tx + 1, y - 51, tx + 33, y - 45, (226, 212, 188), radius=2)


def draw_lantern(
    c: Canvas,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    body_top: tuple[float, float, float],
    body_bot: tuple[float, float, float],
    glow_color: tuple[float, float, float],
    glow_power: float = 0.40,
) -> None:
    c.capsule(cx, 0, cx, cy - ry - 8, 2.2, color=(26, 16, 12), alpha=0.95)
    c.radial_glow(cx, cy, rx * 4.1, ry * 3.4, glow_color, intensity=glow_power, falloff=1.9)
    c.ellipse(cx, cy, rx, ry, body_top, highlight_color=(255, 244, 188), shadow_color=body_bot, light_dir=(0.0, 0.15))
    c.radial_glow(cx, cy + ry * 0.08, rx * 0.94, ry * 0.86, (255, 242, 174), intensity=0.46, falloff=1.8)
    for f in (-0.62, -0.32, 0.0, 0.32, 0.62):
        wy = cy + f * ry
        wr = rx * math.sqrt(max(0.05, 1.0 - f * f))
        c.capsule(cx - wr + 2, wy, cx + wr - 2, wy + 2, 1.6, color=(76, 36, 20), alpha=0.55)
    c.ellipse_ring(cx, cy, rx * 0.42, ry * 0.24, 2.4, (148, 42, 26), alpha=0.32)
    c.rect(cx - rx * 0.48, cy - ry - 11, cx + rx * 0.48, cy - ry + 6, (34, 18, 14), bottom_color=(18, 10, 10), radius=4)
    c.rect(cx - rx * 0.44, cy + ry - 6, cx + rx * 0.44, cy + ry + 11, (34, 18, 14), bottom_color=(18, 10, 10), radius=4)
    c.capsule(cx, cy + ry + 11, cx, cy + ry + 34, 2.4, color=(216, 156, 56), alpha=0.95)
    c.capsule(cx, cy + ry + 32, cx, cy + ry + 54, 4.6, 2.4, color=(202, 54, 34), alpha=0.95)


def draw_ticket_slip(
    c: Canvas,
    cx: float,
    cy: float,
    w: float,
    h: float,
    angle: float = 0.0,
) -> None:
    """Purely pictorial ramen order slip (bowl icon + egg dot + check bars, NO text)."""
    ca, sa = math.cos(angle), math.sin(angle)

    def rot(px: float, py: float) -> tuple[float, float]:
        return (cx + px * ca - py * sa, cy + px * sa + py * ca)

    hw, hh = w * 0.5, h * 0.5
    pts = [rot(-hw, -hh), rot(hw, -hh), rot(hw, hh), rot(-hw, hh)]
    c.polygon([(p[0] + 4, p[1] + 5) for p in pts], (18, 9, 12), alpha=0.40)
    c.polygon(pts, CREAM, bottom_color=(228, 212, 184))
    c.polygon([rot(-hw, -hh), rot(hw, -hh), rot(hw, -hh + 10), rot(-hw, -hh + 10)], (202, 56, 38), alpha=0.94)
    bx, by = rot(0, -hh + 28)
    c.ellipse(bx, by, w * 0.24, w * 0.12, (166, 52, 34), alpha=0.88)
    c.ellipse(bx, by - 3, w * 0.21, w * 0.07, (242, 174, 54), alpha=0.92)
    ex, ey = rot(-w * 0.22, hh * 0.15)
    c.ellipse(ex, ey, 5.2, 5.2, (238, 134, 34), alpha=0.92)
    for row_f in (0.14, 0.42, 0.68):
        lx0, ly0 = rot(-w * 0.04 if row_f < 0.2 else -w * 0.28, hh * row_f)
        lx1, ly1 = rot(w * 0.28, hh * row_f)
        c.capsule(lx0, ly0, lx1, ly1, 1.8, color=(88, 70, 58), alpha=0.68)


def draw_ticket_rail(c: Canvas) -> None:
    c.rect(706, 236, 1004, 250, (230, 182, 88), bottom_color=(120, 80, 32), radius=3)
    c.rect(708, 237, 1002, 240, (255, 236, 160), alpha=0.58)
    for sx in (728, 974):
        c.ellipse(sx, 243, 5, 5, (82, 54, 20))
    # Spaced cleanly so the ticket held by Arm 6 stands out clearly in the middle!
    draw_ticket_slip(c, 744, 288, 44, 66, angle=-0.06)
    draw_ticket_slip(c, 956, 288, 46, 68, angle=0.05)


def draw_arm_organic(
    c: Canvas,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    r_start: float,
    r_end: float,
    suction_side: float = 1.0,
    suction_count: int = 7,
    rim_side: float = -1.0,
    drop_shadow: bool = True,
    root_blend: bool = True,
) -> None:
    """Organic tapered octopus arm with fused root, soft belly shading & sculpted suction cups."""
    if drop_shadow:
        sp = lambda pt: (pt[0] + 6, pt[1] + 10)
        c.bezier_tapered(
            sp(p0), sp(p1), sp(p2), sp(p3), r_start * 0.96, r_end * 0.98,
            (20, 8, 12), alpha=0.30, steps=34, feather=2.0,
        )
    # Deep burgundy edge outline silhouette
    c.bezier_tapered(p0, p1, p2, p3, r_start, r_end, OCTO_DARK, steps=44, bulge=r_start * 0.08)
    # Core coral-vermilion mass fused softly over shoulder
    c.bezier_tapered(
        p0, p1, p2, p3, r_start * 0.84, r_end * 0.80, OCTO_CORE,
        steps=40, offset_normal=0.14 * rim_side, bulge=r_start * 0.06,
    )
    # Warm coral-orange top volume highlight
    c.bezier_tapered(
        p0, p1, p2, p3, r_start * 0.44, r_end * 0.40, OCTO_LIGHT,
        steps=36, offset_normal=0.36 * rim_side, feather=1.8,
    )
    # Crisp golden lantern/broth bounce rim light along outer edge
    c.bezier_tapered(
        p0, p1, p2, p3, r_start * 0.14, r_end * 0.16, OCTO_RIM,
        alpha=0.68, steps=34, offset_normal=0.66 * rim_side, feather=1.5,
    )
    # Soft pale cream underside strip (starts slightly past root so shoulder stays seamlessly coral!)
    c.bezier_tapered(
        p0, p1, p2, p3, r_start * 0.34, r_end * 0.28, OCTO_BELLY_SHAD,
        alpha=0.80, steps=36, offset_normal=0.50 * suction_side, t_min=0.16, t_max=0.95, feather=1.8,
    )
    c.bezier_tapered(
        p0, p1, p2, p3, r_start * 0.26, r_end * 0.22, OCTO_BELLY,
        alpha=0.92, steps=36, offset_normal=0.54 * suction_side, t_min=0.18, t_max=0.94, feather=1.6,
    )
    # Sculpted suction cups tucked organically along underside curve
    for i in range(suction_count):
        t = lerp(0.24, 0.91, i / max(1, suction_count - 1))
        px, py = bezier_point(p0, p1, p2, p3, t)
        tx, ty = bezier_tangent(p0, p1, p2, p3, t)
        tl = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / tl, tx / tl
        ang = math.atan2(ty, tx)
        r = lerp(r_start, r_end, t ** 0.88) + r_start * 0.08 * math.sin(math.pi * t)
        cx = px + nx * (0.64 * suction_side) * r
        cy = py + ny * (0.64 * suction_side) * r
        cr = max(3.6, r * 0.25)
        c.ellipse(cx, cy, cr * 1.12, cr * 0.82, OCTO_CUP_RIM, angle=ang, shadow_color=(192, 140, 108))
        c.ellipse(cx, cy, cr * 0.56, cr * 0.38, OCTO_CUP_INNER, angle=ang)
    # Soft coral bridge blend at root so arm grows naturally out of mantle (never detached!)
    if root_blend:
        c.radial_glow(p0[0], p0[1], r_start * 1.18, r_start * 1.05, OCTO_CORE, intensity=0.92, falloff=1.4, additive=False)


def draw_ramen_pot(c: Canvas, cx: float, cy: float) -> None:
    c.radial_glow(cx, cy + 94, 185, 62, (255, 118, 28), intensity=0.58, falloff=1.7)
    c.shadow_multiply(cx, cy + 90, 182, 38, strength=0.66)

    rx = 152.0
    c.ellipse_ring(cx - rx - 8, cy + 6, 22, 18, 10.0, (54, 46, 48))
    c.ellipse_ring(cx + rx + 8, cy + 6, 22, 18, 10.0, (54, 46, 48))

    c.ellipse(cx, cy + 80, rx - 8, 34, (32, 28, 30), shadow_color=(16, 12, 14))
    c.rect(cx - rx + 4, cy - 18, cx + rx - 4, cy + 82, (56, 50, 54), bottom_color=(22, 18, 22), radius=16)
    c.radial_glow(cx - 60, cy + 32, 68, 54, (255, 148, 56), intensity=0.30, falloff=1.9)
    c.radial_glow(cx + 68, cy + 28, 62, 48, (255, 174, 82), intensity=0.26, falloff=1.9)

    c.ellipse(cx, cy - 18, rx + 8, 40, (70, 62, 64), highlight_color=(128, 114, 108), shadow_color=(22, 18, 20))
    c.ellipse(cx, cy - 17, rx - 10, 31, BROTH_DEEP, highlight_color=BROTH_GLOW, light_dir=(0.0, -0.3))
    c.radial_glow(cx, cy - 18, rx - 12, 36, (255, 228, 120), intensity=0.52, falloff=1.6)
    for k in range(5):
        ox = (k - 2) * 34
        c.capsule(cx + ox - 18, cy - 18 + (k % 2) * 6, cx + ox + 18, cy - 14 - (k % 2) * 5, 5.2, color=NOODLE_BASE, alpha=0.58)
    for bx, by, br in (
        (-74, -22, 7.8), (-38, -8, 5.2), (22, -26, 8.8),
        (68, -10, 6.2), (98, -22, 4.6), (-105, -12, 5.2), (4, -6, 6.2),
    ):
        c.ellipse(cx + bx, cy + by, br, br * 0.56, (255, 234, 152), alpha=0.84)
        c.ellipse(cx + bx - br * 0.25, cy + by - br * 0.22, br * 0.34, br * 0.2, (255, 255, 240), alpha=0.95)
    c.radial_glow(cx, cy - 58, 220, 148, (255, 194, 74), intensity=0.26, falloff=1.9)


def draw_pot_lid(c: Canvas, cx: float, cy: float, angle: float = -0.36) -> None:
    c.ellipse(cx, cy + 12, 118, 34, (40, 30, 28), angle=angle, shadow_color=(16, 10, 12))
    c.ellipse(cx, cy + 2, 120, 35, (152, 94, 48), angle=angle, highlight_color=(230, 162, 92), shadow_color=(70, 36, 18))
    c.ellipse_ring(cx, cy + 4, 116, 33, 5.5, (50, 44, 46), angle=angle)
    ca, sa = math.cos(angle), math.sin(angle)
    for k in (-62, -20, 22, 64):
        sx = cx + k * ca - (-22) * sa
        sy = cy + 2 + k * sa + (-22) * ca
        ex = cx + k * ca - 22 * sa
        ey = cy + 2 + k * sa + 22 * ca
        c.capsule(sx, sy, ex, ey, 1.5, color=(80, 44, 22), alpha=0.52)
    kx, ky = cx + 22 * sa, cy + 2 - 22 * ca
    c.ellipse(kx, ky + 6, 24, 11, (52, 28, 16), angle=angle)
    c.capsule(kx, ky, kx, ky - 16, 12, 16, (170, 104, 52))
    c.ellipse(kx - 5, ky - 18, 22, 8, (202, 136, 74), angle=angle, highlight_color=(248, 202, 130))


def draw_noodle_waterfall(c: Canvas) -> None:
    """Lush cascading curtain of wavy golden ramen noodles rising high from the iron pot!"""
    c.radial_glow(296, 360, 96, 195, (255, 206, 86), intensity=0.30, falloff=1.9)
    rng = random.Random(42)
    for i in range(11):
        top_x = lerp(246, 356, i / 10.0)
        top_y = lerp(164, 184, i / 10.0)
        bot_x = lerp(230, 358, i / 10.0) + rng.uniform(-7, 7)
        bot_y = 588 + rng.uniform(-16, 8)
        pts: list[tuple[float, float]] = []
        segs = 24
        phase = i * 0.92
        amp = rng.uniform(7.5, 14.5)
        freq = rng.uniform(2.6, 3.6)
        for s in range(segs + 1):
            t = s / segs
            x = lerp(top_x, bot_x, t) + math.sin(t * math.pi * freq + phase) * amp * (0.35 + 0.65 * t)
            y = lerp(top_y, bot_y, t)
            pts.append((x, y))
        c.polyline(pts, 6.2, NOODLE_SHADOW, radius_end=5.0)
        c.polyline([(p[0] - 1.2, p[1] - 0.8) for p in pts], 4.6, NOODLE_BASE, radius_end=3.8)
        c.polyline([(p[0] - 2.2, p[1] - 1.5) for p in pts], 1.7, NOODLE_HILITE, alpha=0.84, radius_end=1.2)

    for dx, dy, dr in (
        (234, 265, 4.6), (366, 294, 4.2), (222, 360, 5.2),
        (374, 418, 4.2), (252, 472, 4.8), (358, 498, 4.0),
        (292, 224, 3.8), (326, 536, 5.0),
    ):
        c.ellipse(dx, dy, dr * 0.82, dr * 1.15, (255, 218, 98), alpha=0.92)
        c.ellipse(dx - dr * 0.25, dy - dr * 0.3, dr * 0.3, dr * 0.35, (255, 255, 234), alpha=0.95)


def draw_chopsticks_high(c: Canvas) -> None:
    c.capsule(216, 152, 408, 192, 5.0, 2.8, (226, 188, 120))
    c.capsule(224, 136, 412, 180, 4.8, 2.6, (206, 162, 92))
    c.capsule(228, 135, 386, 170, 1.6, color=(255, 240, 186), alpha=0.78)


def draw_ladle_handle_and_bowl(c: Canvas) -> None:
    c.capsule(108, 466, 238, 566, 6.8, 5.4, (164, 98, 44))
    c.capsule(110, 464, 236, 562, 2.3, color=(238, 182, 112), alpha=0.68)
    c.ellipse(246, 572, 35, 19, (190, 136, 46), angle=0.18, shadow_color=(96, 60, 16), highlight_color=(255, 226, 130))
    c.ellipse(246, 568, 29, 13, BROTH_GLOW, angle=0.18)
    c.bezier_tapered(
        (270, 574), (284, 580), (290, 598), (290, 612),
        6.8, 3.6, BROTH_MID, alpha=0.94, steps=18,
    )
    c.bezier_tapered(
        (269, 572), (282, 578), (288, 594), (288, 608),
        2.6, 1.6, (255, 246, 188), alpha=0.90, steps=16,
    )


def draw_octopus_torso_and_head(c: Canvas) -> None:
    """LARGE heroic central octopus chef mantle, headband (no Pokeball!), expressive face & brow."""
    cx, cy = 514.0, 292.0
    c.radial_glow(cx, cy + 48, 290, 265, (255, 158, 68), intensity=0.28, falloff=1.85)

    # Big rounded pear-bulbous mantle filling the center boldly
    c.ellipse(cx, cy + 16, 178, 198, OCTO_DARK, angle=-0.04, shadow_color=OCTO_SHADOW, light_dir=(-0.3, -0.7))
    c.ellipse(cx - 2, cy + 6, 166, 184, OCTO_CORE, angle=-0.04, highlight_color=OCTO_LIGHT, shadow_color=OCTO_DARK, light_dir=(-0.45, -0.65))
    # Warm bounce glow on cheeks from golden ramen broth right below
    c.radial_glow(cx - 86, cy + 150, 128, 96, (255, 190, 86), intensity=0.26, falloff=1.8)
    c.radial_glow(cx + 88, cy + 148, 128, 96, (255, 200, 96), intensity=0.28, falloff=1.8)
    # Glossy soft mantle highlights + subtle organic speckles
    c.ellipse(cx - 60, cy - 92, 56, 34, (255, 198, 158), alpha=0.52, angle=-0.40)
    c.ellipse(cx - 76, cy - 104, 24, 14, (255, 240, 222), alpha=0.64, angle=-0.40)
    for sx, sy, sr in (
        (-96, -34, 13), (-114, 6, 9), (90, -54, 14),
        (114, -14, 10), (46, -114, 11), (-24, -132, 9.5),
    ):
        c.ellipse(cx + sx, cy + sy, sr, sr * 0.78, (192, 50, 36), alpha=0.42)

    # Substantial fused lower body/shoulder skirt where ALL 8 arms grow organically!
    c.ellipse(cx, cy + 205, 156, 98, OCTO_DARK, shadow_color=OCTO_SHADOW, light_dir=(-0.2, -0.6))
    c.ellipse(cx, cy + 196, 146, 90, OCTO_CORE, shadow_color=OCTO_DARK, highlight_color=OCTO_LIGHT, light_dir=(-0.2, -0.6))

    # Crisp cream HACHIMAKI headband — fluttering tails off right-back
    c.bezier_tapered((660, 314), (728, 270), (770, 308), (812, 290), 20, 8, CREAM_SHAD, steps=28)
    c.bezier_tapered((658, 312), (724, 268), (766, 304), (806, 286), 16, 6, CREAM, steps=26)
    c.bezier_tapered((660, 328), (724, 358), (768, 346), (814, 378), 18, 7, CREAM_SHAD, steps=28)
    c.bezier_tapered((658, 326), (722, 354), (764, 342), (808, 374), 14, 5, CREAM, steps=26)

    # Main headband band curved cleanly across broad forehead
    c.bezier_tapered((344, 336), (442, 302), (584, 296), (674, 322), 29, 28, (160, 140, 120), steps=36)
    c.bezier_tapered((344, 331), (442, 297), (584, 291), (674, 317), 26, 25, CREAM, steps=36)
    c.bezier_tapered((346, 349), (442, 316), (584, 310), (672, 335), 4.5, 4.0, (204, 184, 158), alpha=0.72, steps=32)
    c.ellipse(670, 321, 21, 23, CREAM, shadow_color=CREAM_SHAD)
    c.ellipse_ring(670, 321, 14, 16, 2.6, (186, 166, 142), alpha=0.55)

    # Clean crimson-vermilion solid rising-sun disc emblem (NO horizontal line!)
    c.ellipse(cx - 2, 299, 17, 17, (214, 48, 34), highlight_color=(248, 92, 62), shadow_color=(158, 24, 20))
    c.ellipse(cx - 7, 293, 5.2, 3.8, (255, 192, 162), alpha=0.58)
    # Subtle flanking geometric gold-red dashes (pure ornament, zero letters!)
    c.capsule(cx - 34, 301, cx - 25, 301, 2.8, color=(214, 48, 34), alpha=0.88)
    c.capsule(cx + 21, 301, cx + 30, 301, 2.8, color=(214, 48, 34), alpha=0.88)

    # Warm rosy cheek blushes for personality
    c.radial_glow(412, 442, 34, 20, (255, 152, 134), intensity=0.40, falloff=1.8)
    c.radial_glow(614, 442, 34, 20, (255, 152, 134), intensity=0.40, falloff=1.8)

    # Expressive, laser-focused octopus chef eyes!
    for side, ex in ((-1, 448.0), (1, 578.0)):
        ey = 404.0
        c.ellipse(ex, ey + 4, 44, 42, (144, 32, 30), alpha=0.54)
        c.ellipse(ex, ey, 39, 38, (255, 248, 228), shadow_color=(212, 186, 148))
        c.ellipse(ex, ey + 2, 29, 29, (244, 180, 40), highlight_color=(255, 228, 122), shadow_color=(172, 92, 16))
        c.ellipse(ex + side * 1.0, ey + 3, 22, 10.5, (22, 16, 20))
        c.ellipse(ex - 11, ey - 11, 9.0, 6.8, (255, 255, 250))
        c.ellipse(ex + 13, ey + 11, 4.0, 3.4, (255, 252, 238), alpha=0.92)
        # Smooth curved determined upper brow lids (no boxy triangles!)
        if side == -1:
            c.capsule(ex - 36, ey - 22, ex + 34, ey - 4, 13.5, 10.5, OCTO_CORE)
            c.capsule(ex - 34, ey - 16, ex + 35, ey - 1, 5.2, 4.6, OCTO_SHADOW, alpha=0.92)
        else:
            c.capsule(ex - 34, ey - 4, ex + 36, ey - 22, 10.5, 13.5, OCTO_CORE)
            c.capsule(ex - 35, ey - 1, ex + 34, ey - 16, 4.6, 5.2, OCTO_SHADOW, alpha=0.92)
        c.ellipse_ring(ex, ey + 25, 29, 11, 4.0, (148, 34, 30), alpha=0.58, y_end=ey + 31)

    # Charming focused chef pout/pucker
    c.ellipse(cx, 464, 16, 12, (118, 24, 30))
    c.ellipse(cx, 468, 11, 6, (218, 78, 72), alpha=0.68)
    c.ellipse(cx - 2, 458, 21, 7, OCTO_LIGHT, alpha=0.45)

    # Glossy blue comedy sweat drop clearly visible beside headband & towel!
    sdx, sdy = 602.0, 244.0
    c.polygon([(sdx, sdy - 26), (sdx - 13, sdy + 2), (sdx + 13, sdy + 2)], (118, 206, 252))
    c.ellipse(sdx, sdy + 4, 13, 15, (88, 184, 246), highlight_color=(224, 248, 255), shadow_color=(36, 120, 198))
    c.ellipse(sdx - 4, sdy - 1, 4.2, 5.6, (255, 255, 255), alpha=0.96)


def draw_counter(c: Canvas, rng: random.Random) -> None:
    c.rect(0, 666, WIDTH, 684, (18, 8, 10), alpha=0.78)
    c.rect(0, 682, WIDTH, 948, (172, 100, 48), bottom_color=(108, 54, 24))
    # Subtle warm perspective plank seams radiating slightly outward
    for py in (730, 796, 870):
        c.rect(0, py, WIDTH, py + 3, (64, 30, 14), alpha=0.56)
        c.rect(0, py + 3, WIDTH, py + 6, (224, 152, 82), alpha=0.24)
    for _ in range(48):
        gy = rng.uniform(688, 942)
        gx0 = rng.uniform(-20, 820)
        gx1 = gx0 + rng.uniform(130, 340)
        c.capsule(
            gx0, gy, gx1, gy + rng.uniform(-4, 4), rng.uniform(0.9, 2.5),
            color=(74, 34, 16) if rng.random() < 0.6 else (224, 158, 86),
            alpha=rng.uniform(0.08, 0.20),
        )
    # Rich golden glow puddles reflected right on the varnished wood beneath bowls!
    c.radial_glow(518, 804, 355, 130, (255, 204, 96), intensity=0.30, falloff=1.9)
    c.radial_glow(148, 792, 215, 105, (255, 178, 76), intensity=0.22, falloff=1.9)
    c.radial_glow(878, 792, 215, 105, (255, 184, 84), intensity=0.22, falloff=1.9)

    c.rect(0, 944, WIDTH, 958, (218, 142, 72), bottom_color=(132, 68, 30))
    c.rect(0, 958, WIDTH, HEIGHT, (56, 26, 16), bottom_color=(26, 12, 10))


def draw_egg_half(
    c: Canvas,
    cx: float,
    cy: float,
    rx: float = 28.0,
    ry: float = 20.0,
    angle: float = -0.22,
) -> None:
    c.ellipse(cx + 2, cy + 4, rx * 1.03, ry * 1.03, (96, 48, 18), alpha=0.45, angle=angle)
    c.ellipse(cx, cy, rx, ry, (252, 242, 220), shadow_color=(212, 184, 144), angle=angle)
    yrx = rx * 0.56
    yry = ry * 0.62
    c.ellipse(cx, cy + 1, yrx, yry, (242, 136, 28), highlight_color=(255, 208, 74), shadow_color=(186, 68, 14), angle=angle)
    c.ellipse(cx - yrx * 0.3, cy - yry * 0.28, yrx * 0.3, yry * 0.24, (255, 250, 214), alpha=0.94, angle=angle)


def draw_scallion_ring(c: Canvas, cx: float, cy: float, r: float, angle: float = 0.0) -> None:
    c.ellipse(cx, cy, r, r * 0.68, SCALLION_DARK, angle=angle, highlight_color=SCALLION_BRIGHT)
    c.ellipse(cx, cy, r * 0.48, r * 0.32, (228, 248, 202), angle=angle)


def draw_ramen_bowl(
    c: Canvas,
    cx: float,
    cy: float,
    scale: float = 1.0,
    exterior_top: tuple[float, float, float] = (188, 42, 30),
    exterior_bot: tuple[float, float, float] = (54, 14, 16),
    rim_accent: tuple[float, float, float] = (244, 192, 82),
    include_egg: bool = True,
    hero: bool = False,
    variant: int = 0,
) -> None:
    rx = 148.0 * scale
    ry = 58.0 * scale
    bh = 106.0 * scale

    if hero:
        # Dark lacquered wooden serving coaster mat grounded cleanly on the counter top!
        c.shadow_multiply(cx, cy + bh * 0.78, rx * 1.18, 34.0 * scale, strength=0.62)
        c.ellipse(cx, cy + bh * 0.74, rx * 1.10, 30.0 * scale, (44, 24, 18), highlight_color=(86, 48, 30), shadow_color=(18, 10, 10))
        c.ellipse_ring(cx, cy + bh * 0.74, rx * 1.04, 26.0 * scale, 2.2, (148, 92, 42), alpha=0.52)
    else:
        c.shadow_multiply(cx, cy + bh * 0.88, rx * 1.05, 34.0 * scale, strength=0.64)

    c.ellipse(cx, cy + bh * 0.86, rx * 0.48, 16.0 * scale, exterior_bot, shadow_color=(16, 8, 10))
    for i in range(14):
        t = i / 13.0
        cur_y = lerp(cy + bh * 0.82, cy + 4.0 * scale, t)
        cur_rx = lerp(rx * 0.50, rx, t ** 0.56)
        cur_ry = lerp(18.0 * scale, ry, t)
        col = lerp_rgb(exterior_bot, exterior_top, t ** 0.85)
        c.ellipse(cx, cur_y, cur_rx, cur_ry, col)
    c.ellipse(cx - rx * 0.56, cy + bh * 0.34, rx * 0.16, bh * 0.24, (255, 224, 196), alpha=0.24, angle=-0.32)
    c.ellipse_ring(cx, cy + 16.0 * scale, rx * 0.96, ry * 0.92, 4.4 * scale, rim_accent, alpha=0.76, y_start=cy + 14.0 * scale)

    c.ellipse(cx, cy, rx, ry, exterior_top, highlight_color=rim_accent, shadow_color=exterior_bot, light_dir=(-0.2, -0.8))
    c.ellipse(cx, cy + 2.0 * scale, rx * 0.91, ry * 0.85, (38, 18, 14))

    c.ellipse(cx, cy + 5.0 * scale, rx * 0.87, ry * 0.78, BROTH_DEEP, highlight_color=BROTH_GLOW, light_dir=(0.0, -0.35))
    c.radial_glow(cx, cy + 4.0 * scale, rx * 0.84, ry * 0.74, (255, 228, 112), intensity=0.48, falloff=1.7)

    # Nori sheets varied by bowl
    nori_set = (
        [(-rx * 0.52, -32.0 * scale, 34.0 * scale, 48.0 * scale, -0.26), (-rx * 0.24, -40.0 * scale, 30.0 * scale, 44.0 * scale, -0.09)]
        if variant != 2 else
        [(rx * 0.44, -32.0 * scale, 32.0 * scale, 46.0 * scale, 0.22), (rx * 0.18, -38.0 * scale, 28.0 * scale, 42.0 * scale, 0.08)]
    )
    for nx, ny, nw, nh, ang in nori_set:
        ca, sa = math.cos(ang), math.sin(ang)

        def npt(px: float, py: float) -> tuple[float, float]:
            return (cx + nx + px * ca - py * sa, cy + ny + px * sa + py * ca)

        c.polygon([npt(-nw * 0.5, -nh * 0.5), npt(nw * 0.5, -nh * 0.5), npt(nw * 0.5, nh * 0.5), npt(-nw * 0.5, nh * 0.5)], (24, 52, 32), bottom_color=(14, 30, 18))

    # Golden wavy noodles
    for j in range(5):
        oy = (-14.0 + j * 8.0) * scale
        ox = (-12.0 + (j % 2) * 14.0) * scale
        pts = [
            (cx + ox - 58 * scale, cy + oy + 4 * scale),
            (cx + ox - 20 * scale, cy + oy - 12 * scale),
            (cx + ox + 16 * scale, cy + oy + 8 * scale),
            (cx + ox + 52 * scale, cy + oy - 6 * scale),
        ]
        c.polyline(pts, 7.2 * scale, NOODLE_SHADOW)
        c.polyline([(p[0], p[1] - 1.5 * scale) for p in pts], 5.2 * scale, NOODLE_BASE)
        c.polyline([(p[0], p[1] - 3.0 * scale) for p in pts], 1.8 * scale, NOODLE_HILITE, alpha=0.80)

    # Seared chashu pork slices (varied positions!)
    if variant == 2:
        chashu = [(-rx * 0.34, -4.0 * scale, 34.0 * scale, 21.0 * scale, -0.22), (-rx * 0.14, 14.0 * scale, 30.0 * scale, 18.0 * scale, 0.18)]
    else:
        chashu = [(-rx * 0.36, 4.0 * scale, 36.0 * scale, 22.0 * scale, -0.18), (-rx * 0.06, -10.0 * scale, 32.0 * scale, 19.0 * scale, 0.12)]
    for px, py, prx, pry, ang in chashu:
        c.ellipse(cx + px, cy + py, prx, pry, (132, 68, 38), angle=ang, shadow_color=(72, 30, 18))
        c.ellipse(cx + px, cy + py, prx * 0.80, pry * 0.76, (218, 174, 134), angle=ang)
        c.ellipse(cx + px, cy + py + 2 * scale, prx * 0.56, pry * 0.52, (168, 92, 66), angle=ang)

    # Narutomaki fishcake
    nmx = cx + (rx * 0.24 if variant != 2 else -rx * 0.02)
    nmy = cy + (-10.0 * scale if variant != 2 else -14.0 * scale)
    c.ellipse(nmx, nmy, 24.0 * scale, 16.0 * scale, (250, 244, 232), shadow_color=(214, 198, 178))
    c.ellipse_ring(nmx, nmy, 12.0 * scale, 8.0 * scale, 4.2 * scale, (238, 108, 136))
    c.ellipse(nmx, nmy, 4.5 * scale, 3.0 * scale, (238, 108, 136))

    # For hero bowl, leave right spot OPEN so Arm 8 lowering the egg IS the unmistakable punchline!
    if include_egg:
        ex_off = rx * 0.36 if variant != 2 else -rx * 0.38
        ey_off = 16.0 * scale if variant != 2 else 18.0 * scale
        draw_egg_half(c, cx + ex_off, cy + ey_off, 24.0 * scale, 16.0 * scale, angle=0.22 if variant != 2 else -0.24)
    else:
        # Subtle glowing broth ring where the hero egg is about to land!
        c.ellipse_ring(cx + rx * 0.32, cy + 12.0 * scale, 28.0 * scale, 16.0 * scale, 2.4 * scale, (255, 244, 184), alpha=0.58)

    # Scallion rings
    for sx, sy, sr, ang in (
        (-rx * 0.10, 18.0 * scale, 9.0 * scale, 0.2),
        (-rx * 0.32, 24.0 * scale, 8.2 * scale, -0.3),
        (rx * 0.08, 22.0 * scale, 8.8 * scale, 0.4),
        (rx * 0.50, -2.0 * scale, 7.6 * scale, -0.2),
    ):
        draw_scallion_ring(c, cx + sx, cy + sy, sr, angle=ang)

    for dx, dy, dr in ((-56, 20, 4.5), (18, 28, 5.2), (68, 18, 4.0), (-20, -18, 3.6)):
        c.ellipse(cx + dx * scale, cy + dy * scale, dr * scale, dr * 0.62 * scale, (255, 242, 174), alpha=0.84)

    if hero:
        c.capsule(cx - rx * 0.80, cy - 28 * scale, cx - rx * 0.58, cy + 12 * scale, 5.6 * scale, 7.6 * scale, CREAM)
        c.ellipse(cx - rx * 0.54, cy + 16 * scale, 22 * scale, 11 * scale, CREAM, shadow_color=CREAM_SHAD, angle=0.32)

    c.radial_glow(cx, cy - 28 * scale, rx * 1.18, 82 * scale, (255, 200, 86), intensity=0.25 if hero else 0.16, falloff=1.9)


def draw_counter_props(c: Canvas) -> None:
    # Energetic motion arcs behind sliding left bowl
    for dx, dy, ln in ((16, 804, 34), (10, 824, 42)):
        c.capsule(dx, dy, dx + ln, dy, 2.4, color=(255, 238, 194), alpha=0.62)

    # Soy sauce bottle & small red chili oil flask flanking hero bowl
    c.shadow_multiply(314, 920, 42, 12, strength=0.50)
    c.rect(288, 864, 322, 920, (56, 28, 20), bottom_color=(26, 12, 10), radius=8)
    c.rect(298, 846, 312, 868, (42, 22, 16), radius=3)
    c.rect(295, 840, 315, 848, (198, 48, 34), radius=3)
    c.capsule(295, 868, 295, 908, 1.8, color=(255, 220, 160), alpha=0.32)

    c.shadow_multiply(736, 922, 36, 11, strength=0.50)
    c.ellipse(732, 894, 22, 26, (180, 44, 28), highlight_color=(248, 116, 62), shadow_color=(86, 18, 14))
    c.rect(722, 858, 742, 874, (46, 30, 22), radius=3)
    c.ellipse(732, 892, 8, 8, (255, 222, 138), alpha=0.45)

    # Small wooden bamboo chopstick stand tucked near far-right corner
    c.rect(942, 896, 996, 924, (132, 76, 38), bottom_color=(68, 36, 18), radius=4)
    c.capsule(954, 898, 948, 846, 3.0, 2.2, (220, 180, 112))
    c.capsule(966, 898, 964, 842, 3.0, 2.2, (206, 164, 98))
    c.capsule(980, 898, 986, 848, 3.0, 2.2, (228, 190, 122))


def draw_folded_towel(c: Canvas, cx: float, cy: float, angle: float = 0.24) -> None:
    """Soft rounded folded chef cloth towel with gentle creases & indigo stripe."""
    ca, sa = math.cos(angle), math.sin(angle)

    def rpt(px: float, py: float) -> tuple[float, float]:
        return (cx + px * ca - py * sa, cy + px * sa + py * ca)

    # Shadow back layer
    c.ellipse(cx + 3, cy + 8, 31, 20, CREAM_SHAD, angle=angle, shadow_color=(168, 150, 126))
    # Fluffy folded top puff
    c.ellipse(cx, cy - 2, 32, 19, CREAM, angle=angle, shadow_color=(214, 198, 174), highlight_color=(255, 252, 244))
    # Soft crease line & crisp indigo stripe
    c.capsule(*rpt(-28, 4), *rpt(28, 4), 2.8, color=(188, 170, 146), alpha=0.62)
    c.capsule(*rpt(-28, -5), *rpt(28, -5), 3.8, color=INDIGO, alpha=0.90)


def render_scene() -> Canvas:
    rng = random.Random(20261226)
    c = Canvas(WIDTH, HEIGHT)

    # 1. Deep cozy wood kitchen interior with volumetric lantern shafts & shelves
    draw_background(c, rng)

    # 2. Glowing chochin hanging paper lanterns (NO text)
    draw_lantern(c, 110, 178, 56, 74, (255, 168, 70), (186, 54, 24), LANTERN_GLOW, glow_power=0.40)
    draw_lantern(c, 260, 96, 34, 44, (255, 200, 96), (206, 92, 30), (255, 208, 110), glow_power=0.30)
    draw_lantern(c, 916, 182, 58, 76, (255, 194, 80), (198, 66, 26), LANTERN_GLOW, glow_power=0.42)
    draw_lantern(c, 774, 92, 34, 44, (255, 174, 78), (190, 58, 26), (255, 192, 92), glow_power=0.28)

    # 3. Overhead brass ticket rail (spaced pictorial slips — NO text!)
    draw_ticket_rail(c)

    # 4. Background billowing steam rising from pot behind noodles
    draw_steam_wisp(c, (226, 560), (176, 430), (230, 300), (168, 170), base_r=30, peak_r=60, alpha=0.24)
    draw_steam_wisp(c, (318, 570), (350, 415), (288, 275), (334, 120), base_r=28, peak_r=54, alpha=0.20)

    # 5. Upper back arms (Arms 1, 2, 6)
    # Arm 1: Upper-Left — HOISTING POT LID
    draw_arm_organic(
        c, (424, 492), (282, 432), (188, 384), (156, 306),
        r_start=45, r_end=21, suction_side=1.0, suction_count=7, rim_side=-1.0, root_blend=False,
    )
    draw_pot_lid(c, 152, 290, angle=-0.36)

    # Cascading golden noodle waterfall falls behind Arm 2 so Arm 2 stays 100% VISIBLE holding the chopsticks!
    draw_noodle_waterfall(c)

    # Arm 2: Top-Left-Center — HIGH NOODLE LIFT (clearly curving UP in front of noodles!)
    draw_arm_organic(
        c, (434, 476), (382, 355), (344, 248), (336, 176),
        r_start=40, r_end=19, suction_side=-1.0, suction_count=6, rim_side=1.0, root_blend=False,
    )
    draw_chopsticks_high(c)
    # Cute curled arm tip wrapping over the chopstick shaft
    c.ellipse(336, 172, 18, 14, OCTO_CORE, highlight_color=OCTO_LIGHT, shadow_color=OCTO_DARK)

    # Arm 6: Far-Upper-Right — CHECKING/CLIPPING PICTORIAL TICKET (clearly centered between rail slips!)
    draw_arm_organic(
        c, (606, 512), (736, 456), (830, 398), (850, 316),
        r_start=43, r_end=20, suction_side=1.0, suction_count=7, rim_side=-1.0, root_blend=False,
    )
    draw_ticket_slip(c, 852, 294, 58, 84, angle=0.12)
    c.ellipse(846, 318, 15, 11, OCTO_CORE, highlight_color=OCTO_LIGHT, shadow_color=OCTO_DARK)

    # 6. LARGE CENTRAL OCTOPUS CHEF BODY & FACE (fuses shoulder skirt seamlessly!)
    draw_octopus_torso_and_head(c)

    # Arm 5: Upper-Right — DABBING SWEAT DROP WITH SOFT FOLDED TOWEL
    draw_arm_organic(
        c, (606, 488), (696, 444), (722, 316), (656, 250),
        r_start=41, r_end=20, suction_side=-1.0, suction_count=6, rim_side=1.0, root_blend=False,
    )
    draw_folded_towel(c, 646, 246, angle=0.22)

    # 7. Warm varnished cedar counter
    draw_counter(c, rng)

    # 8. Big heavy iron ramen pot behind counter center-left
    draw_ramen_pot(c, 276, 608)

    # Arm 3: Mid-Left — LADLING GLOWING BROTH (hand wraps cleanly over ladle handle!)
    draw_ladle_handle_and_bowl(c)
    draw_arm_organic(
        c, (434, 526), (316, 558), (226, 502), (168, 506),
        r_start=44, r_end=21, suction_side=1.0, suction_count=6, rim_side=-1.0, root_blend=False,
    )
    # Arm tip curled neatly over ladle handle
    c.ellipse(168, 508, 18, 15, OCTO_CORE, highlight_color=OCTO_LIGHT, shadow_color=OCTO_DARK)

    # Arm 7: Mid-Right — SCATTERING BRIGHT EMERALD SCALLIONS
    draw_arm_organic(
        c, (602, 540), (736, 508), (836, 508), (872, 578),
        r_start=44, r_end=20, suction_side=1.0, suction_count=7, rim_side=-1.0, root_blend=False,
    )
    for sx, sy, sr, ang in (
        (858, 604, 11.0, 0.35), (882, 628, 10.2, -0.45), (846, 650, 11.4, 0.15),
        (892, 672, 9.8, 0.52), (860, 698, 11.0, -0.25), (874, 726, 10.2, 0.42),
        (842, 748, 9.8, -0.35),
    ):
        draw_scallion_ring(c, sx, sy, sr, angle=ang)

    # 9. Three steaming ceramic ramen bowls (varied toppings, HUGE foreground centerpiece!)
    draw_ramen_bowl(
        c, 146, 792, scale=0.88,
        exterior_top=(38, 82, 132), exterior_bot=(16, 30, 56), rim_accent=(234, 214, 178),
        include_egg=True, variant=0,
    )
    draw_ramen_bowl(
        c, 876, 794, scale=0.89,
        exterior_top=(42, 120, 116), exterior_bot=(16, 48, 48), rim_accent=(236, 218, 182),
        include_egg=True, variant=2,
    )
    # Center HERO bowl leaves egg spot open for Arm 8's glossy ajitsuke tamago!
    draw_ramen_bowl(
        c, 518, 814, scale=1.22,
        exterior_top=(192, 42, 30), exterior_bot=(56, 12, 16), rim_accent=(248, 196, 84),
        include_egg=False, hero=True, variant=1,
    )

    draw_counter_props(c)

    # 10. Foreground hero arms (Arms 4 & 8 — fused seamlessly via central torso mantle bridge!)
    # Arm 4: Lower-Left — SERVING/SLIDING BOWL
    draw_arm_organic(
        c, (448, 562), (348, 666), (242, 738), (190, 756),
        r_start=45, r_end=22, suction_side=1.0, suction_count=7, rim_side=-1.0, root_blend=False,
    )

    # Arm 8: Lower-Right — LOWERING GLOSSY SOFT-BOILED EGG into the open spot in hero bowl!
    draw_arm_organic(
        c, (582, 560), (664, 636), (656, 708), (586, 750),
        r_start=44, r_end=21, suction_side=-1.0, suction_count=7, rim_side=1.0, root_blend=False,
    )
    # Soft coral mantle bridge smoothly fusing ALL foreground arm roots into one continuous body!
    c.radial_glow(514, 536, 148, 84, OCTO_CORE, intensity=0.92, falloff=1.35, additive=False)
    c.radial_glow(514, 548, 118, 64, OCTO_DARK, intensity=0.22, falloff=1.6, additive=False)
    c.ellipse(514, 464, 16, 12, (118, 24, 30))
    c.ellipse(514, 468, 11, 6, (218, 78, 72), alpha=0.68)
    c.ellipse(512, 458, 21, 7, OCTO_LIGHT, alpha=0.45)

    draw_egg_half(c, 576, 760, rx=34.0, ry=24.0, angle=-0.20)
    # Tiny glowing drop shadow right beneath lowered egg hovering above golden broth
    c.radial_glow(576, 818, 36, 12, (255, 244, 188), intensity=0.28, falloff=1.8)

    # 11. Lush curling foreground translucent steam wisps rising up into lantern glow
    draw_steam_wisp(c, (458, 782), (402, 682), (484, 610), (442, 518), base_r=24, peak_r=46, alpha=0.24)
    draw_steam_wisp(c, (552, 760), (618, 678), (576, 598), (618, 512), base_r=20, peak_r=40, alpha=0.19)
    draw_steam_wisp(c, (124, 748), (88, 648), (140, 568), (112, 478), base_r=22, peak_r=42, alpha=0.22)
    draw_steam_wisp(c, (884, 750), (932, 646), (884, 554), (924, 456), base_r=24, peak_r=44, alpha=0.21)

    # 12. Warm floating embers/bokeh specks near lanterns & steam
    for bx, by, br, ba in (
        (188, 224, 8, 0.36), (242, 166, 5, 0.30), (748, 174, 7, 0.34),
        (828, 212, 6, 0.30), (392, 146, 5, 0.28), (696, 134, 6, 0.32),
        (458, 622, 7, 0.26), (582, 648, 6, 0.24),
    ):
        c.radial_glow(bx, by, br * 2.2, br * 2.2, (255, 228, 152), intensity=ba, falloff=1.9)

    # 13. Subtle cinematic vignette framing octopus & glowing broth
    c.vignette(strength=0.46, warm_edge=(14, 7, 10))
    return c


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def write_png(path: str, canvas: Canvas) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    w, h = canvas.w, canvas.h
    stride = w * 3
    buf = canvas.buf
    raw = bytearray()
    prev_row = bytes(stride)

    for y in range(h):
        row = buf[y * stride : (y + 1) * stride]
        sub = bytearray(stride)
        sub[0] = row[0]
        sub[1] = row[1]
        sub[2] = row[2]
        for i in range(3, stride):
            sub[i] = (row[i] - row[i - 3]) & 0xFF
        up = bytearray(stride)
        for i in range(stride):
            up[i] = (row[i] - prev_row[i]) & 0xFF

        s_sub = sum(b if b < 128 else 256 - b for b in sub[::6])
        s_up = sum(b if b < 128 else 256 - b for b in up[::6])
        if s_sub <= s_up:
            raw.append(1)
            raw.extend(sub)
        else:
            raw.append(2)
            raw.extend(up)
        prev_row = row

    compressed = zlib.compress(bytes(raw), level=9)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png.extend(_png_chunk(b"IHDR", ihdr))
    png.extend(_png_chunk(b"IDAT", compressed))
    png.extend(_png_chunk(b"IEND", b""))

    with open(path, "wb") as f:
        f.write(png)


def main() -> None:
    out_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUTPUT
    canvas = render_scene()
    write_png(out_path, canvas)


if __name__ == "__main__":
    main()
