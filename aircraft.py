import math


def curve(a, b, c, n=18):
    pts = []
    for i in range(1, n + 1):
        t = i / n
        x = (1 - t) ** 2 * a[0] + 2 * (1 - t) * t * b[0] + t * t * c[0]
        y = (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * b[1] + t * t * c[1]
        pts.append((x, y))
    return pts


def path(state, lane):
    x = 340 if lane == 1 else 660
    if state == "landing":
        return [(1070, 430), (140, 430)]
    if state == "taxi_in":
        pts = [(140, 430)]
        pts += curve(pts[-1], (70, 380), (150, 315))
        pts += curve(pts[-1], (185, 280), (240, 280))
        pts += [(x - 35, 280)]
        pts += curve(pts[-1], (x, 280), (x, 240))
        return pts + [(x, 110)]
    if state == "taxi_out":
        pts = [(x, 110), (x, 240)]
        pts += curve(pts[-1], (x, 280), (x + 35, 280))
        pts += [(820, 280)]
        pts += curve(pts[-1], (915, 280), (930, 380))
        pts += curve(pts[-1], (945, 425), (965, 430))
        return pts
    if state == "takeoff":
        return [(965, 430), (-80, 430)]
    return [(x, 110)]


def position(state, lane, progress):
    pts = path(state, lane)
    if len(pts) == 1:
        return pts[0][0], pts[0][1], -90
    lengths = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(lengths)
    left = max(0, min(1, progress)) * total
    for i, d in enumerate(lengths):
        if left <= d or i == len(lengths) - 1:
            t = left / d if d else 0
            a, b = pts[i], pts[i + 1]
            angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            if state == "taxi_out" and i == 0:
                angle = -90
            elif state == "taxi_out" and 1 <= i <= 18:
                angle = -90 + 90 * (i - 1 + t) / 18
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, angle
        left -= d
    return 0, 0, 0


def holding(slot, sim_time):
    ring = slot // 5
    place = slot % 5
    x0 = 500
    y0 = 186
    rx = 310 - 55 * ring
    ry = 66 - 11 * ring
    angle = sim_time / (1100 + 180 * ring) * 2 * math.pi + place * 2 * math.pi / 5 + ring * 0.35
    x = x0 + rx * math.cos(angle)
    y = y0 + ry * math.sin(angle)
    dx = -rx * math.sin(angle)
    dy = ry * math.cos(angle)
    return x, y, math.degrees(math.atan2(dy, dx))


def diversion(start, progress):
    x, y = start
    t = max(0, min(1, progress))
    return x + (1060 - x) * t, y + (35 - y) * t, math.degrees(math.atan2(35 - y, 1060 - x))


def approach_point(start, progress):
    t = max(0, min(1, progress))
    x0, y0 = start
    x1, y1 = 990, 165
    x2, y2 = 1070, 430
    x = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * x1 + t * t * x2
    y = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * y1 + t * t * y2
    dx = 2 * (1 - t) * (x1 - x0) + 2 * t * (x2 - x1)
    dy = 2 * (1 - t) * (y1 - y0) + 2 * t * (y2 - y1)
    return x, y, math.degrees(math.atan2(dy, dx))
