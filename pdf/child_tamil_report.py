"""Render the child report using saved Tamil content."""
from io import BytesIO
from html import escape
from pathlib import Path
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4, A5
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak

FONT_DIR = Path(__file__).parent / "fonts"

def saved_translations(sections):
    result = {}
    for i, section in enumerate(sections):
        if not section.get("title_ta"):
            raise ValueError("Tamil section title is missing in Report Content")
        result[f"{i}.title"] = section["title_ta"]
        for j, trait in enumerate(section["traits"]):
            if not trait.get("text_ta"):
                raise ValueError("Tamil report text is missing in Report Content")
            result[f"{i}.{j}.text"] = trait["text_ta"]
            for field in ("summary_title", "guidance"):
                if trait.get(field):
                    if not trait.get(field + "_ta"):
                        raise ValueError("Tamil " + field + " is missing in Report Content")
                    result[f"{i}.{j}.{field}"] = trait[field + "_ta"]
    return result

def render_tamil_child(sections, client, mobile=True):
    for name, file in (("Tamil", "NotoSansTamil-Regular.ttf"), ("TamilBold", "NotoSansTamil-Bold.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file), shapable=True))
    translated = saved_translations(sections)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A5 if mobile else A4, rightMargin=30, leftMargin=30, topMargin=36, bottomMargin=36)
    body = ParagraphStyle("TamilBody", fontName="Tamil", fontSize=11, leading=19, shaping=1, textColor="#1e293b", spaceAfter=9)
    heading = ParagraphStyle("TamilHeading", parent=body, fontName="TamilBold", fontSize=16, leading=25, textColor="#072a7d", spaceAfter=14)
    def para(text, style=body):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)
    story = [para("TIME SCIENCE", heading), Spacer(1, 16), para("உங்கள் குழந்தையைப் புரிந்துகொள்ளுங்கள் (Understanding Your Child)", heading),
             para("பெற்றோருக்கான வழிகாட்டி (A Guide for Parents)"), Spacer(1, 12), para(client["name"], heading)]
    from pdf.cover_format import format_cover_dob, format_cover_tob
    labels = [("date_of_birth", "பிறந்த தேதி"), ("time_of_birth", "பிறந்த நேரம்"), ("place", "பிறந்த இடம்"), ("timezone", "நேர மண்டலம்")]
    for key, label in labels:
        if client.get(key):
            val = format_cover_dob(client[key]) if key == "date_of_birth" else format_cover_tob(client[key]) if key == "time_of_birth" else str(client[key])
            story.append(para(label + " : " + val))
    story.append(PageBreak())
    for i, section in enumerate(sections):
        story.append(para(translated[f"{i}.title"], heading))
        for j, trait in enumerate(section["traits"]):
            title = translated.get(f"{i}.{j}.summary_title")
            if title: story.append(para(title, heading))
            story.append(para(translated[f"{i}.{j}.text"]))
            guidance = translated.get(f"{i}.{j}.guidance")
            if guidance: story.append(para("பெற்றோருக்கான வழிகாட்டல் (Parent Guidance)", heading)); story.append(para(guidance))
            story.append(Spacer(1, 8))
    doc.build(story)
    return buf.getvalue()
