import io
from datetime import datetime
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable


def _set_cell_shading(cell, fill_hex: str):
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_margins(cell, top=80, bottom=80, left=120, right=120):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)


def build_docx(payload: dict) -> io.BytesIO:
    d = payload.get("data", {})
    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    # Kicker
    kicker = doc.add_paragraph()
    kicker.paragraph_format.space_after = Pt(2)
    rk = kicker.add_run("DIGEST  •  STRUCTURED SUMMARY")
    rk.font.size = Pt(9)
    rk.font.bold = True
    rk.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)

    # Title
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_after = Pt(4)
    rt = title_p.add_run(d.get("title") or "Untitled Summary")
    rt.font.size = Pt(20)
    rt.font.bold = True
    rt.font.color.rgb = RGBColor(0x14, 0x14, 0x13)

    # Meta line
    meta_parts = [
        d.get("platform", ""),
        d.get("source_type", ""),
        f"By {payload['author']}" if payload.get("author") else "",
        datetime.now().strftime("%B %d, %Y"),
    ]
    meta_p = doc.add_paragraph()
    meta_p.paragraph_format.space_after = Pt(12)
    rm = meta_p.add_run("  ·  ".join(p for p in meta_parts if p))
    rm.font.size = Pt(9.5)
    rm.font.color.rgb = RGBColor(0x6C, 0x6B, 0x64)

    # Shaded Summary Box
    sum_table = doc.add_table(rows=1, cols=1)
    sum_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    sum_cell = sum_table.cell(0, 0)
    sum_cell.width = Inches(6.9)
    _set_cell_shading(sum_cell, "F4F3EE")
    _set_cell_margins(sum_cell, top=140, bottom=140, left=180, right=180)
    sp = sum_cell.paragraphs[0]
    sp.paragraph_format.space_after = Pt(4)
    sl = sp.add_run("OVERVIEW\n")
    sl.font.size = Pt(8.5)
    sl.font.bold = True
    sl.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)
    sb = sp.add_run(d.get("summary") or "No summary available.")
    sb.font.size = Pt(10.5)
    sb.font.color.rgb = RGBColor(0x26, 0x26, 0x23)

    doc.add_paragraph().paragraph_format.space_after = Pt(4)

    # Key Points
    key_points = d.get("key_points") or []
    if key_points:
        h = doc.add_paragraph()
        h.paragraph_format.space_before = Pt(8)
        h.paragraph_format.space_after = Pt(4)
        rh = h.add_run("Key Points")
        rh.font.size = Pt(13)
        rh.font.bold = True
        rh.font.color.rgb = RGBColor(0x14, 0x14, 0x13)
        for pt in key_points:
            bp = doc.add_paragraph(style="List Bullet")
            bp.paragraph_format.space_after = Pt(4)
            run = bp.add_run(pt)
            run.font.size = Pt(10.5)
            run.font.color.rgb = RGBColor(0x3A, 0x3A, 0x35)

    # Categories
    categories = d.get("categories") or []
    if categories:
        for cat in categories:
            hc = doc.add_paragraph()
            hc.paragraph_format.space_before = Pt(12)
            hc.paragraph_format.space_after = Pt(4)
            rc = hc.add_run(cat.get("category_name") or "Category")
            rc.font.size = Pt(12.5)
            rc.font.bold = True
            rc.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)
            for item in cat.get("items") or []:
                bp = doc.add_paragraph(style="List Bullet")
                bp.paragraph_format.space_after = Pt(3)
                run = bp.add_run(item)
                run.font.size = Pt(10.5)
                run.font.color.rgb = RGBColor(0x3A, 0x3A, 0x35)

    # Links Table
    links = d.get("links_and_resources") or []
    if links:
        hl = doc.add_paragraph()
        hl.paragraph_format.space_before = Pt(14)
        hl.paragraph_format.space_after = Pt(6)
        rl = hl.add_run("Links & Resources")
        rl.font.size = Pt(13)
        rl.font.bold = True
        rl.font.color.rgb = RGBColor(0x14, 0x14, 0x13)

        tbl = doc.add_table(rows=1, cols=3)
        tbl.style = "Table Grid"
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        widths = [Inches(1.1), Inches(2.9), Inches(2.9)]
        headers = ["Category", "URL", "Context"]
        hdr_cells = tbl.rows[0].cells
        for i, text in enumerate(headers):
            hdr_cells[i].width = widths[i]
            _set_cell_shading(hdr_cells[i], "141413")
            _set_cell_margins(hdr_cells[i], top=80, bottom=80, left=100, right=100)
            p = hdr_cells[i].paragraphs[0]
            r = p.add_run(text)
            r.font.size = Pt(9.5)
            r.font.bold = True
            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

        for idx, l in enumerate(links):
            row_cells = tbl.add_row().cells
            bg = "FFFFFF" if idx % 2 == 0 else "F8F7F4"
            vals = [l.get("category") or "Link", l.get("url") or "", l.get("context") or ""]
            for i, val in enumerate(vals):
                row_cells[i].width = widths[i]
                _set_cell_shading(row_cells[i], bg)
                _set_cell_margins(row_cells[i], top=70, bottom=70, left=100, right=100)
                p = row_cells[i].paragraphs[0]
                r = p.add_run(val)
                r.font.size = Pt(9)
                r.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8) if i == 1 else RGBColor(0x3A, 0x3A, 0x35)

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _xml_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _add_page_number(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8.5)
    canvas.setFillColor(colors.HexColor("#6c6b64"))
    canvas.drawRightString(letter[0] - 0.75 * inch, 0.45 * inch, f"Digest  ·  Page {doc.page}")
    canvas.restoreState()


def build_pdf(payload: dict) -> io.BytesIO:
    d = payload.get("data", {})
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        topMargin=0.65 * inch,
        bottomMargin=0.7 * inch,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
    )

    styles = getSampleStyleSheet()
    kicker_style = ParagraphStyle("Kicker", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#1d4ed8"), fontName="Helvetica-Bold", spaceAfter=4)
    title_style = ParagraphStyle("TitleCustom", parent=styles["Normal"], fontSize=18, leading=22, textColor=colors.HexColor("#141413"), fontName="Helvetica-Bold", spaceAfter=5)
    meta_style = ParagraphStyle("Meta", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#6c6b64"), spaceAfter=12)
    h2_style = ParagraphStyle("H2Custom", parent=styles["Normal"], fontSize=12.5, leading=16, textColor=colors.HexColor("#141413"), fontName="Helvetica-Bold", spaceBefore=12, spaceAfter=5)
    h2_accent = ParagraphStyle("H2Accent", parent=h2_style, textColor=colors.HexColor("#1d4ed8"))
    body_style = ParagraphStyle("BodyCustom", parent=styles["Normal"], fontSize=10, leading=14.5, textColor=colors.HexColor("#262623"))
    bullet_style = ParagraphStyle("BulletCustom", parent=body_style, leftIndent=14, firstLineIndent=-8, spaceAfter=4)
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=colors.HexColor("#3a3a35"), wordWrap="CJK")
    cell_url = ParagraphStyle("CellUrl", parent=cell_style, textColor=colors.HexColor("#1d4ed8"))
    cell_hdr = ParagraphStyle("CellHdr", parent=cell_style, textColor=colors.white, fontName="Helvetica-Bold")

    story = []
    story.append(Paragraph("DIGEST  •  STRUCTURED SUMMARY", kicker_style))
    story.append(Paragraph(_xml_escape(d.get("title") or "Untitled Summary"), title_style))

    meta_parts = [
        d.get("platform", ""),
        d.get("source_type", ""),
        f"By {payload['author']}" if payload.get("author") else "",
        datetime.now().strftime("%B %d, %Y"),
    ]
    story.append(Paragraph(_xml_escape("  ·  ".join(p for p in meta_parts if p)), meta_style))

    # Summary Callout Box
    sum_html = f"<b><font color='#1d4ed8' size='8.5'>OVERVIEW</font></b><br/>{_xml_escape(d.get('summary') or '')}"
    sum_box = Table([[Paragraph(sum_html, body_style)]], colWidths=[7.1 * inch])
    sum_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f3ee")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#1d4ed8")),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(sum_box)
    story.append(Spacer(1, 8))

    # Key Points
    key_points = d.get("key_points") or []
    if key_points:
        story.append(Paragraph("Key Points", h2_style))
        story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e2e0d8"), spaceAfter=6))
        for pt in key_points:
            story.append(Paragraph(f"•  {_xml_escape(pt)}", bullet_style))

    # Categories
    for cat in d.get("categories") or []:
        story.append(Paragraph(_xml_escape(cat.get("category_name") or "Category"), h2_accent))
        story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e2e0d8"), spaceAfter=5))
        for item in cat.get("items") or []:
            story.append(Paragraph(f"•  {_xml_escape(item)}", bullet_style))

    # Links Table
    links = d.get("links_and_resources") or []
    if links:
        story.append(Spacer(1, 6))
        story.append(Paragraph("Links & Resources", h2_style))
        rows = [[
            Paragraph("Category", cell_hdr),
            Paragraph("URL", cell_hdr),
            Paragraph("Context", cell_hdr),
        ]]
        for l in links:
            rows.append([
                Paragraph(_xml_escape(l.get("category") or "Link"), cell_style),
                Paragraph(_xml_escape(l.get("url") or ""), cell_url),
                Paragraph(_xml_escape(l.get("context") or ""), cell_style),
            ])
        tbl = Table(rows, colWidths=[1.1 * inch, 3.0 * inch, 3.0 * inch], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#141413")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f7f4")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9d7ce")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(tbl)

    doc.build(story, onFirstPage=_add_page_number, onLaterPages=_add_page_number)
    buf.seek(0)
    return buf
