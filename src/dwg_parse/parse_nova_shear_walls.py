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
from src.dwg_parse.label_to_poly_mapping import get_labels,get_polygons, assign_labels_to_polygons, expand_labels
from src.engine.panel_optimizer import optimize_polygon_element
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
_SW_LABEL_RE = re.compile(r'^(?![Hh0-9])[A-Za-z]')
_SW_LABEL_RE_COMMA = re.compile(r'^(?:[A-Z])\d+[A-Z]?(?:,(?:[A-Z])\d+[A-Z]?)*$')

# Column labels may contain a hyphen, underscore, or space before the number.
_COLUMN_PREFIX = re.compile(r'^C[-_ ]?\d', re.I)

def _elem_type(label: str) -> 'ElementType':
        """Return the structural element type based on its label prefix."""
        label = label.strip()
        return ElementType.COLUMN if _COLUMN_PREFIX.match(label) else ElementType.SHEAR_WALL


def _classify_polygon_corners(pts: list,threshold: float = 200,) -> list:
    """
    Classify polygon vertices as OC80, IC100, or Hunch.
    Rules:
      - Angles around 90 degrees:
          * Hunch if either adjacent edge < 200 mm.
          * Otherwise retain OC80/IC100.
      - Reflex angles:
          * Hunch for the angled corners identified by the
            project rule (approximately 210-240 or 300-340 degrees).
      - Other corners retain OC80/IC100 classification.
    """
    n = len(pts)

    signed_area = sum(
        pts[i][0] * pts[(i + 1) % n][1]
        - pts[(i + 1) % n][0] * pts[i][1]
        for i in range(n))

    is_ccw = signed_area > 0
    corners = []

    for i in range(n):
        prev = pts[(i - 1) % n]
        curr = pts[i]
        nxt = pts[(i + 1) % n]

        e_in = (curr[0] - prev[0], curr[1] - prev[1])
        e_out = ( nxt[0] - curr[0],nxt[1] - curr[1])

        len_in = math.hypot(*e_in)
        len_out = math.hypot(*e_out)

        cross = (e_in[0] * e_out[1] - e_in[1] * e_out[0])
        dot = (e_in[0] * e_out[0] + e_in[1] * e_out[1])

        turn_angle = math.degrees(math.atan2(abs(cross), dot))

        if is_ccw:
            angle = 180 - turn_angle if cross > 0 else 180 + turn_angle
        else:
            angle = 180 + turn_angle if cross > 0 else 180 - turn_angle

        short_edge = min(len_in, len_out) < threshold

        # Reflex/diagonal hunch angles observed in this drawing.
        angled_hunch = (185 < angle < 265 or 275 < angle < 355 )    #  (210 < angle < 240 or 300 < angle < 340 )

        # Near-90-degree corner with a short adjacent edge.
        right_angle_hunch = (88 <= angle <= 93 and short_edge)

        if angled_hunch:
            corners.append(f"Hunch 200")
            continue
        short_length = round(min(len_in, len_out))
        if right_angle_hunch:
            corners.append(f"Hunch {short_length}")
            continue

        # Preserve original OC/IC classification.
        if is_ccw:
            corners.append("IC100" if cross < 0 else "OC80")
        else:
            corners.append("OC80" if cross < 0 else "IC100")

    return corners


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

    label_occurrences = []
    for lx, ly, ltxt, lhid in all_labels:
        if not (_SW_LABEL_RE.match(ltxt) or _SW_LABEL_RE_COMMA.match(ltxt)):
            continue
        lbl_up = ltxt.upper()
        if _sched_labels and lbl_up not in _sched_labels:
            continue
        if _in_schedule_table(lx,ly):
            continue
        label_occurrences.append({'x': lx,'y': ly,'label': lbl_up,'handle': lhid,})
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
                print("Label,label_handle, poly_handle and distance=",label1,label_h,poly_h,poly_dist[poly_h])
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
        corners = _classify_polygon_corners(pts)
        f_nets  = _compute_polygon_face_nets(pts, corners)
        oc_cnt  = corners.count('OC80')
        ic_cnt  = corners.count('IC100')
        hunch_list = [corner for corner in corners if corner.startswith("H")]
        # calculate long_mm and short_mm 
        dimension_1, dimension_2 = Long_Short_MM(pts)
        long_mm  = round(max(dimension_1, dimension_2))
        short_mm = round(min(dimension_1, dimension_2))
        label = handle_id_label_dic[label_h]
        labels_list = expand_labels(label=label)
        if len(labels_list) ==0:
            continue
        for lb in labels_list:
            distinct_label_records.append((lb,(long_mm,short_mm),ic_cnt,oc_cnt))
            polygon_details_by_record[(lb,(long_mm,short_mm),ic_cnt,oc_cnt)] = (pts,hunch_list,f_nets,ply_status)
        # if _SW_LABEL_RE_COMMA.match(label):
        #     labels = [x.strip() for x in label.split(",")]
        #     for singal_label in labels:
        #         distinct_label_records.append((singal_label,(long_mm,short_mm),ic_cnt,oc_cnt))
        #         polygon_details_by_record[(singal_label,(long_mm,short_mm),ic_cnt,oc_cnt)] = (pts,hunch_list,f_nets,ply_status)
        # else:
        #     #print("Label & handle =", label, label_h)
        #     distinct_label_records.append((label,(long_mm,short_mm),ic_cnt,oc_cnt))
        #     polygon_details_by_record[(label,(long_mm,short_mm),ic_cnt,oc_cnt)] = (pts,hunch_list,f_nets,ply_status)
    # Count identical tuples
    tuple_counts = Counter(distinct_label_records) 
    print("Distinct count :", tuple_counts)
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
        elem = StructuralElement(
            element_type=_elem_type(new_label),
            label=new_label,
            length_mm=round(long_mm),
            width_mm=round(short_mm),
            height_mm=product_height_mm,
            quantity=duplicate_count,
            notes=f"Polygon: {len(pts)} vertices, OC×{oc_cnt1}, IC×{ic_cnt1}",
            polygon_pts=list(ptss),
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
    

    if not elements:
        return [], [], "Labels matched but no BOQ could be computed"
    return elements, boqs, None
