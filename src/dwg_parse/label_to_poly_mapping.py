import math
from src.dwg_parse.clean_text import _clean_mtext_full
from src.dwg_parse.collect_attributes import _collect_attribute_texts
from collections import defaultdict
import re

pattern = r'^[A-GI-Z]{1,4}[-_ ]?\d{1,5}(?:[A-Z]{1,4})?$' 


def expand_labels(label: str) -> list[str]:

    label = label.strip().upper().replace('%%U', '')

    # Skip all labels starting with H.
    if label.startswith('H'):
        return [label]

    def normalize(value):
        value = value.strip()
        return re.sub(
            r'^([A-Z]{1,4})\s*-?\s*(\d+[A-Z]?)$',
            r'\1\2',
            value
        )

    # 1. Expand ranges
    range_pattern = (
        r'^([A-Z]{1,4})\s*-?\s*(\d+)\s+TO\s+'
        r'(?:[A-Z]{1,4}\s*-?\s*)?(\d+)([A-Z]?)$'
    )

    rm = re.fullmatch(range_pattern, label)

    if rm:
        prefix = rm.group(1)
        start = int(rm.group(2))
        end = int(rm.group(3))
        suffix = rm.group(4)

        if start <= end:
            return [
                f"{prefix}{i}{suffix}"
                for i in range(start, end + 1)
            ]

        return [label]

    # 2. Expand comma-separated labels
    if ',' in label:
        parts = [p.strip() for p in label.split(',')]

        result = []
        last_prefix = ''

        for part in parts:
            if not part:
                continue

            match = re.fullmatch(
                r'([A-Z]{1,4})\s*-?\s*(\d+[A-Z]?)',
                part
            )

            number_match = re.fullmatch(
                r'(\d+[A-Z]?)',
                part
            )

            if match:
                last_prefix = match.group(1)
                result.append(normalize(part))

            elif number_match and last_prefix:
                result.append(
                    f"{last_prefix}{number_match.group(1)}"
                )

            else:
                result.append(part)

        return result

    # 3. Normalize individual label
    lb = []
    if re.fullmatch(pattern, label):
        lb=[label]
    return lb


def get_labels(msp,Labels,label_handle):    
    for entity in msp:
        if entity.dxftype() in ("TEXT", "MTEXT"):
            if entity.dxftype() == "TEXT":
                txt = entity.dxf.text.strip()
                txt = _clean_mtext_full(txt)
                insert = entity.dxf.insert
            else:
                txt = entity.text.strip()
                txt = _clean_mtext_full(txt)
                insert = entity.dxf.insert
            handle= entity.dxf.handle
            txt = txt.strip().upper()
            if txt:
                Labels.append((float(insert.x), float(insert.y), txt,handle ))   # useful for uniqueness
                label_handle[handle] = txt
    # Labels are not always TEXT/MTEXT — some drawings carry them as block
    # attributes on an identification layer.  Unfilled template placeholders
    # are dropped inside the helper.
    for _ax, _ay, _araw, _handle in _collect_attribute_texts(msp):
        try:
            _acleaned = _clean_mtext_full(_araw)
        except Exception:
            continue
        if _acleaned:
            Labels.append((_ax, _ay, _acleaned, _handle))
    sorted_labels = sorted(Labels, key=lambda x: x[2])            
    # return Labels,label_handle
    return sorted_labels,label_handle


# 2. Polygon – LWPOLYLINE (HIDDEN excluded) + clean duplicates

def clean_points(pts):
    if not pts:
        return []
    cleaned = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - cleaned[-1][0]) > 1e-6 or abs(p[1] - cleaned[-1][1]) > 1e-6:
            cleaned.append(p)
    if len(cleaned) > 1 and abs(cleaned[0][0] - cleaned[-1][0]) < 1e-6 and \
                             abs(cleaned[0][1] - cleaned[-1][1]) < 1e-6:
        cleaned.pop()
    return cleaned

def get_polygons(msp,Polygon):
    for entity in msp.query("LWPOLYLINE"):
        handle = entity.dxf.handle
        layer = (entity.dxf.layer or "").upper()
        close_status = entity.is_closed
        if "HIDDEN" in layer:
            continue

        raw = [(float(x), float(y)) for x, y, *_ in entity.get_points("xy")]
        pts = clean_points(raw)

        if len(pts) >= 2:
            Polygon[handle] = (pts,close_status)
    return Polygon




# 3. True geometric distance (point → line segment)

def point_to_segment_distance(px, py, x1, y1, x2, y2):
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx*dx + dy*dy
    if length_sq < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1)*dx + (py - y1)*dy) / length_sq))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)

def _label_to_polygon_edge_distance(lx, ly, poly):
    pts = poly[0]
    n = len(pts)
    best_dist = float('inf')

    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]

        d = point_to_segment_distance(lx, ly, x1, y1, x2, y2,)
        if d < best_dist:
            best_dist = d
    return best_dist

def assign_labels_to_polygons(all_labels, sig_polys):
    poly_label = {}
    poly_dist = {}

    # Preserve original label indices
    remaining_labels = list(enumerate(all_labels))

    # Preserve polygon handle IDs
    #remaining_polygons = [(poly['handle'], poly) for poly in sig_polys ]
    remaining_polygons = [(ply_handle,poly) for ply_handle,poly in sig_polys.items()]


    iteration = 1
    while remaining_labels and remaining_polygons:

        #print(f"ITERATION {iteration}")

        label_polyH_distance = []

        # Step 1: Find nearest polygon for every remaining label

        for label_idx, label_item in remaining_labels:

            lx = label_item['x']
            ly = label_item['y']
            label_h = label_item['handle']

            distances = []

            for poly_h, poly in remaining_polygons:
                distance= ( _label_to_polygon_edge_distance(lx, ly, poly))
                distances.append((label_h, poly_h, distance))

            if not distances:
                continue

            # Find nearest remaining polygon
            label_h1, poly_h1,distance1 = min(
                distances,
                key=lambda item: item[2]
            )
            label_polyH_distance.append([label_idx, label_h1, poly_h1, distance1,lx, ly])

        # Step 2: Group labels by handle ID

        polygon_groups = defaultdict(list)
        for item in label_polyH_distance:

            (label_idx, label_h, poly_h, distance, lx, ly) = item
            polygon_groups[poly_h].append(item)

        assigned_labels = set()
        assigned_handles = set()

        # Step 3: Resolve conflicts

        #print("\nResolving handle conflicts:")

        for poly_h2, candidates in polygon_groups.items():
            if len(candidates) == 1:
                winner = candidates[0]
            else:
                # Select label having the smallest distance
                winner = min(candidates, key=lambda item: item[3])

            (label_idx3, label_h3, poly_h3, distance3, lx3, ly3) = winner

            # Store assignment using handle ID
            poly_label[poly_h3] = label_h3
            poly_dist[poly_h3] = distance3

            assigned_labels.add(label_idx3)
            assigned_handles.add(poly_h3)

        # Step 4: Remove assigned label occurrences

        remaining_labels = [
            (idx, label)
            for idx, label in remaining_labels
            if idx not in assigned_labels
        ]

        # Step 5: Remove assigned polygons using handle ID

        remaining_polygons = [
            (handle_id, poly)
            for handle_id, poly in remaining_polygons
            if handle_id not in assigned_handles
        ]

        iteration += 1
    # Step 6: Return final results
    return poly_label, poly_dist
