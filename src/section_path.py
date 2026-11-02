"""Exact nearest-segment corridor projection onto a finite XY section path.

The trajectory remains piecewise linear in measured XYZM. Clamp transitions,
equal-distance roots and corridor intersections partition each observed segment;
no sampling, trajectory reconstruction or geological extrapolation is used.
"""
import math


def _roots(a, b, c):
    tolerance = 1e-12 * max(abs(a), abs(b), abs(c), 1)
    if abs(a) <= tolerance:
        return [] if abs(b) <= tolerance else [-c / b]
    discriminant = b * b - 4 * a * c
    if discriminant < -1e-12 * max(b * b, abs(4 * a * c), 1):
        return []
    root = math.sqrt(max(0, discriminant))
    q = -0.5 * (b + math.copysign(root, b))
    return [-b / (2 * a)] if q == 0 else [q / a, c / q]


def _cuts(values):
    result = []
    for value in sorted(values):
        if not result or value - result[-1] > 1e-10:
            result.append(value)
    return result


def project_path_corridor(points, baseline, half_width):
    """Return nonoverlapping measured segments, station/elevation and offsets.

    Distance uses round endpoint caps. Station clamps to the finite baseline;
    endpoint-cap pieces include Euclidean ``distance`` as well as signed normal
    ``offset``. A nearest-segment tie chooses the earlier segment and marks the
    piece ``ambiguous``; section station can jump at such a bend, so the returned
    pieces must not be joined across different segment indexes.
    """
    if len(baseline) < 2 or any(len(p) != 2 or not all(math.isfinite(float(v)) for v in p) for p in baseline):
        raise ValueError('A finite XY baseline with at least two vertices is required')
    baseline = [tuple(map(float, p)) for p in baseline]
    if len(set(baseline)) != len(baseline):
        raise ValueError('Baseline vertices must be distinct')
    if len(points) < 2 or any(len(p) != 4 or not all(math.isfinite(float(v)) for v in p) for p in points):
        raise ValueError('At least two finite XYZM observations are required')
    points = [tuple(map(float, p)) for p in points]
    if any(a[3] >= b[3] for a, b in zip(points, points[1:])):
        raise ValueError('Measured depths must strictly increase')
    width = float(half_width)
    if not math.isfinite(width) or width <= 0:
        raise ValueError('Positive finite corridor half-width required')
    frames, station = [], 0.0
    for a, b in zip(baseline, baseline[1:]):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-6:
            raise ValueError('Baseline segments must be at least one micrometre long')
        frames.append((a, ((b[0] - a[0]) / length, (b[1] - a[1]) / length), length, station))
        station += length
    pieces = []
    for a, b in zip(points, points[1:]):
        delta = [b[j] - a[j] for j in range(4)]
        projections, clamps = [], [0.0, 1.0]
        for origin, u, length, cumulative in frames:
            r = [a[j] - origin[j] for j in (0, 1)]
            start = r[0] * u[0] + r[1] * u[1]
            rate = delta[0] * u[0] + delta[1] * u[1]
            projections.append((r, start, rate))
            if rate:
                clamps.extend(t for t in (-start / rate, (length - start) / rate) if 0 < t < 1)
        local = []
        clamps = _cuts(clamps)
        for lo, hi in zip(clamps, clamps[1:]):
            middle = (lo + hi) / 2
            functions = []
            for (origin, u, length, cumulative), (r, start, rate) in zip(frames, projections):
                projected = start + middle * rate
                mode = -1 if projected < 0 else 1 if projected > length else 0
                p0, pv = (0, 0) if mode == -1 else (length, 0) if mode == 1 else (start, rate)
                r0, r1 = [r[j] - p0 * u[j] for j in (0, 1)], [delta[j] - pv * u[j] for j in (0, 1)]
                functions.append((sum(v * v for v in r1), 2 * sum(x * y for x, y in zip(r0, r1)), sum(v * v for v in r0), p0, pv, mode))
            cuts = [lo, hi]
            for i, f in enumerate(functions):
                cuts.extend(t for t in _roots(f[0], f[1], f[2] - width * width) if lo < t < hi)
                for g in functions[:i]:
                    cuts.extend(t for t in _roots(f[0] - g[0], f[1] - g[1], f[2] - g[2]) if lo < t < hi)
            cuts = _cuts(cuts)
            for first, last in zip(cuts, cuts[1:]):
                t = (first + last) / 2
                distances = [max(0, (f[0] * t + f[1]) * t + f[2]) for f in functions]
                nearest = min(distances)
                if nearest > width * width + 1e-10 * max(1, width * width):
                    continue
                tied = [i for i, d in enumerate(distances) if abs(d - nearest) <= 1e-10 * max(1, nearest)]
                index = tied[0]
                f = functions[index]
                origin, u, length, cumulative = frames[index]
                r, start, rate = projections[index]
                world = [[a[j] + q * delta[j] for j in range(4)] for q in (first, last)]
                section = [[cumulative + f[3] + q * f[4], world[k][2]] for k, q in enumerate((first, last))]
                offsets = [(r[0] + q * delta[0]) * -u[1] + (r[1] + q * delta[1]) * u[0] for q in (first, last)]
                piece = {'world': world, 'section': section, 'offset': offsets, 'segment_index': index, 'ambiguous': len(tied) > 1}
                if f[5]:
                    piece['distance'] = [math.sqrt(max(0, (f[0] * q + f[1]) * q + f[2])) for q in (first, last)]
                key = (index, f[5], piece['ambiguous'])
                if local and local[-1][0] == key and abs(local[-1][2] - first) <= 1e-10:
                    previous = local[-1][1]
                    for name in ('world', 'section', 'offset', 'distance'):
                        if name in piece:
                            previous[name][1] = piece[name][1]
                    local[-1] = (key, previous, last)
                else:
                    local.append((key, piece, last))
        pieces.extend(piece for _, piece, _ in local)
    return pieces
