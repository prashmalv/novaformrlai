from collections import Counter
from src.models.element import PanelEntry
import re

def _PanelEntriesNovaDrawing (text_chain,product_height_mm) -> tuple[list[PanelEntry],int,int,dict]:
    oc_qty = 0
    ic_qty = 0
    H_widths: list[str] = []
    flat_widths: list[int] = []
    
    for _, _, txt, handle_id in text_chain:

        txt = txt.strip().upper()

        # Check IC
        if re.fullmatch(r'IC', txt):
            ic_qty += 1

        # Check OC
        elif re.fullmatch(r'OC', txt):
            oc_qty += 1

        # Check H1, H4, H25 etc.
        elif re.fullmatch(r'H\d{1,3}', txt):
            H_widths.append(str(txt))

        # Check dimensions like 600X1237 or 80X5250
        elif m := re.fullmatch(r'(\d{2,3})X\d{4}', txt):
            flat_widths.append(int(m.group(1)))

        # Check flat widths like 90, 200, 500, 600
        elif re.fullmatch(r'\d{2,3}', txt):
            flat_widths.append(int(txt))
        else:
            continue
    
    width_counts = Counter(flat_widths)
    h_counts = Counter(H_widths)

    entries: list[PanelEntry] = []
    if oc_qty:
        entries.append(PanelEntry(
            size_label=f"OC80X{int(product_height_mm)}",
            width_mm=80.0,
            height_mm=product_height_mm,
            quantity=oc_qty,
            is_corner=True,
        ))
    if ic_qty:
        entries.append(PanelEntry(
            size_label=f"IC100X{int(product_height_mm)}",
            width_mm=100.0,
            height_mm=product_height_mm,
            quantity=ic_qty,
            is_corner=True,
            is_inner_corner=True,
        ))

    for w in sorted(h_counts.keys(), reverse=True):
            entries.append(PanelEntry(
                size_label=f"{w}X{int(product_height_mm)}",
                width_mm=float(200),
                height_mm=product_height_mm,
                quantity=h_counts[w],
                is_corner=False,
            ))
    for w in sorted(width_counts.keys(), reverse=True):
        entries.append(PanelEntry(
            size_label=f"{w}X{int(product_height_mm)}",
            width_mm=float(w),
            height_mm=product_height_mm,
            quantity=width_counts[w],
            is_corner=False,
        ))
    return (entries, ic_qty, oc_qty, text_chain)
    
    # width_counts = Counter(flat_widths)
    # h_counts = Counter(H_widths)

    # entries: list[PanelEntry] = []
    # if oc_qty:
    #     entries.append(PanelEntry(
    #         size_label=f"OC80X{int(product_height_mm)}",
    #         width_mm=80.0,
    #         height_mm=product_height_mm,
    #         quantity=oc_qty,
    #         is_corner=True,
    #     ))
    # if ic_qty:
    #     entries.append(PanelEntry(
    #         size_label=f"IC100X{int(product_height_mm)}",
    #         width_mm=100.0,
    #         height_mm=product_height_mm,
    #         quantity=ic_qty,
    #         is_corner=True,
    #         is_inner_corner=True,
    #     ))

    # for w in sorted(h_counts.keys(), reverse=True):
    #         entries.append(PanelEntry(
    #             size_label=f"{w}X{int(product_height_mm)}",
    #             width_mm=float(200),
    #             height_mm=product_height_mm,
    #             quantity=h_counts[w],
    #             is_corner=False,
    #         ))
    # for w in sorted(width_counts.keys(), reverse=True):
    #     entries.append(PanelEntry(
    #         size_label=f"{w}X{int(product_height_mm)}",
    #         width_mm=float(w),
    #         height_mm=product_height_mm,
    #         quantity=width_counts[w],
    #         is_corner=False,
    #     ))
    # return (entries, ic_qty, oc_qty)