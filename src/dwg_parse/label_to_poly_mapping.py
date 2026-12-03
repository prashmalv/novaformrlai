import math
from src.dwg_parse.clean_text import _clean_mtext_full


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
            txt = txt.upper()
            if txt and (txt.startswith("S") or txt.startswith("C") or txt.startswith('L')):
                Labels.append((float(insert.x), float(insert.y), txt,handle ))   # useful for uniqueness
                label_handle[handle] = txt
            import re

            sorted_labels = sorted(
                Labels,
                key=lambda x: (
                    re.match(r'([A-Z]+)(\d+)', x[2]).group(1),
                    int(re.match(r'([A-Z]+)(\d+)', x[2]).group(2))
                ))               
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




# -------------------------------------------------
# 3. True geometric distance (point → line segment)
# -------------------------------------------------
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

def distance_to_polyline(px, py, vertices):
    min_d = float("inf")
    n = len(vertices)
    for i in range(n):
        x1, y1 = vertices[i]
        x2, y2 = vertices[(i + 1) % n]
        d = point_to_segment_distance(px, py, x1, y1, x2, y2)
        if d < min_d:
            min_d = d
    return min_d


poly_label = {}
poly_dist = {}

def label_to_poly_map (Labels,Polygon):
    for lab in Labels:
        text = lab['label']
        px, py = lab['x'], lab['y']

        label_handle = lab['handle']
        best_handle = None
        best_dist = float("inf")
        print("handle label :", lab['handle'])
        for handle, (verts,c_status) in Polygon.items():
            d = distance_to_polyline(px, py, verts)
            if d < best_dist:
                best_dist = d
                best_handle = handle
        poly_label[best_handle]= label_handle,
        print(" assigned L & Phandle label :", label_handle, best_handle)
        poly_dist[best_handle] = best_dist if best_handle is not None else None
    return poly_label, poly_dist    
    # Mapping.append({
    #     "text": text,
    #     "x": px,
    #     "y": py,
    #     "entity_handle": lab["entity_handle"],
    #     "polyline_handle": best_handle,
    #     "distance": best_dist if best_handle is not None else None
    # })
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

from collections import defaultdict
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

        print(f"ITERATION {iteration}")

        label_polyH_distance = []

        # ----------------------------------------------------
        # Step 1: Find nearest polygon for every remaining label
        # ----------------------------------------------------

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
