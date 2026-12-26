"""Parse shear-wall and other structural polygon elements from Nova DXF files.
The parser collects drawing labels and structural polylines, maps each label to
its corresponding polygon, classifies polygon corners, calculates net face
lengths, and creates structural elements with their BOQs.
"""

import math
import re
from collections import Counter as _LblCounter


from src.dwg_parse.clean_text import _clean_mtext_full
from src.dwg_parse.get_schedule_region import _get_schedule_regions
from src.dwg_parse.parse_nova_schedule_table import parse_nova_schedule_table
from src.dwg_parse.collect_attributes import _collect_attribute_texts
from src.dwg_parse.is_annotation_layer import is_annotation_layer
from src.models.element import StructuralElement, ElementType
from src.engine.sharewall_accessories import _get_polygon_lengths
from src.dwg_parse.label_to_poly_mapping import get_labels,get_polygons, assign_labels_to_polygons
from src.engine.panel_optimizer import optimize_polygon_element
from src.dwg_parse.collect_label_from_nova_output import _L_COL_RE, _SHEAR_WALL_LABEL_RE,_NOVA_LABEL_RE
from src.dwg_parse.merge_hollow_polygons import _merge_hollow_polygons
from collections import Counter, defaultdict

try:
    import ezdxf
    EZDXF_OK = True
except ImportError:
    EZDXF_OK = False


# Label patterns and element classification
"""
    C1, or W2. The more specific comma-separated pattern handles labels such as
    A1,A2 that represent multiple labels in one text entity.
"""
_SW_LABEL_RE = re.compile(r'^(?![Hh0-9])[A-Za-z]{5,}')
_SW_LABEL_RE_COMMA = re.compile(r'^(?:[A-Z])\d+[A-Z]?(?:,(?:[A-Z])\d+[A-Z]?)*$')

pattern =   r'^[A-GI-Z]{1,4}(?:[-_ ]?\d{1,5})?(?:[A-Z]{1,4})?$'

# Column labels may contain a hyphen, underscore, or space before the number.
def _elem_type(label: str) -> 'ElementType':
    return (
        ElementType.COLUMN
        if label.strip().upper().startswith('C')
        else ElementType.SHEAR_WALL
    )



# def _classify_polygon_corners(
#     pts: list[tuple[float, float]],
#     min_edge_length: float = 200.0,
#     min_oc_angle: float = 85.0,
#     max_oc_angle: float = 95.0,
# ) -> tuple[list[str],int]:
#     hunch_cnt_ic =0
#     n = len(pts)

#     # Calculate signed area to determine polygon winding.
#     signed_area = sum(
#         pts[i][0] * pts[(i + 1) % n][1]
#         - pts[(i + 1) % n][0] * pts[i][1]
#         for i in range(n)
#     )

#     # if abs(signed_area) < 1e-9:
#     #     raise ValueError("Polygon has zero or near-zero area.")

#     is_ccw = signed_area > 0
#     corners = []

#     for i in range(n):

#         prev = pts[(i - 1) % n]
#         curr = pts[i]
#         nxt = pts[(i + 1) % n]

#         # Two adjacent edge vectors
#         e_in = (curr[0] - prev[0], curr[1] - prev[1])
#         e_out = (nxt[0] - curr[0], nxt[1] - curr[1])

#         # Calculate adjacent edge lengths
#         len1 = math.hypot(*e_in)
#         len2 = math.hypot(*e_out)

#         # Calculate cross product
#         cross = (
#             e_in[0] * e_out[1]
#             - e_in[1] * e_out[0]
#         )

#         # Determine corner type
#         if is_ccw:
#             is_ic = cross < 0
#         else:
#             is_ic = cross > 0

#         # Skip zero-length edges
#         if len1 < 1e-9 or len2 < 1e-9:
#             continue

#         # Calculate turn angle
#         dot = (
#             e_in[0] * e_out[0]
#             + e_in[1] * e_out[1]
#         )

#         turn_angle = math.degrees(
#             math.atan2(abs(cross), dot)
#         )

#         # Calculate interior angle
#         angle = 180.0 - turn_angle

#         if is_ic:

#             # IC100 rule:
#             # Both edge lengths must be >= minimum length
#             # AND angle must be between 85 and 95 degrees.
#             if min(len1, len2) < min_edge_length:
#                 hunch_length = round(min(len1, len2))
#                 if hunch_length ==0:
#                     hunch_length =200
#                     corners.append(f"Hunch {hunch_length}")
#                     hunch_cnt_ic +=1
#                 elif hunch_length ==100:
#                     corners.append("IC100")
#                 else:
#                     corners.append(f"Hunch {hunch_length}")
#                     hunch_cnt_ic +=1

#             elif min_oc_angle <= angle <= max_oc_angle:
#                 corners.append("IC100")

#             else:
#                 corners.append("Hunch 200")

#         else:

#             # OC80 rule
#             if min_oc_angle <= angle <= max_oc_angle:
#                 corners.append("OC80")

#             else:
#                 corners.append("Hunch 200")

#     return (corners, hunch_cnt_ic)


def _classify_polygon_corners(
    pts: list[tuple[float, float]],
    min_edge_length: float = 200.0,
    min_oc_angle: float = 85.0,
    max_oc_angle: float = 95.0,
) -> tuple[list[str], int]:

    hunch_cnt_ic = 0
    n = len(pts)

    # Calculate signed area to determine polygon winding.
    signed_area = sum(
        pts[i][0] * pts[(i + 1) % n][1]
        - pts[(i + 1) % n][0] * pts[i][1]
        for i in range(n)
    )

    # Determine polygon orientation.
    # Positive = CCW, Negative = CW.
    orientation = 1 if signed_area > 0 else -1

    corners = []
    for i in range(n):

        prev = pts[(i - 1) % n]
        curr = pts[i]
        nxt = pts[(i + 1) % n]

        # Two adjacent edge vectors.
        e_in = (curr[0] - prev[0], curr[1] - prev[1])
        e_out = (nxt[0] - curr[0],nxt[1] - curr[1])

        # Calculate adjacent edge lengths.
        len1 = math.hypot(*e_in)
        len2 = math.hypot(*e_out)

        # Skip zero-length edges.
        if len1 < 1e-9 or len2 < 1e-9:
            continue

        # Calculate cross product.
        cross = (e_in[0] * e_out[1] - e_in[1] * e_out[0])

        # Calculate dot product.
        dot = (e_in[0] * e_out[0] + e_in[1] * e_out[1])

        # Calculate signed turning angle.
        turn_angle = math.degrees(math.atan2(cross, dot))

        # Calculate actual interior angle.
        angle = 180.0 - (orientation * turn_angle)
        angle = round(angle)

        # Identify IC and OC geometrically.
        is_ic = angle > 180.0
        is_oc = angle < 180.0

        if is_ic:
            # Existing IC / Hunch identification logic.
            if min(len1, len2) < min_edge_length:
                hunch_length = round(min(len1, len2))

                if hunch_length == 0:
                    hunch_length = 200
                    corners.append(f"Hunch {hunch_length + 80}")

                elif hunch_length == 100:
                    corners.append("IC100")

                else:
                    corners.append(f"Hunch {hunch_length + 80}")
                    hunch_cnt_ic += 1

            elif  265<= angle <= 275:
                corners.append("IC100")                
            else:
                corners.append("Hunch 200")

        elif is_oc:

            # Existing OC80 rule.
            if min_oc_angle <= angle <= max_oc_angle:
                corners.append("OC80")
            else:
                corners.append("Hunch 200")
        else:
            # Straight corner.
            corners.append("STRAIGHT")
            

    return corners, hunch_cnt_ic



def _compute_polygon_face_nets(pts: list, corners: list) -> list:
    """
    Net flat-panel coverage length for each face of a polygon.

    Rule (verified against CLIENT-1 QUOTATION.xlsx for SW6, SW11, SW13):
      * IC100 at a corner deducts 100 mm from each of the two adjacent faces.
      * OC80 at a corner deducts nothing from the face lengths.
    """
    n = len(pts)
    nets = []
    for i in range(n):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        face_len = math.sqrt((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2)
        next_i = (i + 1) % n
        deduct = (100 if corners[i] == 'IC100' else 0) + \
                 (100 if corners[next_i] == 'IC100' else 0)
        # Extract the numeric value from Hunch labels
        number1 = 0
        number2 = 0
        h_corner1 = corners[i]
        if h_corner1.startswith("H"):
            number1 = int(re.search(r'\d+', h_corner1).group())

        h_corner2 = corners[next_i]
        if h_corner2.startswith("H"):
            number2 = int(re.search(r'\d+', h_corner2).group())
    
        nets.append(max(0, round(face_len) - (deduct + number1 + number2)))
    return nets

def Long_Short_MM(pts):
    """
    Calculate the long and short dimensions of a polygon.
    For a four-sided polygon with diagonal edges:
        Long dimension = maximum edge length
        Short dimension = minimum edge length
    For other polygons:
        Long and short dimensions are calculated
        using the axis-aligned bounding box.
    Returns:
        h, w: (long dimension, short dimension)
    """
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    hori, verticle, diago = _get_polygon_lengths(pts)
    total_vert = hori + verticle + diago
    if len(total_vert) ==4 and diago:
        h = max(total_vert)
        w = min(total_vert)
    else:
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
    return h,w

def parse_nova_shear_walls(
    dxf_path: str,
    product_height_mm: float = 3705.0,
    doc=None,
) -> tuple:
    """
    Parse shear walls and other polygon-shaped elements from a Nova DXF drawing.

    For each MTEXT/TEXT label matching 'SW6', 'W3', 'C1', etc.:
      1. Find the closest closed LWPOLYLINE of structural size.
      2. Classify polygon corners (OC80 / IC100) using cross-product.
      3. Compute per-face net lengths (IC deducts 100 mm each side).
      4. Fill each face with standard panels (DP optimiser).

    Matches each plan label occurrence to a unique polygon using global
    minimum label-to-polygon-edge distance.

    Returns:
        elements : list[StructuralElement]
        boqs     : list[ElementBOQ]
        error    : str | None
    """
    if not EZDXF_OK:
        return [], [], "ezdxf not installed"

    if doc is None:
        try:
            doc = ezdxf.readfile(dxf_path)
        except Exception as e:
            return [], [], f"Cannot open DXF: {e}"
    # Access modelspace, which contains the drawing entities to be parsed.
    try:
        msp = doc.modelspace()
    except Exception as e:
        return [], [], f"Cannot read modelspace: {e}"

    # ── Collect all MTEXT/TEXT labels ──────────────────────────────────────
    label_positions: list = []   # (x, y, cleaned_text, handle id)
    handleID_label : dict = {}
    all_labels, handle_id_label_dic =get_labels(msp, label_positions, handleID_label)

    
    # ── Count plan-area label occurrences (exclude schedule table area) ───────
    # Used as authoritative qty: how many times each label TEXT appears in
    # the plan/drawing area.  Schedule table labels (COLUMN SCHEDULE rows) are
    # excluded so they don't inflate the count.
    _sched_regions = _get_schedule_regions(all_labels)
    def _in_schedule_table(lx: float, ly: float) -> bool:
        return any(rx0 <= lx <= rx1 and ry0 <= ly <= ry1
                   for rx0, rx1, ry0, ry1 in _sched_regions)

    _plan_label_cnt: dict = {}
    _raw_cnt = _LblCounter()
    for _lx, _ly, _ltxt, _ in all_labels:
        if _SW_LABEL_RE.match(_ltxt) and not _in_schedule_table(_lx, _ly):
            _raw_cnt[_ltxt.upper()] += 1
        elif _SW_LABEL_RE_COMMA.match(_ltxt) and not _in_schedule_table(_lx, _ly):
            _raw_cnt[_ltxt.upper()] += 1
    _plan_label_cnt = dict(_raw_cnt)

    # ── Collect all significant closed polylines ───────────────────────────

    sig_polys: dict = {}  # dict with points, bounding-box metadata, and vertex count
    all_polygons = get_polygons (msp,sig_polys)    
    if not all_polygons:
        return [], [], "No structural polylines found (all shapes smaller than 150mm)"

    
    # Build schedule label set to filter out stray non-element text (grid refs,
    # dimension callouts, etc.) that happens to match the label pattern.
    _sched_labels: set = set()
    _sched_tbl_local: dict = {}
    if doc is not None:
        try:
            _sched_tbl_local = parse_nova_schedule_table(doc)
            _sched_labels = set(_sched_tbl_local.keys())
        except Exception:
            """Schedule parsing is optional; continue with plan labels if it cannot be read."""
            pass
    
    
    # A label may legitimately exist in the plan without a matching schedule
    # row (for example, SW14 when the schedule only defines SW5 through SW11).
    # Such plan labels must remain eligible for polygon matching; otherwise,
    # their polygons could be incorrectly assigned to a nearby scheduled label.
    # 4. Prepare label occurrences for global label-to-polygon matching
    h_icoc = re.compile(r'^(?:H|IC|OC)', re.IGNORECASE)
    label_occurrences = []
    for lx, ly, ltxt, lhid in all_labels:
        if (_SW_LABEL_RE.match(ltxt)):
            continue
        lbl_up = ltxt.upper()
        if h_icoc.match(lbl_up):
            continue
        if _sched_labels and lbl_up not in _sched_labels:
            continue
        if _in_schedule_table(lx,ly):
            continue
        if (re.fullmatch(pattern, lbl_up) or _L_COL_RE.search(lbl_up) or _SHEAR_WALL_LABEL_RE.search(lbl_up) 
            or _NOVA_LABEL_RE.search(lbl_up) or _SW_LABEL_RE_COMMA.match(lbl_up) or lbl_up.endswith(('INNER', 'OUTER'))):
            label_occurrences.append({'x': lx,'y': ly,'label': lbl_up,'handle': lhid,})
        else:
            continue
    #print("all labels =", all_labels)

    # Map polygon entity handles to label entity handles. The mapping helper
    # performs the global label-to-polygon assignment using boundary distance.
    poly_label, poly_dist = assign_labels_to_polygons(label_occurrences,all_polygons)
    # poly_label =  poly_label[best_handle]= lab["entity_handle"],
    #print("mapped poly distance ", poly_dist)
    
    # ── Group polylines by label and build BOQ ─────────────────────────────
    from collections import defaultdict as _dd
    label_polys: dict = {}
    for poly_h, label_h in poly_label.items():
        for ph,pts_ply_status in all_polygons.items():
            if poly_h ==ph :
                label1 = handle_id_label_dic[label_h]
                #print("Label,label_handle, poly_handle and distance=",label1,label_h,poly_h,poly_dist[poly_h])
                label_polys[label_h]=pts_ply_status

    # Classify each polygon and prepare unique element records            
    elements: list = []
    boqs:     list = []
    distinct_label_records =[]
    polygon_details_by_record={}
    for label_h, group in label_polys.items():
        #label_h=label_h[0]
        # Pick the most structurally significant polyline as representative:
       
        pts     = group[0]
        ply_status = group[1]
        corners,hunch_cnt_ic = _classify_polygon_corners(pts)
        f_nets  = _compute_polygon_face_nets(pts, corners)
        oc_cnt  = corners.count('OC80')
        ic_cnt  = corners.count('IC100')
        oc_cnt = oc_cnt - hunch_cnt_ic
        hunch_list = [corner for corner in corners if corner.startswith("H")]
        # calculate long_mm and short_mm 
        dimension_1, dimension_2 = Long_Short_MM(pts)
        long_mm  = round(max(dimension_1, dimension_2))
        short_mm = round(min(dimension_1, dimension_2))
        label = handle_id_label_dic[label_h]
        if _SW_LABEL_RE_COMMA.match(label):
            labels = [x.strip() for x in label.split(",")]
        elif (re.fullmatch(pattern, label) or _L_COL_RE.search(label) or _SHEAR_WALL_LABEL_RE.search(label) or 
              _NOVA_LABEL_RE.search(label) or label.endswith(('INNER', 'OUTER'))):
            labels = [label]
        else:
            continue

        for single_label in labels:
            record = (single_label, (long_mm, short_mm), ic_cnt, oc_cnt)
            distinct_label_records.append(record)
            polygon_details_by_record[record] = (pts,hunch_list,f_nets,ply_status )

        # Step 1: Merge hollow structures separately

    merged_hollow_records, normal_records = _merge_hollow_polygons(
        distinct_label_records,
        polygon_details_by_record, product_height_mm)
        
    # Count identical tuples
    # tuple_counts = Counter(distinct_label_records) 
    tuple_counts = Counter(normal_records)
    #print("Distinct count :", tuple_counts)
    # Calculate quantity
    label_counts = defaultdict(int)
    for item, duplicate_count in tuple_counts.items():
        label, dimension, ic_cnt1, oc_cnt1 = item
        label_counts[label] += 1

        countlb = label_counts[label]
        if countlb == 1:
            new_label = label
        else:
            new_label = f"{label}_dup{countlb - 1}"
        long_mm, short_mm = dimension 
        ptss,hunch_lists,f_netss,py_status = polygon_details_by_record[item]

        # calculate panels and accessories for hollow structure


        elem = StructuralElement(
            element_type=_elem_type(new_label),
            label=new_label,
            length_mm=round(long_mm),
            width_mm=round(short_mm),
            height_mm=product_height_mm,
            quantity=duplicate_count,
            notes=f"Polygon: {len(pts)} vertices, OC×{oc_cnt1}, IC×{ic_cnt1}",
            polygon_pts=[ptss],
            poly_close_status= py_status,
        )

        boq = optimize_polygon_element(
            element=elem,
            face_nets=f_netss,
            oc_count=oc_cnt1,
            ic_count=ic_cnt1,
            product_height_mm=product_height_mm,
            hunch_list = hunch_lists,
        )

        elements.append(elem)
        boqs.append(boq)
    
    # Step 2: Generate BOQ for hollow structures

    for merged in merged_hollow_records:

        label = merged["label"]

        elem = StructuralElement(
            element_type=_elem_type(label),
            label=label,
            length_mm=round(merged["length_mm"]),
            width_mm=round(merged["width_mm"]),
            height_mm=product_height_mm,
            quantity=1,
            notes=(
                f"Hollow Polygon: "
                f"OC×{merged['oc_count']}, "
                f"IC×{merged['ic_count']}"
            ),
            polygon_pts=merged["polygon_pts"],
            poly_close_status=merged["ply_status"],
        )

        boq = optimize_polygon_element(
            element=elem,
            face_nets=merged["face_nets"],
            oc_count=merged["oc_count"],
            ic_count=merged["ic_count"],
            product_height_mm=product_height_mm,
            hunch_list=merged["hunch_list"],
        )

        elements.append(elem)
        boqs.append(boq)
    if not elements:
        return [], [], "Labels matched but no BOQ could be computed"
    return elements, boqs, None
