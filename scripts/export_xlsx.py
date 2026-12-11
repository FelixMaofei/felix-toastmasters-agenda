#!/usr/bin/env python3
"""Export confirmed agenda facts to a clean, formula-powered A4 Excel workbook."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


class XlsxUnavailableError(RuntimeError):
    """Raised when openpyxl is not installed in the current Python environment."""


SECTION_LABELS = {
    "opening": ("开场", "Opening"),
    "first_half": ("上半场", "First Half"),
    "second_half": ("下半场", "Second Half"),
    "closing": ("收尾", "Closing"),
}

NAVY = "004165"
NAVY_DEEP = "00314D"
MAROON = "772432"
GOLD = "D6A82D"
INK = "142C3D"
MUTED = "5F7180"
WARM = "FAF6ED"
WASH = "F3F6F7"
FEATURE_WASH = "FBF4F3"
LINE = "C9D3D9"
WHITE = "FFFFFF"


def openpyxl_available() -> bool:
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        return False
    return True


def _localize(zh: str, en: str, language: str) -> str:
    if language == "en":
        return en
    if language == "bilingual":
        return f"{zh} / {en}"
    return zh


def _section_label(section: object, language: str) -> str:
    key = str(section or "").strip()
    pair = SECTION_LABELS.get(key)
    return _localize(pair[0], pair[1], language) if pair else key


def _parse_start_time(value: object) -> dt.time:
    text = str(value or "19:30").strip()
    match = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text)
    if not match:
        return dt.time(19, 30)
    hour = int(match.group(1)) % 24
    minute = int(match.group(2)) % 60
    second = int(match.group(3) or 0) % 60
    return dt.time(hour, minute, second)


def _display_width(text: str) -> int:
    total = 0
    for ch in text:
        total += 2 if ord(ch) > 127 else 1
    return total


def _estimate_lines(text: str, col_chars: int) -> int:
    if not text:
        return 1
    lines = 0
    for paragraph in text.splitlines():
        width = _display_width(paragraph)
        lines += max(1, math.ceil(width / max(1, col_chars)))
    return max(1, lines)


def _is_seq(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _number_or_zero(value: object) -> int | float:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() else number
    try:
        number = float(str(value).strip())
        return int(number) if number.is_integer() else number
    except ValueError:
        return 0


def export_agenda_xlsx(
    computed: Mapping[str, Any],
    output_path: Path,
    *,
    skill_dir: Path | None = None,
) -> Path:
    """Create a print-ready, editable A4 Excel agenda with live time formulas."""

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise XlsxUnavailableError(
            "openpyxl is not installed; skipping Excel export"
        ) from exc

    club = computed.get("club", {}) if isinstance(computed.get("club"), Mapping) else {}
    meeting = (
        computed.get("meeting", {})
        if isinstance(computed.get("meeting"), Mapping)
        else {}
    )
    summary = (
        computed.get("computed", {})
        if isinstance(computed.get("computed"), Mapping)
        else {}
    )
    timeline = computed.get("timeline", []) if _is_seq(computed.get("timeline")) else []
    backstage = (
        computed.get("backstage", []) if _is_seq(computed.get("backstage")) else []
    )
    support_blocks = (
        computed.get("support_blocks", [])
        if _is_seq(computed.get("support_blocks"))
        else []
    )

    language = str(club.get("language", "zh")).strip() or "zh"
    has_pathways = any(
        isinstance(item, Mapping) and str(item.get("pathways", "")).strip()
        for item in timeline
    )

    wb = Workbook()
    ws = wb.active
    ws.title = _localize("例会议程", "Agenda", language)[:31]
    ws.views.sheetView[0].showGridLines = False

    # Column layout
    if has_pathways:
        col_widths = [10, 10, 42, 16, 13, 10, 10]
        dur_col_idx = 6
        trans_col_idx = 7
        activity_chars = 40
    else:
        col_widths = [10, 10, 48, 18, 11, 10]
        dur_col_idx = 5
        trans_col_idx = 6
        activity_chars = 46
    total_cols = len(col_widths)
    last_col = get_column_letter(total_cols)
    dur_col = get_column_letter(dur_col_idx)
    trans_col = get_column_letter(trans_col_idx)

    for idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    font_name = "Microsoft YaHei" if language != "en" else "Calibri"
    thin_side = Side(style="thin", color=LINE)
    gold_side = Side(style="medium", color=GOLD)
    navy_side = Side(style="medium", color=NAVY)
    grid_border = Border(
        left=thin_side, right=thin_side, top=thin_side, bottom=thin_side
    )
    row_border = Border(bottom=thin_side, left=thin_side, right=thin_side)

    fill_navy = PatternFill("solid", fgColor=NAVY)
    fill_navy_deep = PatternFill("solid", fgColor=NAVY_DEEP)
    fill_warm = PatternFill("solid", fgColor=WARM)
    fill_wash = PatternFill("solid", fgColor=WASH)
    fill_feature = PatternFill("solid", fgColor=FEATURE_WASH)
    fill_white = PatternFill("solid", fgColor=WHITE)

    # Top title banner (Rows 1-3)
    club_name = str(club.get("name", "")).strip()
    number = str(meeting.get("number", "")).strip()
    if language == "en":
        title_line = f"Meeting {number} Agenda" if number else "Club Meeting Agenda"
    elif language == "bilingual":
        title_line = (
            f"第 {number} 期例会议程 / Meeting {number} Agenda"
            if number
            else "例会议程 / Club Meeting Agenda"
        )
    else:
        title_line = f"第 {number} 期例会议程" if number else "例会议程"
    theme = str(meeting.get("theme", "")).strip()

    ws.merge_cells(f"A1:{last_col}1")
    ws.merge_cells(f"A2:{last_col}2")
    ws.merge_cells(f"A3:{last_col}3")

    for r in (1, 2, 3):
        for c in range(1, total_cols + 1):
            ws.cell(r, c).fill = fill_navy

    c1 = ws.cell(1, 1, club_name)
    c1.font = Font(name=font_name, size=11, bold=True, color="F8DC72")
    c1.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 20

    c2 = ws.cell(2, 1, title_line)
    c2.font = Font(name=font_name, size=16, bold=True, color=WHITE)
    c2.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 28

    theme_prefix = _localize("主题：", "Theme: ", language) if theme else ""
    c3 = ws.cell(3, 1, f"{theme_prefix}{theme}" if theme else "")
    c3.font = Font(name=font_name, size=10, italic=True, color="E6EEF3")
    c3.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 18 if theme else 6

    # Optional official logo in top-left if Pillow is available
    root = (skill_dir or Path(__file__).resolve().parent.parent).resolve()
    logo_path = root / "assets" / "toastmasters-logo.png"
    logo_b64_path = root / "assets" / "toastmasters-logo.png.b64.txt"
    if logo_path.is_file() or logo_b64_path.is_file():
        try:
            import base64
            import io
            from openpyxl.drawing.image import Image as XLImage

            if logo_path.is_file():
                logo_source: Any = str(logo_path)
            else:
                raw = base64.b64decode(
                    "".join(logo_b64_path.read_text(encoding="ascii").split())
                )
                logo_source = io.BytesIO(raw)
            logo = XLImage(logo_source)
            scale = min(58 / logo.width, 48 / logo.height)
            logo.width *= scale
            logo.height *= scale
            ws.add_image(logo, "A1")
        except Exception:
            pass

    # Metadata bar (Rows 4-5)
    start_str = str(summary.get("start", meeting.get("start", ""))).strip()
    end_str = str(summary.get("final_end", meeting.get("end", ""))).strip()
    time_range = f"{start_str}-{end_str}" if start_str or end_str else ""
    location = str(meeting.get("location", club.get("default_location", ""))).strip()
    word_of_day = str(meeting.get("word_of_day", "")).strip()
    manager = str(meeting.get("manager", "")).strip()

    meta_pairs_row4 = [
        (_localize("日期", "Date", language), str(meeting.get("date", "")).strip()),
        (_localize("时间", "Time", language), time_range),
        (_localize("会议经理", "Manager", language), manager),
    ]
    meta_pairs_row5 = [
        (_localize("地点", "Location", language), location),
        (_localize("今日一词", "Word of the Day", language), word_of_day),
    ]

    ws.merge_cells("A4:B4")
    ws.cell(4, 1, f"{meta_pairs_row4[0][0]}：{meta_pairs_row4[0][1]}")
    ws.merge_cells("C4:D4")
    ws.cell(4, 3, f"{meta_pairs_row4[1][0]}：{meta_pairs_row4[1][1]}")
    ws.merge_cells(f"E4:{last_col}4")
    ws.cell(4, 5, f"{meta_pairs_row4[2][0]}：{meta_pairs_row4[2][1]}")

    ws.merge_cells("A5:D5")
    ws.cell(5, 1, f"{meta_pairs_row5[0][0]}：{meta_pairs_row5[0][1]}")
    ws.merge_cells(f"E5:{last_col}5")
    ws.cell(5, 5, f"{meta_pairs_row5[1][0]}：{meta_pairs_row5[1][1]}")

    for r in (4, 5):
        ws.row_dimensions[r].height = 20
        for c in range(1, total_cols + 1):
            cell = ws.cell(r, c)
            cell.fill = fill_wash
            cell.font = Font(
                name=font_name,
                size=9.5,
                bold=(r == 5 and c >= 5),
                color=MAROON if (r == 5 and c >= 5) else INK,
            )
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = Border(
                top=gold_side if r == 4 else thin_side,
                bottom=gold_side if r == 5 else thin_side,
                left=thin_side,
                right=thin_side,
            )

    ws.row_dimensions[6].height = 6

    # Table Header (Row 7)
    header_row = 7
    headers = [
        _localize("开始", "Start", language),
        _localize("结束", "End", language),
        _localize("会议流程", "Meeting Flow", language),
        _localize("负责人", "Owner", language),
    ]
    if has_pathways:
        headers.append("Pathways")
    headers.extend(
        [
            _localize("时长(分)", "Min", language),
            _localize("转场(分)", "Trans.", language),
        ]
    )
    ws.row_dimensions[header_row].height = 22
    for idx, label in enumerate(headers, start=1):
        cell = ws.cell(header_row, idx, label)
        cell.fill = fill_navy_deep
        cell.font = Font(name=font_name, size=9.5, bold=True, color=WHITE)
        cell.alignment = Alignment(
            horizontal="center" if idx not in (3,) else "left",
            vertical="center",
        )
        cell.border = grid_border

    # Timeline rows with LIVE Excel formulas
    current_row = header_row + 1
    first_item_row: int | None = None
    last_item_row: int | None = None
    prev_item_row: int | None = None
    last_section: str | None = None
    start_clock = _parse_start_time(start_str)

    for item in timeline:
        if not isinstance(item, Mapping):
            continue
        section = str(item.get("section", "")).strip()
        if section and section != last_section:
            ws.merge_cells(f"A{current_row}:{last_col}{current_row}")
            sec_cell = ws.cell(current_row, 1, _section_label(section, language))
            sec_cell.font = Font(name=font_name, size=9.5, bold=True, color=NAVY_DEEP)
            sec_cell.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[current_row].height = 19
            for c in range(1, total_cols + 1):
                cell = ws.cell(current_row, c)
                cell.fill = fill_warm
                cell.border = Border(
                    top=thin_side, bottom=thin_side, left=thin_side, right=thin_side
                )
            last_section = section
            current_row += 1

        if first_item_row is None:
            first_item_row = current_row
        last_item_row = current_row

        label = str(item.get("label", "")).strip()
        details = item.get("details", [])
        detail_text = (
            " · ".join(str(d).strip() for d in details if str(d).strip())
            if _is_seq(details)
            else str(details or "").strip()
        )
        activity_text = f"{label}\n{detail_text}" if detail_text else label
        owner = str(item.get("owner", "")).strip()
        duration = _number_or_zero(item.get("duration", 0))
        transition = _number_or_zero(item.get("transition_after", 0))
        is_special = str(item.get("type", "")) == "special"
        row_fill = fill_feature if is_special else fill_white

        # Col A: Start time (literal time on first item, live formula afterwards)
        c_start = ws.cell(current_row, 1)
        if prev_item_row is None:
            c_start.value = start_clock
        else:
            c_start.value = f"=B{prev_item_row}+{trans_col}{prev_item_row}/1440"
        c_start.number_format = "hh:mm"
        c_start.font = Font(name=font_name, size=9.5, bold=True, color=MAROON)
        c_start.alignment = Alignment(horizontal="center", vertical="center")

        # Col B: End time (live formula supporting 0.5-min increments!)
        c_end = ws.cell(current_row, 2, f"=A{current_row}+{dur_col}{current_row}/1440")
        c_end.number_format = "hh:mm"
        c_end.font = Font(name=font_name, size=9, color=MUTED)
        c_end.alignment = Alignment(horizontal="center", vertical="center")

        # Col C: Activity
        c_act = ws.cell(current_row, 3, activity_text)
        c_act.font = Font(
            name=font_name,
            size=9.5,
            bold=is_special,
            color=NAVY_DEEP if is_special else INK,
        )
        c_act.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        # Col D: Owner
        c_own = ws.cell(current_row, 4, owner)
        c_own.font = Font(name=font_name, size=9.5, bold=is_special, color=INK)
        c_own.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        if has_pathways:
            c_pw = ws.cell(current_row, 5, str(item.get("pathways", "")).strip())
            c_pw.font = Font(name=font_name, size=8.5, color=MUTED)
            c_pw.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        # Duration & Transition columns (editable numeric cells!)
        c_dur = ws.cell(current_row, dur_col_idx, duration)
        c_dur.number_format = "0.#"
        c_dur.font = Font(
            name=font_name,
            size=9.5,
            bold=is_special,
            color=MAROON if is_special else INK,
        )
        c_dur.alignment = Alignment(horizontal="center", vertical="center")

        c_tr = ws.cell(current_row, trans_col_idx, transition)
        c_tr.number_format = "0.#"
        c_tr.font = Font(name=font_name, size=8.5, color=MUTED)
        c_tr.alignment = Alignment(horizontal="center", vertical="center")

        for c in range(1, total_cols + 1):
            ws.cell(current_row, c).fill = row_fill
            ws.cell(current_row, c).border = row_border

        est_lines = max(
            _estimate_lines(activity_text, activity_chars),
            _estimate_lines(owner, 14),
        )
        ws.row_dimensions[current_row].height = max(18, 14 * est_lines + 5)

        prev_item_row = current_row
        current_row += 1

    # Summary row with live Excel SUM & total closure formulas
    if first_item_row is not None and last_item_row is not None:
        sum_row = current_row
        ws.cell(sum_row, 1, _localize("预计结束", "Est. End", language)).font = Font(
            name=font_name, size=9, bold=True, color=WHITE
        )
        ws.cell(sum_row, 1).alignment = Alignment(horizontal="center", vertical="center")

        c_final = ws.cell(sum_row, 2, f"=B{last_item_row}")
        c_final.number_format = "hh:mm"
        c_final.font = Font(name=font_name, size=9.5, bold=True, color="F8DC72")
        c_final.alignment = Alignment(horizontal="center", vertical="center")

        ws.merge_cells(f"C{sum_row}:{get_column_letter(dur_col_idx - 1)}{sum_row}")
        c_sum_lbl = ws.cell(
            sum_row,
            3,
            f'="{_localize("时间闭环（环节＋转场合计）：", "Time Total (Items + Transitions): ", language)}"&({dur_col}{sum_row}+{trans_col}{sum_row})&" min"',
        )
        c_sum_lbl.font = Font(name=font_name, size=9.5, bold=True, color=WHITE)
        c_sum_lbl.alignment = Alignment(horizontal="right", vertical="center")

        c_sum_dur = ws.cell(sum_row, dur_col_idx, f"=SUM({dur_col}{first_item_row}:{dur_col}{last_item_row})")
        c_sum_dur.number_format = "0.#"
        c_sum_dur.font = Font(name=font_name, size=9.5, bold=True, color="F8DC72")
        c_sum_dur.alignment = Alignment(horizontal="center", vertical="center")

        c_sum_tr = ws.cell(sum_row, trans_col_idx, f"=SUM({trans_col}{first_item_row}:{trans_col}{last_item_row})")
        c_sum_tr.number_format = "0.#"
        c_sum_tr.font = Font(name=font_name, size=9.5, bold=True, color="F8DC72")
        c_sum_tr.alignment = Alignment(horizontal="center", vertical="center")

        ws.row_dimensions[sum_row].height = 22
        for c in range(1, total_cols + 1):
            ws.cell(sum_row, c).fill = fill_navy_deep
            ws.cell(sum_row, c).border = grid_border
        current_row += 1

        # Helpful one-line formula tip for beginners
        ws.merge_cells(f"A{current_row}:{last_col}{current_row}")
        tip = ws.cell(
            current_row,
            1,
            _localize(
                "提示：直接修改任意行的「时长(分)」或「转场(分)」，下方所有开始/结束时间与总时长会自动重算。",
                "Tip: Edit any Duration or Trans. cell and all timestamps and totals recalculate automatically.",
                language,
            ),
        )
        tip.font = Font(name=font_name, size=8.5, italic=True, color=MUTED)
        tip.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[current_row].height = 17
        current_row += 1

    # Backstage & Support Info blocks
    extra_sections: list[tuple[str, list[str]]] = []
    if backstage:
        parts = []
        for entry in backstage:
            if not isinstance(entry, Mapping):
                continue
            role_lbl = str(entry.get("label", entry.get("role", ""))).strip()
            person = str(entry.get("person", entry.get("name", ""))).strip()
            if role_lbl or person:
                parts.append(f"{role_lbl}：{person}" if role_lbl else person)
        if parts:
            extra_sections.append(
                (_localize("幕后团队", "Backstage Team", language), [" ｜ ".join(parts)])
            )

    for block in support_blocks:
        if not isinstance(block, Mapping):
            continue
        title = str(block.get("title", "")).strip()
        kind = str(block.get("kind", block.get("type", ""))).strip()
        lines: list[str] = []
        if kind in {"pairs", "timing"}:
            entries = block.get("entries", [])
            if _is_seq(entries):
                row_strs = []
                for entry in entries:
                    if not isinstance(entry, Mapping):
                        continue
                    k = str(entry.get("label", entry.get("role", ""))).strip()
                    v = str(entry.get("value", entry.get("name", ""))).strip()
                    if k or v:
                        row_strs.append(f"{k}：{v}" if k else v)
                if block.get("id") == "officers" and row_strs:
                    lines.append(" ｜ ".join(row_strs))
                else:
                    lines.extend(row_strs)
        elif kind in {"prose", "bullets", "list", "text", "custom"}:
            raw_lines = block.get("lines", [])
            if _is_seq(raw_lines):
                lines.extend(str(x).strip() for x in raw_lines if str(x).strip())
        elif kind in {"image", "qr"}:
            alt = str(block.get("alt", title)).strip()
            if alt:
                lines.append(f"[{alt}]")
        if title and lines:
            extra_sections.append((title, lines))

    if extra_sections:
        ws.row_dimensions[current_row].height = 6
        current_row += 1
        for title, lines in extra_sections:
            ws.merge_cells(f"A{current_row}:{last_col}{current_row}")
            th = ws.cell(current_row, 1, f"● {title}")
            th.font = Font(name=font_name, size=9.5, bold=True, color=NAVY_DEEP)
            th.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[current_row].height = 18
            for c in range(1, total_cols + 1):
                ws.cell(current_row, c).fill = fill_wash
                ws.cell(current_row, c).border = Border(top=navy_side, bottom=thin_side)
            current_row += 1

            body_text = "\n".join(lines)
            ws.merge_cells(f"A{current_row}:{last_col}{current_row}")
            tb = ws.cell(current_row, 1, body_text)
            tb.font = Font(name=font_name, size=9, color=INK)
            tb.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            est = _estimate_lines(body_text, 92)
            ws.row_dimensions[current_row].height = max(18, 14 * est + 4)
            for c in range(1, total_cols + 1):
                ws.cell(current_row, c).border = Border(bottom=thin_side)
            current_row += 1

    # A4 portrait one-page print configuration
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = 0.35
    ws.page_margins.right = 0.35
    ws.page_margins.top = 0.35
    ws.page_margins.bottom = 0.35
    ws.page_margins.header = 0.15
    ws.page_margins.footer = 0.15

    output_path = output_path.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_computed", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        computed = json.loads(
            args.input_computed.expanduser().resolve().read_text(encoding="utf-8")
        )
        saved = export_agenda_xlsx(computed, args.output)
    except XlsxUnavailableError as exc:
        print(
            json.dumps(
                {"ok": False, "error_code": "openpyxl_missing", "errors": [str(exc)]},
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(
            json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        return 2
    print(json.dumps({"ok": True, "xlsx": str(saved)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
