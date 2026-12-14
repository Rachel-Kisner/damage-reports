import os
import time
import uuid
from collections.abc import Mapping
from html import escape
from pathlib import Path

from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)


PACKAGE_DIRECTORY = (
    Path(__file__).resolve().parents[2]
    / "generated"
    / "return-home-packages"
)
FONT_ENVIRONMENT_VARIABLE = "RETURN_HOME_PACKAGE_FONT"


def _find_hebrew_font() -> Path:
    candidates = []
    configured_font = os.environ.get(FONT_ENVIRONMENT_VARIABLE)
    if configured_font:
        candidates.append(Path(configured_font))

    candidates.extend(
        [
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansHebrew-Regular.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/msttcorefonts/Arial.ttf"),
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "No Hebrew-capable TrueType font found. Set "
        f"{FONT_ENVIRONMENT_VARIABLE} to a Hebrew-capable .ttf font."
    )


def _rtl_paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    # Order the text right-to-left first and only then escape it, so the
    # escaping (e.g. of quote marks in 'דו"ח') is not broken by the reordering.
    return Paragraph(escape(get_display(text, base_dir="R"), quote=False), style)


def generate_return_home_package_pdf(report: Mapping[str, object]) -> Path:
    font_path = _find_hebrew_font()
    pdfmetrics.registerFont(TTFont("ReturnHomeHebrew", str(font_path)))

    PACKAGE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    output_path = PACKAGE_DIRECTORY / f"return-home-package-{uuid.uuid4().hex}.pdf"

    time.sleep(1)

    stylesheet = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReturnHomeTitle",
        parent=stylesheet["Title"],
        fontName="ReturnHomeHebrew",
        fontSize=20,
        leading=28,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#15324b"),
        spaceAfter=12,
    )
    heading_style = ParagraphStyle(
        "ReturnHomeHeading",
        parent=stylesheet["Heading2"],
        fontName="ReturnHomeHebrew",
        fontSize=13,
        leading=20,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#15324b"),
        spaceBefore=8,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "ReturnHomeBody",
        parent=stylesheet["BodyText"],
        fontName="ReturnHomeHebrew",
        fontSize=12,
        leading=19,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#202a32"),
        spaceAfter=5,
    )
    statement_style = ParagraphStyle(
        "ReturnHomeStatement",
        parent=body_style,
        alignment=TA_CENTER,
        fontSize=13,
        leading=20,
        spaceBefore=16,
    )
    declaration_style = ParagraphStyle(
        "ReturnHomeDeclaration",
        parent=title_style,
        fontSize=19,
        leading=27,
        textColor=colors.HexColor("#176b43"),
        spaceBefore=18,
    )

    rehabilitation_status = (
        "תהליך שיקום הסתיים"
        if report["status"] == "REHABILITATION_COMPLETED"
        else "מבנה בתהליך שיקום"
    )
    details = [
        ("מספר מבנה", str(report["id"])),
        ("כתובת", str(report["address"])),
        ("מספר דירות", str(report["apartmentCount"])),
        ("סטטוס זכאות", "בדיקת הזכאות הושלמה"),
        ("מידע הנדסי", 'קיים דו"ח מהנדס'),
        ("סטטוס בקשת תקציב", "קיימת בקשת תקציב"),
        ("סטטוס שיקום", rehabilitation_status),
    ]

    story = [
        Spacer(1, 24),
        _rtl_paragraph("מדינת ישראל | תיק אכלוס מחדש", title_style),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#9aadb9")),
        Spacer(1, 20),
        _rtl_paragraph("אישור זכאות לאכלוס מחדש", heading_style),
        Spacer(1, 8),
    ]
    story.extend(
        _rtl_paragraph(f"{label}: {value}", body_style)
        for label, value in details
    )
    story.extend(
        [
            Spacer(1, 20),
            HRFlowable(
                width="100%",
                thickness=0.8,
                color=colors.HexColor("#9aadb9"),
            ),
            _rtl_paragraph(
                "המבנה עומד בתנאים הנדרשים לצורך חזרת דיירים לביתם",
                statement_style,
            ),
            _rtl_paragraph("ניתן לאכלוס מחדש", declaration_style),
        ]
    )

    document = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        rightMargin=55,
        leftMargin=55,
        topMargin=48,
        bottomMargin=48,
        title="Return Home Package",
    )
    document.build(story)
    return output_path
