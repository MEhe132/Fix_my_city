"""
Fix My City - Automated Official PDF Petition & Memorandum Generator
Generates formal municipal complaint letters under the Local Government Act 2009 and RTI Act 2009.
Supports bilingual Bangla (Hind Siliguri TTF) & English labels via Django i18n.
"""

import io
import os
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image as RLImage,
    KeepTogether,
    HRFlowable,
)


_REGISTERED_PDF_FONTS = None


def _get_pdf_fonts():
    """Register local Hind Siliguri TTF fonts once per process for Bangla + Latin support."""
    global _REGISTERED_PDF_FONTS
    if _REGISTERED_PDF_FONTS is not None:
        return _REGISTERED_PDF_FONTS

    reg_path = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'HindSiliguri-Regular.ttf')
    bold_path = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'HindSiliguri-Bold.ttf')
    try:
        registered = set(pdfmetrics.getRegisteredFontNames())
        if 'HindSiliguri' not in registered and os.path.exists(reg_path):
            pdfmetrics.registerFont(TTFont('HindSiliguri', reg_path))
            registered.add('HindSiliguri')
        if 'HindSiliguri-Bold' not in registered and os.path.exists(bold_path):
            pdfmetrics.registerFont(TTFont('HindSiliguri-Bold', bold_path))
            registered.add('HindSiliguri-Bold')
        if 'HindSiliguri' in registered:
            bold_name = 'HindSiliguri-Bold' if 'HindSiliguri-Bold' in registered else 'HindSiliguri'
            _REGISTERED_PDF_FONTS = ('HindSiliguri', bold_name)
            return _REGISTERED_PDF_FONTS
    except Exception:
        pass
    _REGISTERED_PDF_FONTS = ('Helvetica', 'Helvetica-Bold')
    return _REGISTERED_PDF_FONTS


def generate_petition_pdf(issue):
    """
    Builds and returns bytes of an official civic memorandum PDF for an issue.
    """
    font_regular, font_bold = _get_pdf_fonts()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=36,
        bottomMargin=36,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        'GovTitle',
        parent=styles['Heading1'],
        fontName=font_bold,
        fontSize=13,
        leading=17,
        alignment=1,
        textColor=colors.HexColor('#0f172a'),
        spaceAfter=2,
    )

    sub_title_style = ParagraphStyle(
        'GovSubTitle',
        parent=styles['Normal'],
        fontName=font_regular,
        fontSize=9,
        leading=13,
        alignment=1,
        textColor=colors.HexColor('#334155'),
        spaceAfter=12,
    )

    ref_style = ParagraphStyle(
        'RefStyle',
        parent=styles['Normal'],
        fontName=font_bold,
        fontSize=9,
        leading=13,
        textColor=colors.HexColor('#1e293b'),
    )

    recipient_style = ParagraphStyle(
        'RecipientStyle',
        parent=styles['Normal'],
        fontName=font_regular,
        fontSize=9,
        leading=14,
        textColor=colors.HexColor('#0f172a'),
    )

    subject_style = ParagraphStyle(
        'SubjectStyle',
        parent=styles['Normal'],
        fontName=font_bold,
        fontSize=10,
        leading=15,
        textColor=colors.HexColor('#0f172a'),
        spaceBefore=8,
        spaceAfter=8,
    )

    body_style = ParagraphStyle(
        'BodyDark',
        parent=styles['Normal'],
        fontName=font_regular,
        fontSize=9,
        leading=14,
        textColor=colors.HexColor('#1e293b'),
        spaceAfter=6,
    )

    cell_bold = ParagraphStyle(
        'CellBold',
        parent=styles['Normal'],
        fontName=font_bold,
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor('#1e293b'),
    )

    cell_normal = ParagraphStyle(
        'CellNormal',
        parent=styles['Normal'],
        fontName=font_regular,
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor('#334155'),
    )

    story = []

    # 1. Official Header
    story.append(Paragraph(_("PEOPLE'S REPUBLIC OF BANGLADESH"), title_style))
    story.append(Paragraph(
        f"{_('CIVIC INFRASTRUCTURE GRIEVANCE PETITION & OFFICIAL MEMORANDUM')}<br/>"
        f"{_('Framed under Local Government Act 2009 & Right to Information (RTI) Act 2009 (Sec. 8)')}",
        sub_title_style,
    ))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#0284c7'), spaceAfter=10))

    # 2. Reference & Date
    ward = issue.ward
    ward_num = ward.ward_number if ward else _("Ward-Unassigned")
    ward_name = ward.name if ward else _("General Ward")
    city_corp = ward.city_corporation if ward else _("Faridpur Municipality")

    current_date = timezone.now().strftime("%Y-%m-%d")
    memo_ref = f"MEMO/FMC-BD/{timezone.now().year}/{str(ward_num).replace(' ', '')}/{issue.id:04d}"

    header_table_data = [[
        Paragraph(f"{_('Memorandum Ref')}: {memo_ref}", ref_style),
        Paragraph(f"{_('Date')}: {current_date}", ParagraphStyle('RightDate', parent=ref_style, alignment=2)),
    ]]
    header_table = Table(header_table_data, colWidths=[330, 202])
    header_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(header_table)
    story.append(Spacer(1, 8))

    # 3. Addressed Authority
    recipient_text = (
        f"{_('TO:')}<br/>"
        f"1. {_('The Honorable Ward Councillor')}, {ward_num} ({ward_name})<br/>"
        f"2. {_('The Chief Executive Officer / Executive Engineer')}<br/>"
        f"   {city_corp}, {_('Faridpur, Bangladesh')}"
    )
    story.append(Paragraph(recipient_text, recipient_style))
    story.append(Spacer(1, 8))

    # 4. Subject
    subject_text = f"{_('SUBJECT:')} {_('URGENT CITIZEN PETITION FOR INFRASTRUCTURE REPAIR')} — {issue.title} (#{issue.id})"
    story.append(Paragraph(subject_text, subject_style))

    # 5. Formal Preamble
    preamble = _(
        "Respectfully submitted on behalf of the residents and commuters of %(ward_num)s (%(ward_name)s). "
        "Under the Local Government Act 2009, the municipal authority is mandated to maintain public roads, "
        "bridges, drainage, sanitation, and streetlighting. This grievance has been documented and endorsed by "
        "%(upvotes)s citizen votes."
    ) % {'ward_num': ward_num, 'ward_name': ward_name, 'upvotes': issue.upvotes_count}
    story.append(Paragraph(preamble, body_style))
    story.append(Spacer(1, 6))

    # 6. Structured Metadata Table
    dept_name = issue.department.name if issue.department else _("Engineering & Public Works")
    verification_badge = f"{issue.verification_status}"
    if issue.camera_make or issue.camera_model:
        verification_badge += f" ({issue.camera_make} {issue.camera_model})"

    table_data = [
        [Paragraph(_("Complaint ID"), cell_bold), Paragraph(f"#{issue.id}", cell_normal),
         Paragraph(_("Category"), cell_bold), Paragraph(str(issue.category), cell_normal)],
        [Paragraph(_("Severity Level"), cell_bold), Paragraph(f"<font color='#dc2626'>{issue.severity}</font>", cell_normal),
         Paragraph(_("Status"), cell_bold), Paragraph(str(issue.status), cell_normal)],
        [Paragraph(_("Jurisdiction Ward"), cell_bold), Paragraph(f"{ward_num} - {ward_name}", cell_normal),
         Paragraph(_("Responsible Dept"), cell_bold), Paragraph(str(dept_name), cell_normal)],
        [Paragraph(_("Street Location"), cell_bold), Paragraph(issue.address or _("Address not specified"), cell_normal),
         Paragraph(_("GPS Coordinates"), cell_bold), Paragraph(f"Lat: {issue.latitude:.5f}, Lng: {issue.longitude:.5f}", cell_normal)],
        [Paragraph(_("Citizen Upvotes"), cell_bold), Paragraph(f"{issue.upvotes_count}", cell_normal),
         Paragraph(_("Image Verification"), cell_bold), Paragraph(verification_badge, cell_normal)],
        [Paragraph(_("Date Reported"), cell_bold), Paragraph(issue.created_at.strftime('%Y-%m-%d %H:%M BDST'), cell_normal),
         Paragraph(_("Escalation Tier"), cell_bold), Paragraph(_("Statutory Petition"), cell_normal)],
    ]

    meta_table = Table(table_data, colWidths=[110, 156, 110, 156])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cbd5e1')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f1f5f9')),
        ('BACKGROUND', (2, 0), (2, -1), colors.HexColor('#f1f5f9')),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # 7. Grievance Description & Evidence
    story.append(Paragraph(_("DETAILED HAZARD DESCRIPTION:"), cell_bold))
    story.append(Paragraph(issue.description, body_style))
    story.append(Spacer(1, 6))

    if issue.photo:
        try:
            with issue.photo.open('rb') as photo_file:
                photo_buffer = io.BytesIO(photo_file.read())
            img = RLImage(photo_buffer, width=3.8 * inch, height=2.2 * inch)
            photo_table = Table([[
                img,
                Paragraph(
                    f"{_('PHOTOGRAPHIC EVIDENCE SUBMISSION')}<br/><br/>"
                    f"• {_('Status')}: {issue.verification_status}<br/>"
                    f"• {_('Captured On')}: {issue.created_at.strftime('%Y-%m-%d %H:%M')}<br/>"
                    f"• {_('GPS Tag')}: {issue.latitude:.4f}°N, {issue.longitude:.4f}°E<br/>"
                    f"• {_('Tamper-evident municipal grievance record.')}",
                    cell_normal,
                )
            ]], colWidths=[240, 292])
            photo_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
                ('PADDING', (0, 0), (-1, -1), 6),
            ]))
            story.append(photo_table)
            story.append(Spacer(1, 8))
        except Exception:
            pass

    # 8. Formal Demands
    demands_text = (
        f"{_('STATUTORY DEMAND & REQUIRED ACTIONS:')}<br/>"
        f"1. {_('On-Site Inspection: Conduct municipal engineering inspection within 7 business days.')}<br/>"
        f"2. {_('Official Work Order: Dispatch repair crew and update public status to In Progress.')}<br/>"
        f"3. {_('Right to Information (RTI): Citizens reserve the right to file an inquiry under Section 8 of the RTI Act 2009 if delayed beyond 14 business days.')}<br/>"
        f"4. {_('Resolution Proof: Upload photographic proof of completed repair to the public portal.')}"
    )
    story.append(Paragraph(demands_text, body_style))
    story.append(Spacer(1, 14))

    # 9. Signatures Block
    sig_data = [[
        Paragraph(f"____________________________<br/>{_('Citizen Representative Delegation')}<br/>Fix My City", cell_normal),
        Paragraph(f"____________________________<br/>{_('Received by Ward Office')}<br/>{_('Seal & Date of Acceptance')}", ParagraphStyle('RightSig', parent=cell_normal, alignment=2)),
    ]]
    sig_table = Table(sig_data, colWidths=[266, 266])
    sig_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(KeepTogether(sig_table))

    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
