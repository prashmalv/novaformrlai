from src.dwg_parse.panel_entries_novad import _PanelEntriesNovaDrawing
from collections import defaultdict
import re

def _merge_hollow_polygons(distinct_label_records, polygon_details_by_record,product_height_mm):
    """
    Merge matching INNER and OUTER polygons belonging to one hollow structure.

    Example:
        SW1_H_INNER
        SW1_H_OUTER

    Merging rules:
        IC     = Outer IC + Inner OC
        OC     = Outer OC
        Hunch  = Outer Hunch + Inner Hunch
        Panels = Calculated from combined face_nets
    """

    hollow_groups = defaultdict(dict)
    normal_records = []

    # Step 1: Group matching INNER and OUTER labels
    for record in distinct_label_records:

        label = record[0]

        # match = re.search(r'^(.*_H)_(INNER|OUTER)$', label, re.IGNORECASE)

        # if match:

        #     base_label = match.group(1)
        #     polygon_type = match.group(2).upper()

        #     hollow_groups[base_label][polygon_type] = record

        # else:
        #     normal_records.append(record)
        match = re.search(
            r'^(.+?)([_\-:])H\2(INNER|OUTER)$',
            label,
            re.IGNORECASE
        )

        if match:
            base_label = match.group(1)  + "H"
            polygon_type = match.group(3).upper()

            hollow_groups[base_label][polygon_type] = record

        else:
            normal_records.append(record)

    merged_records = []

    # Step 2: Merge matching hollow structures
    for base_label, group in hollow_groups.items():

        # If either polygon is missing, process normally
        if "INNER" not in group or "OUTER" not in group:
            normal_records.extend(group.values())
            continue

        inner_record = group["INNER"]
        outer_record = group["OUTER"]

        inner_details = polygon_details_by_record[inner_record]
        outer_details = polygon_details_by_record[outer_record]
        point_list = inner_details[0]
        #print("inner record and etail =", inner_record, inner_details)
        if point_list and isinstance(point_list[0], tuple):
            # Extract classification counts
            # record = (single_label, (long_mm, short_mm), ic_cnt, oc_cnt)
            # (pts,hunch_list,f_nets,ply_status )
            inner_ic = inner_record[2]   # ('RW1-H-INNER', (25075, 11684), 5, 0) 
            inner_oc = inner_record[3]

            outer_ic = outer_record[2]
            outer_oc = outer_record[3]

            # Required corner calculations
            total_ic = outer_ic + inner_oc
            total_oc = outer_oc + inner_ic

            # Combine hunch lists
            total_hunch = ( outer_details[1] + inner_details[1] )
            # Combine face nets for panel calculation
            total_face_nets = (outer_details[2] + inner_details[2])
            pts_list = [outer_details[0],inner_details[0]]
            poly_status = outer_details[3] + inner_details[3]
            merged_records.append({
                    "label": base_label,
                    "ic_count": total_ic,
                    "oc_count": total_oc,
                    "hunch_list": total_hunch,
                    "face_nets": total_face_nets,
                    "polygon_pts": pts_list,
                    "ply_status": poly_status,
                    "length_mm": outer_record[1][0],
                    "width_mm": outer_record[1][1],
                })
        else:
            #(panel_entries,pts,ply_status,notes,floor_str)
            seen_handle =[]
            final_txt_chain =[]
            panel_entries_inner, pts_inner, ply_status_inner, notes_inner, floor_str_ineer,p_txt_chain_inner= inner_details
            panel_entries_out, pts_out, ply_status_out, notes_out, floor_str_out, p_txt_chain_out = outer_details
            for tup in p_txt_chain_out:
                hndle_id = tup[-1]
                if hndle_id not in seen_handle:
                    final_txt_chain.append(tup)
                    seen_handle.append(hndle_id)
            for tup in p_txt_chain_inner:
                hndle_id = tup[-1]
                if hndle_id not in seen_handle:
                    final_txt_chain.append(tup)
                    seen_handle.append(hndle_id)
            entries, ic_qty, oc_qty, text_chain = _PanelEntriesNovaDrawing(final_txt_chain,product_height_mm)
            
            total_panel = entries
            pts_lts = [pts_out,pts_inner]
            ply_status = ply_status_inner and ply_status_out
            # ('RW1-H-INNER', (25075, 11684), 5, 0)
            #lbl_nner, dimensions_inner, icn_inner, ocn_inner = inner_record
            lbl_out, dimensions_out, icn_out, ocn_out = outer_record 
            

            merged_records.append({
                    "label": base_label,
                    "panels": total_panel,
                    "polygon_pts": pts_lts,
                    "ply_status": ply_status,
                    "length_mm": dimensions_out[0],
                    "width_mm": dimensions_out[1],
                    "floor_str": floor_str_out,
                    'p_txt_chain':final_txt_chain,
                })      

    return merged_records, normal_records