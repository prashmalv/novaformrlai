from src.dwg_parse.is_annotation_layer import is_annotation_layer
from src.dwg_parse.parse_nova_shear_walls import Long_Short_MM
from src.dwg_parse.label_to_poly_mapping import clean_points

# def _collect_polylines(msp) -> list[dict]:
#     """Return list of polyline dicts with bbox info."""
#     out = []
#     for e in msp.query("LWPOLYLINE"):
#         layer = (e.dxf.layer or "").upper()
#         if "HIDDEN" in layer:
#                     continue
#         handle_id = e.dxf.handle
#         ply_status = e.is_closed
#         try:
#             pts = list(e.get_points())
#             if not pts:
#                 continue
#             dimension_1, dimension_2 = Long_Short_MM(pts)
#             long_mm  = round(max(dimension_1, dimension_2))
#             short_mm = round(min(dimension_1, dimension_2))
#             if short_mm <= 105 and len(pts) < 4:
#                  continue
#             out.append((long_mm,short_mm,pts,handle_id, ply_status))
            
#         except Exception:
#             pass
#     return out


def _collect_polylines(msp,Polygon):
    for entity in msp.query("LWPOLYLINE"):
        layer = (entity.dxf.layer or "").upper()
        if "HIDDEN" in layer:
            continue

        raw = [(float(x), float(y)) for x, y, *_ in entity.get_points("xy")]
        pts = clean_points(raw)

        #pts = list(e.get_points())
        handle_id = entity.dxf.handle
        ply_status = entity.is_closed
        if not pts:
            continue
        dimension_1, dimension_2 = Long_Short_MM(pts)
        long_mm  = round(max(dimension_1, dimension_2))
        short_mm = round(min(dimension_1, dimension_2))
        if short_mm <= 105 or len(pts) <= 2:
                continue
        #Polygon.append((long_mm,short_mm,pts,handle_id, ply_status))
        Polygon[handle_id]=(pts,ply_status,long_mm,short_mm)

    return Polygon

