#!/usr/bin/env python3
"""Convert document-shaped HTML into a Google Docs-ready DOCX.

This is not a browser CSS renderer. It maps common report/one-pager
components into DOCX-native structures that Google Docs imports well.
"""

from __future__ import annotations

import argparse
import math
import re
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from docx import Document
from docx.document import Document as DocumentType
from docx.enum.section import WD_SECTION_START
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree, html


ACCENT = "0F766E"
ACCENT_SOFT = "DFF4EF"
TEXT = "1F2528"
MUTED = "657076"
LINE = "D9DFDE"
PANEL = "FFFFFF"
SOFT = "EEF3F1"
WARN = "9A5B00"
WARN_SOFT = "FFF1D6"
BAD = "B3261E"
BAD_SOFT = "FDE2DF"
GOOD = "246B37"
GOOD_SOFT = "E2F3E6"
CODE_BG = "F3F5F4"
FORMULA_BG = "17202A"
FORMULA_TEXT = "F3F6F5"
FORMULA_ACCENT = "8DE0D1"

BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "div",
    "dl",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "ul",
}


def class_list(el) -> List[str]:
    return (el.get("class") or "").split()


def has_class(el, name: str) -> bool:
    return name in class_list(el)


def local_name(node) -> str:
    if not isinstance(node.tag, str):
        return ""
    return node.tag.lower()


def clean_text(value: str) -> str:
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t\r\n]+", " ", value)
    return value


def text_content(el) -> str:
    return clean_text("".join(el.itertext())).strip()


def iter_element_children(el) -> Iterable:
    for child in el:
        if isinstance(child.tag, str):
            yield child


def first_element(root, selector: str):
    found = root.cssselect(selector) if hasattr(root, "cssselect") else []
    return found[0] if found else None


def parse_grid_template_columns(value: str) -> Optional[int]:
    repeat = re.search(r"repeat\s*\(\s*(\d+)\s*,", value, flags=re.I)
    if repeat:
        columns = int(repeat.group(1))
        return columns if columns > 0 else None
    tracks = []
    depth = 0
    current = []
    for char in value.strip():
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char.isspace() and depth == 0:
            if current:
                tracks.append("".join(current))
                current = []
        else:
            current.append(char)
    if current:
        tracks.append("".join(current))
    tracks = [track for track in tracks if track and track.lower() != "none"]
    return len(tracks) or None


def strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def strip_block_at_rules(css: str) -> str:
    """Remove nested at-rules like @media so desktop/base layout wins."""
    result = []
    index = 0
    for match in re.finditer(r"@[A-Za-z-]+\b", css):
        if match.start() < index:
            continue
        brace = css.find("{", match.end())
        semicolon = css.find(";", match.end())
        if brace == -1 or (semicolon != -1 and semicolon < brace):
            continue
        result.append(css[index : match.start()])
        depth = 0
        cursor = brace
        while cursor < len(css):
            if css[cursor] == "{":
                depth += 1
            elif css[cursor] == "}":
                depth -= 1
                if depth == 0:
                    cursor += 1
                    break
            cursor += 1
        index = cursor
    result.append(css[index:])
    return "".join(result)


def selector_target_classes(selector: str) -> FrozenSet[str]:
    parts = [part for part in re.split(r"\s+|>|\+|~", selector.strip()) if part]
    for part in reversed(parts):
        classes = frozenset(re.findall(r"\.([A-Za-z0-9_-]+)", part))
        if classes:
            return classes
    return frozenset()


def extract_grid_columns_from_style(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    match = re.search(r"grid-template-columns\s*:\s*([^;]+)", value, flags=re.I)
    if not match:
        return None
    return parse_grid_template_columns(match.group(1))


def extract_css_grid_columns(root) -> Dict[FrozenSet[str], int]:
    grid_columns: Dict[FrozenSet[str], int] = {}
    for style in root.xpath(".//style"):
        css = strip_block_at_rules(strip_css_comments(style.text or ""))
        for match in re.finditer(r"([^{}]+)\{([^{}]+)\}", css, flags=re.S):
            columns = extract_grid_columns_from_style(match.group(2))
            if not columns:
                continue
            selectors = match.group(1).split(",")
            for selector in selectors:
                classes = selector_target_classes(selector)
                if classes:
                    grid_columns[classes] = columns
    return grid_columns


def class_grid_columns(classes: Sequence[str]) -> Optional[int]:
    words = {
        "one": 1,
        "single": 1,
        "two": 2,
        "three": 3,
        "four": 4,
    }
    for name, columns in words.items():
        if name in classes:
            return columns
    for name in classes:
        match = re.fullmatch(r"(?:cols?|columns?)-(\d+)", name)
        if match:
            return int(match.group(1))
    return None


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=100, start=120, bottom=100, end=120) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for m, v in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{m}"))
        if node is None:
            node = OxmlElement(f"w:{m}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(v))
        node.set(qn("w:type"), "dxa")


def set_cell_borders(cell, color=LINE, size="8") -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge in ("top", "left", "bottom", "right"):
        tag = f"w:{edge}"
        node = borders.find(qn(tag))
        if node is None:
            node = OxmlElement(tag)
            borders.append(node)
        node.set(qn("w:val"), "single")
        node.set(qn("w:sz"), size)
        node.set(qn("w:space"), "0")
        node.set(qn("w:color"), color)


def set_cell_no_borders(cell) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node = borders.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            borders.append(node)
        node.set(qn("w:val"), "nil")


def set_cell_width(cell, width_inches: float) -> None:
    cell.width = Inches(width_inches)
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.first_child_found_in("w:tcW")
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(int(width_inches * 1440)))
    tc_w.set(qn("w:type"), "dxa")


def set_table_width(table, width_inches: float) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(int(width_inches * 1440)))
    tbl_w.set(qn("w:type"), "dxa")


def set_paragraph_border_bottom(paragraph, color: str = ACCENT, size: str = "12") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = p_pr.find(qn("w:pBdr"))
    if p_bdr is None:
        p_bdr = OxmlElement("w:pBdr")
        p_pr.append(p_bdr)
    bottom = p_bdr.find(qn("w:bottom"))
    if bottom is None:
        bottom = OxmlElement("w:bottom")
        p_bdr.append(bottom)
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), size)
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)


def remove_empty_initial_paragraph(cell) -> None:
    if len(cell.paragraphs) == 1 and not cell.paragraphs[0].text and len(cell.tables) == 0:
        p = cell.paragraphs[0]._p
        p.getparent().remove(p)


def add_hyperlink(paragraph, text: str, url: str, base_style: dict) -> None:
    part = paragraph.part
    rel_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), base_style.get("color", ACCENT))
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    r_pr.append(color)
    r_pr.append(underline)
    run.append(r_pr)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def style_run(run, style: dict) -> None:
    font = run.font
    font.name = style.get("font", "Arial")
    font.size = Pt(style.get("size", 10.5))
    if style.get("bold"):
        font.bold = True
    if style.get("italic"):
        font.italic = True
    if style.get("color"):
        font.color.rgb = RGBColor.from_string(style["color"])


def add_text_run(paragraph, text: str, style: dict, preserve_ws: bool = False) -> None:
    if not preserve_ws:
        text = clean_text(text)
    if not text:
        return
    run = paragraph.add_run(text)
    style_run(run, style)


def render_inline_children(paragraph, el, style: Optional[dict] = None, preserve_ws: bool = False) -> None:
    style = dict(style or {})
    if el.text:
        add_text_run(paragraph, el.text, style, preserve_ws=preserve_ws)
    for child in el:
        render_inline_node(paragraph, child, style, preserve_ws=preserve_ws)
        if child.tail:
            add_text_run(paragraph, child.tail, style, preserve_ws=preserve_ws)


def render_inline_node(paragraph, node, style: dict, preserve_ws: bool = False) -> None:
    tag = local_name(node)
    child_style = dict(style)
    if tag in {"strong", "b"}:
        child_style["bold"] = True
    elif tag in {"em", "i"}:
        child_style["italic"] = True
    elif tag == "code":
        child_style["font"] = "Menlo"
        child_style["size"] = min(child_style.get("size", 10.5), 9.5)
        child_style["color"] = TEXT
    elif tag == "span" and has_class(node, "badge"):
        render_badge(paragraph, node, child_style)
        return
    elif tag == "span" and style.get("formula"):
        child_style["color"] = FORMULA_ACCENT
    elif tag == "a":
        label = text_content(node) or node.get("href") or ""
        href = node.get("href")
        if href:
            add_hyperlink(paragraph, label, href, child_style)
            return
    elif tag == "br":
        paragraph.add_run().add_break()
        return
    elif tag in BLOCK_TAGS:
        text = text_content(node)
        if text:
            add_text_run(paragraph, text, child_style, preserve_ws=preserve_ws)
        return
    render_inline_children(paragraph, node, child_style, preserve_ws=preserve_ws)


def render_badge(paragraph, el, style: dict) -> None:
    classes = class_list(el)
    color = MUTED
    if "good" in classes:
        color = GOOD
    elif "warn" in classes:
        color = WARN
    elif "bad" in classes:
        color = BAD
    label = text_content(el)
    if not label:
        return
    run = paragraph.add_run(f" [{label}]")
    style_run(run, {**style, "bold": True, "size": 8.5, "color": color})


def add_styled_paragraph(parent, text: str = "", style_name: Optional[str] = None):
    paragraph = parent.add_paragraph(style=style_name) if style_name else parent.add_paragraph()
    if text:
        paragraph.add_run(text)
    return paragraph


def configure_document(doc: DocumentType, margin_inches: float) -> None:
    section = doc.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(margin_inches)
    section.right_margin = Inches(margin_inches)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string(TEXT)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15

    for name, size in (("Heading 1", 22), ("Heading 2", 15), ("Heading 3", 12.5)):
        style = styles[name]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(TEXT if name == "Heading 1" else ACCENT)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.space_before = Pt(12 if name != "Heading 1" else 0)
        style.paragraph_format.space_after = Pt(6)

    for name in ("List Bullet", "List Number"):
        style = styles[name]
        style.font.name = "Arial"
        style.font.size = Pt(10)
        style.paragraph_format.space_after = Pt(3)


def usable_width_inches(doc: DocumentType) -> float:
    section = doc.sections[-1]
    return (section.page_width - section.left_margin - section.right_margin) / 914400


class Renderer:
    def __init__(
        self,
        doc: DocumentType,
        css_grid_columns: Optional[Dict[FrozenSet[str], int]] = None,
        grid_mode: str = "preserve",
        max_grid_columns: int = 3,
    ):
        self.doc = doc
        self.css_grid_columns = css_grid_columns or {}
        self.grid_mode = grid_mode
        self.max_grid_columns = max(1, min(max_grid_columns, 3))

    def render(self, root) -> None:
        body = root.find("body")
        start = body if body is not None else root
        main = next((c for c in iter_element_children(start) if local_name(c) == "main"), None)
        self.render_children(self.doc, main if main is not None else start)

    def render_children(self, parent, el) -> None:
        for child in iter_element_children(el):
            self.render_block(parent, child)

    def render_block(self, parent, el) -> None:
        tag = local_name(el)
        if tag in {"style", "script", "meta", "title", "head"}:
            return
        if tag in {"html", "body", "main"}:
            self.render_children(parent, el)
            return
        classes = class_list(el)
        if "hero" in classes:
            self.render_hero(parent, el)
        elif "summary" in classes:
            self.render_callout(parent, el, "accent")
        elif "callout" in classes:
            self.render_callout(parent, el, self.callout_kind(classes))
        elif "formula" in classes:
            self.render_formula(parent, el)
        elif "grid" in classes:
            self.render_grid(parent, el)
        elif "card" in classes:
            self.render_standalone_card(parent, el)
        elif tag in {"h1", "h2", "h3"}:
            self.render_heading(parent, el, int(tag[1]))
        elif tag == "p":
            self.render_paragraph(parent, el)
        elif tag in {"ul", "ol"}:
            self.render_list(parent, el, ordered=(tag == "ol"))
        elif tag == "table":
            self.render_table(parent, el)
        elif tag == "hr":
            self.add_spacer(parent, 3)
        elif tag == "div" or tag == "section":
            self.render_children(parent, el)
        else:
            if text_content(el):
                self.render_paragraph(parent, el)

    def add_spacer(self, parent, points: float = 6) -> None:
        p = parent.add_paragraph()
        p.paragraph_format.space_after = Pt(points)

    def render_heading(self, parent, el, level: int) -> None:
        style = f"Heading {min(level, 3)}"
        p = parent.add_paragraph(style=style)
        render_inline_children(p, el, {"font": "Arial", "size": 22 if level == 1 else 15 if level == 2 else 12.5, "bold": True, "color": TEXT if level == 1 else ACCENT})
        if level == 2:
            set_paragraph_border_bottom(p)

    def render_paragraph(self, parent, el, style_name: Optional[str] = None, small: bool = False) -> None:
        p = parent.add_paragraph(style=style_name)
        base = {"font": "Arial", "size": 9 if small else 10.5, "color": MUTED if small else TEXT}
        render_inline_children(p, el, base)
        if small:
            p.paragraph_format.space_after = Pt(5)

    def render_list(self, parent, el, ordered: bool = False) -> None:
        style_name = "List Number" if ordered else "List Bullet"
        for li in [c for c in iter_element_children(el) if local_name(c) == "li"]:
            p = parent.add_paragraph(style=style_name)
            base = {"font": "Arial", "size": 10, "color": TEXT}
            if li.text:
                add_text_run(p, li.text, base)
            for child in li:
                if local_name(child) in {"ul", "ol"}:
                    continue
                render_inline_node(p, child, base)
                if child.tail:
                    add_text_run(p, child.tail, base)
            for child in li:
                if local_name(child) in {"ul", "ol"}:
                    self.render_list(parent, child, ordered=(local_name(child) == "ol"))

    def callout_kind(self, classes: Sequence[str]) -> str:
        if "good" in classes:
            return "good"
        if "warn" in classes:
            return "warn"
        if "bad" in classes:
            return "bad"
        return "accent"

    def palette_for_kind(self, kind: str) -> Tuple[str, str]:
        if kind == "good":
            return GOOD, GOOD_SOFT
        if kind == "warn":
            return WARN, WARN_SOFT
        if kind == "bad":
            return BAD, BAD_SOFT
        return ACCENT, ACCENT_SOFT

    def render_callout(self, parent, el, kind: str) -> None:
        rail, fill = self.palette_for_kind(kind)
        table = parent.add_table(rows=1, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        set_table_width(table, usable_width_inches(self.doc))
        left, content = table.rows[0].cells
        set_cell_width(left, 0.08)
        set_cell_width(content, max(1.0, usable_width_inches(self.doc) - 0.08))
        set_cell_shading(left, rail)
        set_cell_shading(content, fill)
        set_cell_no_borders(left)
        set_cell_no_borders(content)
        set_cell_margins(left, 0, 0, 0, 0)
        set_cell_margins(content, 120, 150, 120, 150)
        remove_empty_initial_paragraph(content)
        self.render_children_or_inline(content, el)
        self.add_spacer(parent, 4)

    def render_hero(self, parent, el) -> None:
        table = parent.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        set_table_width(table, usable_width_inches(self.doc))
        cell = table.cell(0, 0)
        set_cell_width(cell, usable_width_inches(self.doc))
        set_cell_shading(cell, PANEL)
        set_cell_borders(cell)
        set_cell_margins(cell, 180, 220, 180, 220)
        remove_empty_initial_paragraph(cell)
        for child in iter_element_children(el):
            if has_class(child, "summary"):
                self.render_callout(cell, child, "accent")
            elif has_class(child, "meta"):
                p = cell.add_paragraph()
                render_inline_children(p, child, {"font": "Arial", "size": 9, "color": MUTED})
            else:
                self.render_block(cell, child)
        self.add_spacer(parent, 8)

    def render_formula(self, parent, el) -> None:
        table = parent.add_table(rows=1, cols=1)
        table.autofit = False
        set_table_width(table, usable_width_inches(self.doc))
        cell = table.cell(0, 0)
        set_cell_width(cell, usable_width_inches(self.doc))
        set_cell_shading(cell, FORMULA_BG)
        set_cell_no_borders(cell)
        set_cell_margins(cell, 140, 160, 140, 160)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        render_inline_children(
            p,
            el,
            {"font": "Menlo", "size": 9, "color": FORMULA_TEXT, "formula": True},
            preserve_ws=True,
        )
        self.add_spacer(parent, 6)

    def render_children_or_inline(self, parent, el) -> None:
        block_children = [c for c in iter_element_children(el) if local_name(c) in BLOCK_TAGS]
        if el.text and el.text.strip():
            p = parent.add_paragraph()
            add_text_run(p, el.text, {"font": "Arial", "size": 10, "color": TEXT})
        if block_children:
            for child in iter_element_children(el):
                self.render_block(parent, child)
        else:
            p = parent.add_paragraph()
            render_inline_children(p, el, {"font": "Arial", "size": 10, "color": TEXT})

    def render_grid(self, parent, el) -> None:
        cards = [c for c in iter_element_children(el) if has_class(c, "card")]
        if not cards:
            self.render_children(parent, el)
            return
        source_cols = self.detect_grid_columns(el) or 1
        if self.grid_mode == "fit":
            cols = min(source_cols, self.max_grid_columns, len(cards))
        else:
            cols = min(source_cols, len(cards))
        rows = int(math.ceil(len(cards) / cols))
        table = parent.add_table(rows=rows, cols=cols)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        width = usable_width_inches(self.doc)
        set_table_width(table, width)
        col_width = width / cols
        for row_idx in range(rows):
            row_cards = cards[row_idx * cols : min((row_idx + 1) * cols, len(cards))]
            trailing_span_start = len(row_cards) - 1 if len(row_cards) < cols else None
            for col_idx in range(cols):
                cell = table.cell(row_idx, col_idx)
                set_cell_width(cell, col_width)
                set_cell_shading(cell, PANEL)
                set_cell_borders(cell)
                set_cell_margins(cell, 120, 120, 120, 120)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                remove_empty_initial_paragraph(cell)
                if col_idx < len(row_cards):
                    if trailing_span_start is not None and col_idx == trailing_span_start:
                        cell = cell.merge(table.cell(row_idx, cols - 1))
                        set_cell_width(cell, col_width * (cols - col_idx))
                        set_cell_shading(cell, PANEL)
                        set_cell_borders(cell)
                        set_cell_margins(cell, 120, 120, 120, 120)
                        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                        remove_empty_initial_paragraph(cell)
                    self.render_card_content(cell, row_cards[col_idx], compact=(cols >= 3))
        self.add_spacer(parent, 8)

    def detect_grid_columns(self, el) -> Optional[int]:
        inline_columns = extract_grid_columns_from_style(el.get("style"))
        if inline_columns:
            return inline_columns
        class_names = class_list(el)
        classes = frozenset(class_names)
        matches = [
            (selector_classes, columns)
            for selector_classes, columns in self.css_grid_columns.items()
            if selector_classes.issubset(classes)
        ]
        if matches:
            matches.sort(key=lambda item: len(item[0]), reverse=True)
            return matches[0][1]
        return class_grid_columns(class_names)

    def render_standalone_card(self, parent, el) -> None:
        table = parent.add_table(rows=1, cols=1)
        table.autofit = False
        set_table_width(table, usable_width_inches(self.doc))
        cell = table.cell(0, 0)
        set_cell_width(cell, usable_width_inches(self.doc))
        set_cell_shading(cell, PANEL)
        set_cell_borders(cell)
        set_cell_margins(cell, 130, 150, 130, 150)
        remove_empty_initial_paragraph(cell)
        self.render_card_content(cell, el, compact=False)
        self.add_spacer(parent, 6)

    def render_card_content(self, parent, el, compact: bool = False) -> None:
        for child in iter_element_children(el):
            if has_class(child, "option-title"):
                self.render_option_title(parent, child, compact)
            elif local_name(child) == "h3":
                p = parent.add_paragraph()
                render_inline_children(
                    p,
                    child,
                    {"font": "Arial", "size": 10.5 if compact else 12, "bold": True, "color": TEXT},
                )
                p.paragraph_format.space_after = Pt(3)
            elif local_name(child) == "p" and has_class(child, "small"):
                self.render_paragraph(parent, child, small=True)
            elif local_name(child) == "p":
                p = parent.add_paragraph()
                render_inline_children(
                    p,
                    child,
                    {"font": "Arial", "size": 9.2 if compact else 10, "color": TEXT},
                )
                p.paragraph_format.space_after = Pt(4)
            else:
                self.render_block(parent, child)

    def render_option_title(self, parent, el, compact: bool = False) -> None:
        p = parent.add_paragraph()
        h3 = next((c for c in iter_element_children(el) if local_name(c) == "h3"), None)
        badge = next((c for c in iter_element_children(el) if has_class(c, "badge")), None)
        if h3 is not None:
            render_inline_children(
                p,
                h3,
                {"font": "Arial", "size": 10.3 if compact else 11.5, "bold": True, "color": TEXT},
            )
        if badge is not None:
            render_badge(p, badge, {"font": "Arial", "size": 8.5})
        p.paragraph_format.space_after = Pt(4)

    def render_table(self, parent, el) -> None:
        rows = [r for r in el.xpath(".//tr")]
        if not rows:
            return
        matrix = []
        for row in rows:
            cells = [c for c in iter_element_children(row) if local_name(c) in {"th", "td"}]
            if cells:
                matrix.append(cells)
        if not matrix:
            return
        cols = max(len(r) for r in matrix)
        table = parent.add_table(rows=len(matrix), cols=cols)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        width = usable_width_inches(self.doc)
        set_table_width(table, width)
        widths = self.column_widths(matrix, width)
        for r_idx, html_cells in enumerate(matrix):
            for c_idx in range(cols):
                doc_cell = table.cell(r_idx, c_idx)
                set_cell_width(doc_cell, widths[c_idx])
                set_cell_borders(doc_cell)
                set_cell_margins(doc_cell, 90, 100, 90, 100)
                doc_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                if r_idx == 0 and all(local_name(c) == "th" for c in html_cells):
                    set_cell_shading(doc_cell, SOFT)
                if c_idx >= len(html_cells):
                    continue
                remove_empty_initial_paragraph(doc_cell)
                html_cell = html_cells[c_idx]
                p = doc_cell.add_paragraph()
                base = {
                    "font": "Arial",
                    "size": 8.8 if cols >= 5 else 9.2,
                    "bold": local_name(html_cell) == "th",
                    "color": TEXT,
                }
                render_inline_children(p, html_cell, base)
                p.paragraph_format.space_after = Pt(0)
        self.add_spacer(parent, 8)

    def column_widths(self, matrix: Sequence[Sequence], total_width: float) -> List[float]:
        cols = max(len(r) for r in matrix)
        scores = [1.0] * cols
        for c_idx in range(cols):
            lengths = []
            for row in matrix:
                if c_idx < len(row):
                    lengths.append(len(text_content(row[c_idx])))
            if lengths:
                scores[c_idx] = max(8, min(max(lengths), 80))
        total_score = sum(scores)
        widths = [total_width * (score / total_score) for score in scores]
        min_width = 0.65 if cols >= 5 else 0.9
        widths = [max(min_width, w) for w in widths]
        scale = total_width / sum(widths)
        return [w * scale for w in widths]


def parse_html(path: Path):
    raw = path.read_text(encoding="utf-8")
    parser = html.HTMLParser(encoding="utf-8")
    return html.fromstring(raw, parser=parser)


def derive_title(root, explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    title_el = root.find(".//title")
    if title_el is not None and title_el.text:
        return clean_text(title_el.text).strip()
    h1 = root.find(".//h1")
    if h1 is not None:
        return text_content(h1)
    return "Converted HTML Document"


def convert(
    input_html: Path,
    output_docx: Path,
    title: Optional[str],
    grid_mode: str,
    max_grid_columns: int,
    margin: float,
) -> None:
    root = parse_html(input_html)
    doc = Document()
    configure_document(doc, margin)
    core = doc.core_properties
    core.title = derive_title(root, title)
    core.subject = "Google Docs-ready HTML conversion"
    core.creator = "html-to-google-docx"
    Renderer(
        doc,
        css_grid_columns=extract_css_grid_columns(root),
        grid_mode=grid_mode,
        max_grid_columns=max_grid_columns,
    ).render(root)
    output_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_docx)


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert document-shaped HTML to Google Docs-ready DOCX.")
    parser.add_argument("input_html", type=Path)
    parser.add_argument("output_docx", type=Path)
    parser.add_argument("--title", default=None)
    parser.add_argument(
        "--grid-mode",
        choices=["preserve", "fit"],
        default="preserve",
        help="preserve keeps detected source grid columns; fit may collapse grids to --max-grid-columns.",
    )
    parser.add_argument("--max-grid-columns", type=int, default=3, choices=[1, 2, 3])
    parser.add_argument("--margin", type=float, default=0.65, help="Left/right margin in inches.")
    args = parser.parse_args()
    convert(args.input_html, args.output_docx, args.title, args.grid_mode, args.max_grid_columns, args.margin)


if __name__ == "__main__":
    main()
