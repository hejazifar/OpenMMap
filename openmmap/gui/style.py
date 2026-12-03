"""Visual themes and per-topic style resolution."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from PySide6.QtGui import QColor, QFont


@dataclass(frozen=True)
class LevelStyle:
    font_size: float
    bold: bool
    shape: str
    fill: str | None          # None -> no fill; "branch" -> tint of branch colour
    text: str
    border: str | None        # None -> branch colour
    pad_x: float
    pad_y: float
    max_width: float
    min_width: float


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    font_family: str
    central: LevelStyle
    main: LevelStyle
    sub: LevelStyle
    floating: LevelStyle
    callout: LevelStyle
    palette: tuple = field(default_factory=tuple)
    selection: str = "#1a73e8"
    relationship: str = "#6d5bd0"
    muted_text: str = "#6b7280"


_FONT = "Segoe UI"

THEMES: dict[str, Theme] = {
    "Colorful": Theme(
        name="Colorful", background="#fbfbfd", font_family=_FONT,
        central=LevelStyle(17, True, "RoundedRectangle", "#2b3a55", "#ffffff", "#2b3a55", 22, 14, 300, 120),
        main=LevelStyle(12.5, True, "RoundedRectangle", "branch", "#1d2433", None, 13, 8, 260, 60),
        sub=LevelStyle(10.5, False, "Line", None, "#22272e", None, 6, 4, 240, 30),
        floating=LevelStyle(11.5, True, "RoundedRectangle", "#fff6d5", "#3d3a2a", "#c9a227", 12, 7, 240, 60),
        callout=LevelStyle(10.5, False, "Rectangle", "#fffbe6", "#3d3a2a", "#b5a35a", 9, 6, 220, 40),
        palette=("#e05a47", "#ee9a3a", "#cfa92e", "#4fa56a", "#2e98c7", "#5869d8",
                 "#9b5bc9", "#d0578e", "#2fa497", "#7f8b3c"),
    ),
    "Classic": Theme(
        name="Classic", background="#ffffff", font_family=_FONT,
        central=LevelStyle(16, True, "RoundedRectangle", "#dbe7f6", "#10233e", "#2f5d9a", 22, 14, 300, 120),
        main=LevelStyle(12, False, "RoundedRectangle", "#eef4fb", "#10233e", "#2f5d9a", 12, 7, 260, 60),
        sub=LevelStyle(10.5, False, "Line", None, "#1f2937", "#2f5d9a", 6, 4, 240, 30),
        floating=LevelStyle(11, False, "RoundedRectangle", "#fdf5d3", "#3d3a2a", "#b7952b", 12, 7, 240, 60),
        callout=LevelStyle(10, False, "Rectangle", "#fffbe6", "#3d3a2a", "#b5a35a", 9, 6, 220, 40),
        palette=("#2f5d9a",),
    ),
    "Dark": Theme(
        name="Dark", background="#1e2228", font_family=_FONT,
        central=LevelStyle(17, True, "RoundedRectangle", "#3b4c6b", "#ffffff", "#8fb3ff", 22, 14, 300, 120),
        main=LevelStyle(12.5, True, "RoundedRectangle", "#2a3038", "#eef1f5", None, 13, 8, 260, 60),
        sub=LevelStyle(10.5, False, "Line", None, "#d8dde5", None, 6, 4, 240, 30),
        floating=LevelStyle(11.5, True, "RoundedRectangle", "#3a3524", "#f5ecc8", "#c9a227", 12, 7, 240, 60),
        callout=LevelStyle(10.5, False, "Rectangle", "#36332a", "#f1e9cc", "#b5a35a", 9, 6, 220, 40),
        palette=("#ff7b6b", "#ffb35c", "#f2d35b", "#6fd08c", "#5cc2f2", "#8c9bff",
                 "#c58cf2", "#f27fb2", "#5fd3c4", "#b7c75a"),
        selection="#5ea1ff", relationship="#a99bff", muted_text="#9aa4b2",
    ),
    "Monochrome": Theme(
        name="Monochrome", background="#ffffff", font_family=_FONT,
        central=LevelStyle(16, True, "RoundedRectangle", "#f2f2f2", "#111111", "#222222", 22, 14, 300, 120),
        main=LevelStyle(12, True, "RoundedRectangle", "#ffffff", "#111111", "#444444", 12, 7, 260, 60),
        sub=LevelStyle(10.5, False, "Line", None, "#111111", "#666666", 6, 4, 240, 30),
        floating=LevelStyle(11, False, "Rectangle", "#fafafa", "#111111", "#888888", 12, 7, 240, 60),
        callout=LevelStyle(10, False, "Rectangle", "#ffffff", "#111111", "#999999", 9, 6, 220, 40),
        palette=("#555555",),
    ),
}
DEFAULT_THEME = "Colorful"


@dataclass
class TopicStyle:
    font: QFont
    text_color: QColor
    fill: QColor | None
    border: QColor | None
    shape: str
    pad_x: float
    pad_y: float
    max_width: float
    min_width: float
    branch: QColor          # colour of the branch lines leaving this topic


def tint(color: QColor, amount: float, background: QColor) -> QColor:
    """Blend ``color`` towards ``background`` (amount=1 -> background)."""
    return QColor(
        round(color.red() + (background.red() - color.red()) * amount),
        round(color.green() + (background.green() - color.green()) * amount),
        round(color.blue() + (background.blue() - color.blue()) * amount),
    )


def _luma(c: QColor) -> float:
    return (0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF())


def level_style(theme: Theme, topic, depth: int) -> LevelStyle:
    if depth == 0:
        return theme.central
    if topic.kind == "floating" and depth == 1:
        return theme.floating
    if topic.kind == "callout":
        return theme.callout
    if depth == 1:
        return theme.main
    return theme.sub


def resolve_style(theme: Theme, topic, depth: int, branch: QColor, box_subtopics: bool = False) -> TopicStyle:
    base = level_style(theme, topic, depth)
    boxed = box_subtopics and base is theme.sub
    if boxed:   # "subtopics as boxes": a light box instead of the underline
        base = replace(base, shape="RoundedRectangle", fill="branch", pad_x=9.0, pad_y=5.0, min_width=40.0)
    font = QFont(topic.font_name or theme.font_family)
    font.setPointSizeF(topic.font_size or base.font_size)
    bold = topic.bold
    font.setBold(base.bold if bold is None else bold)
    font.setItalic(bool(topic.italic))
    font.setUnderline(bool(topic.underline))
    font.setStrikeOut(bool(topic.strikethrough))

    line = QColor(topic.line_color) if topic.line_color else branch
    bg = QColor(theme.background)
    if topic.fill_color:
        fill = QColor(topic.fill_color)
    elif base.fill == "branch":
        if boxed:
            fill = tint(line, 0.9 if bg.lightness() > 128 else 0.8, bg)
        else:
            fill = tint(line, 0.82 if bg.lightness() > 128 else 0.75, bg)
    elif base.fill:
        fill = QColor(base.fill)
    else:
        fill = None
    if topic.line_color:
        border = QColor(topic.line_color)
    elif base.border:
        border = QColor(base.border)
    else:
        border = line
    if topic.text_color:
        text_color = QColor(topic.text_color)
    else:
        text_color = QColor(base.text)
        surface = fill if fill is not None else bg
        if abs(_luma(surface) - _luma(text_color)) < 0.45:   # keep text readable on custom fills
            text_color = QColor("#141414") if _luma(surface) > 0.5 else QColor("#ffffff")
    return TopicStyle(
        font=font,
        text_color=text_color,
        fill=fill,
        border=border,
        shape=topic.shape or base.shape,
        pad_x=base.pad_x,
        pad_y=base.pad_y,
        max_width=base.max_width,
        min_width=base.min_width,
        branch=line,
    )
