import asyncio
import html as html_lib
import io
import logging
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime
from typing import List, Dict, Tuple, Optional, Set
from urllib.parse import urljoin

import aiohttp
from selectolax.parser import HTMLParser
from sqlalchemy import create_engine, select, delete
from sqlalchemy.orm import Session

from core.config import config
from core.models import Lesson, TeacherCurriculum

TEACHER_URL = config.TEACHER_URL
BASE_URL = config.VYATSU_BASE_URL
HEADERS = config.HTTP_HEADERS

_OLD_VYATSU_BASE = "https://old.vyatsu.ru"
_VYATSU_HOST_RE = re.compile(r'^https?://(?:www\.)?vyatsu\.ru(?=[/?#]|$)', re.IGNORECASE)


def normalize_report_url(url: Optional[str]) -> Optional[str]:
    """Rewrites a teacher-report URL onto the working ``old.vyatsu.ru`` host.

    The catalog page emits absolute ``https://www.vyatsu.ru/reports/...``
    links, and ``www`` answers 404 for them, while ``old`` serves the same
    paths.  Only the host is replaced: the path, query and fragment survive.
    """
    if not url:
        return url
    return _VYATSU_HOST_RE.sub(_OLD_VYATSU_BASE, url.strip(), count=1)


def parse_period_dates(period_str: str) -> Tuple[Optional[date], Optional[date]]:
    """Parses 'c DD MM YYYY по DD MM YYYY' to (start_date, end_date)."""
    m = re.search(r'[cс]\s+(\d{2})\s+(\d{2})\s+(\d{4})\s+по\s+(\d{2})\s+(\d{2})\s+(\d{4})', period_str, re.IGNORECASE)
    if m:
        try:
            start_d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            end_d = date(int(m.group(6)), int(m.group(5)), int(m.group(4)))
            return start_d, end_d
        except ValueError:
            pass
    return None, None


def _report_primary_url(rep: Dict) -> Optional[str]:
    """Primary URL of a report: HTML first, then XML/XLS. None if the report has no links."""
    return rep.get("html_url") or rep.get("xml_url")


async def get_teacher_navigation_data() -> List[Dict]:
    """
    Scrapes the teacher occupancy main page to get the hierarchy:
    Institute -> Faculty -> Department -> Report Links (.html and .xls/.xlsx/.xml).
    """
    async with aiohttp.ClientSession(headers=HEADERS) as session:
        try:
            async with session.get(TEACHER_URL, timeout=30) as resp:
                if resp.status != 200:
                    logging.error(f"Failed to fetch teacher page: {resp.status}")
                    return []
                html = await resp.text()
        except Exception as e:
            logging.error(f"Error fetching teacher navigation: {e}")
            return []

    tree = HTMLParser(html)
    institutes = []

    for fak_div in tree.css('div.fak_name'):
        inst_name = fak_div.text(strip=True)

        current_inst = {
            "name": inst_name,
            "faculties": [{"name": "Все кафедры", "departments": []}]
        }
        institutes.append(current_inst)

        fak_id = fak_div.attributes.get('data-fak_id')
        block_content = tree.css_first(f"#fak_id_{fak_id}") if fak_id else None
        if not block_content:
            continue

        for kaf_div in block_content.css('div.kafPeriod'):
            dept_name = kaf_div.text(strip=True)

            kaf_period_id = kaf_div.attributes.get('data-kaf_period_id')
            list_period = None
            if kaf_period_id:
                list_period = block_content.css_first(f"#listPeriod_{kaf_period_id}") or tree.css_first(f"#listPeriod_{kaf_period_id}")

            reports = []
            if list_period:
                html_map: Dict[str, Tuple[str, str]] = {}
                xml_map: Dict[str, Tuple[str, str]] = {}
                for a in list_period.css('a[href]'):
                    href = a.attributes.get('href', '')
                    if not href:
                        continue
                    clean_href = href.split('?')[0]
                    base_name = clean_href.rsplit('.', 1)[0]
                    ext = clean_href.rsplit('.', 1)[1].lower() if '.' in clean_href else ''
                    link_text = a.text(strip=True)
                    full_url = urljoin(BASE_URL, href)
                    if ext in ('html', 'htm'):
                        html_map[base_name] = (link_text, full_url)
                    elif ext in ('xls', 'xml', 'xlsx'):
                        xml_map[base_name] = (link_text, full_url)

                for base in sorted(set(html_map.keys()) | set(xml_map.keys())):
                    h_entry = html_map.get(base)
                    x_entry = xml_map.get(base)
                    p_text = (h_entry[0] if h_entry else None) or (x_entry[0] if x_entry else "") or "Период"
                    h_url = normalize_report_url(h_entry[1]) if h_entry else None
                    x_url = normalize_report_url(
                        x_entry[1] if x_entry else urljoin(BASE_URL, base + '.xls')
                    )
                    primary_url = h_url or x_url

                    start_d, end_d = parse_period_dates(p_text)
                    reports.append({
                        "period": p_text,
                        "start_date": start_d.isoformat() if start_d else None,
                        "end_date": end_d.isoformat() if end_d else None,
                        "html_url": h_url,
                        "xml_url": x_url,
                        "url": primary_url,
                    })

            if reports:
                current_inst["faculties"][0]["departments"].append({
                    "name": dept_name,
                    "reports": reports
                })

    return institutes


def find_active_teacher_reports(nav_data: List[Dict], target_date: Optional[date] = None) -> List[Tuple[str, str]]:
    """Returns a list of (dept_name, report_url) for the specified or current active period."""
    if target_date is None:
        target_date = date.today()
    active_reports = []

    for inst in nav_data:
        for fac in inst.get("faculties", []):
            for dept in fac.get("departments", []):
                dept_name = dept.get("name", "")
                reports = dept.get("reports", [])
                if not reports:
                    continue

                selected_url = None
                for rep in reports:
                    s_str = rep.get("start_date")
                    e_str = rep.get("end_date")
                    if s_str and e_str:
                        try:
                            start_d = date.fromisoformat(s_str)
                            end_d = date.fromisoformat(e_str)
                            if start_d <= target_date <= end_d:
                                selected_url = _report_primary_url(rep)
                                break
                        except ValueError:
                            pass
                    else:
                        start_d, end_d = parse_period_dates(rep.get("period", ""))
                        if start_d and end_d and start_d <= target_date <= end_d:
                            selected_url = _report_primary_url(rep)
                            break

                if not selected_url and reports:
                    selected_url = _report_primary_url(reports[0])

                if selected_url:
                    active_reports.append((dept_name, selected_url))

    return active_reports


def parse_teacher_cell_entry(raw_line: str) -> Dict:
    """Parses a single line from a teacher report cell into structured components."""
    room_match = re.search(r'(\d{1,2}|ФОК|Гл\.[^\s_]*)\s*-\s*([^\s_]+)', raw_line)
    bld, aud = '', ''
    clean_line = raw_line
    if room_match:
        bld = room_match.group(1).strip()
        aud = room_match.group(2).strip(' _')
        clean_line = clean_line[:room_match.start()] + ' ' + clean_line[room_match.end():]

    clean_line = clean_line.strip(' _')

    type_pattern = r'\b(Лекция|Практическое занятие|Лабораторная работа|Семинар|Консультация|Дифференцированный зачет|Дифференцированный зачёт|Зачет|Зачёт|Экзамен|Курсовая работа|Курсовой проект)\b'
    m_type = re.search(type_pattern, clean_line, re.IGNORECASE)

    if m_type:
        subject = clean_line[:m_type.start()].strip(' ,')
        class_type = m_type.group(1).strip()
        rest = clean_line[m_type.end():].strip(' ,')
    else:
        m_grp = re.search(r'\b([А-Яа-яЁёA-Za-z]+-[0-9]{3,4})', clean_line)
        if m_grp:
            subject = clean_line[:m_grp.start()].strip(' ,')
            class_type = ''
            rest = clean_line[m_grp.start():].strip(' ,')
        else:
            subject = clean_line
            class_type = ''
            rest = ''

    parts = re.findall(r'([А-Яа-яЁёA-Za-z]+-[0-9]{3,4}(?:-[0-9]{2}-[0-9]{2})?)(?:,\s*(\d{1,2})\s*подгруппа)?', rest)
    groups_dict = {}
    for grp, sub in parts:
        if grp not in groups_dict:
            groups_dict[grp] = set()
        if sub:
            groups_dict[grp].add(int(sub))

    group_strs = []
    is_lecture = 'лек' in class_type.lower()
    for grp, subs in groups_dict.items():
        if not is_lecture and len(subs) == 1:
            group_strs.append(f'{grp} ({next(iter(subs))} подгр.)')
        else:
            group_strs.append(grp)

    return {
        'building': bld or None,
        'room': aud or None,
        'subject': subject or "Занятие",
        'class_type': class_type or None,
        'groups_str': ', '.join(group_strs) if group_strs else None
    }


# ================= ЕДИНАЯ 2D-СЕТКА ОТЧЁТА =================
# HTML, XLSX и XML SpreadsheetML сводятся к одной сетке List[List[str]].
# Ключевое: объединённые ячейки (rowspan/colspan/mergeCells/MergeAcross/MergeDown)
# разворачиваются во ВСЕ занимаемые позиции, чтобы ячейка пары не съезжала на
# столбец влево для строк, начиная со 2-й пары дня.

def _col_letters_to_idx(letters: str) -> int:
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch.upper()) - ord('A') + 1)
    return idx - 1


def _parse_cell_ref(ref: str) -> Tuple[int, int]:
    m = re.match(r'^([A-Za-z]+)(\d+)$', ref.strip())
    if not m:
        return 0, 0
    return int(m.group(2)) - 1, _col_letters_to_idx(m.group(1))


def _span_value(value: str, start_col: int, *, col: int, row_off: int = 0, col_off: int = 0) -> str:
    """
    Значение для позиции внутри объединения.

    Дата и интервал стоят в первых двух столбцах: их дублируем по вертикали
    (rowspan), чтобы каждая строка пары получила свой день.
    Всё остальное (именные столбцы преподавателей) заполняется только в
    верхней-левой ячейке — иначе занятие продублировалось бы соседям.
    """
    if row_off == 0 and col_off == 0:
        return value
    if col <= 1 and col_off == 0:
        return value
    return ""


def _html_to_grid(html: bytes | str) -> List[List[str]]:
    tree = HTMLParser(html)
    table = tree.css_first('table')
    if not table:
        return []

    occupied: Dict[Tuple[int, int], str] = {}
    max_row = 0
    max_col = 0

    for r_idx, tr in enumerate(table.css('tr')):
        c_idx = 0
        for cell in tr.css('td, th'):
            while (r_idx, c_idx) in occupied:
                c_idx += 1

            cell_html = cell.html or ""
            txt = re.sub(r'<br\s*/?>', '\n', cell_html, flags=re.IGNORECASE)
            txt = re.sub(r'<[^>]+>', '', txt)
            txt = html_lib.unescape(txt).replace('\xa0', ' ')
            lines = [line.strip() for line in txt.split('\n')]
            val = "\n".join(line for line in lines if line)

            try:
                rowspan = max(1, int(cell.attributes.get('rowspan') or 1))
            except ValueError:
                rowspan = 1
            try:
                colspan = max(1, int(cell.attributes.get('colspan') or 1))
            except ValueError:
                colspan = 1

            for dr in range(rowspan):
                for dc in range(colspan):
                    rr, cc = r_idx + dr, c_idx + dc
                    occupied[(rr, cc)] = _span_value(val, c_idx, col=cc, row_off=dr, col_off=dc)
                    if rr > max_row:
                        max_row = rr
                    if cc > max_col:
                        max_col = cc

            c_idx += colspan

    grid: List[List[str]] = []
    for r in range(max_row + 1):
        grid.append([occupied.get((r, c), "") for c in range(max_col + 1)])
    return grid


def _xlsx_to_grid(content: bytes) -> List[List[str]]:
    cells_map: Dict[Tuple[int, int], str] = {}
    max_row = 0
    max_col = 0

    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if si.tag.endswith("si"):
                    parts = [elem.text or "" for elem in si.iter() if elem.tag.endswith("}t") or elem.tag == "t"]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            return []

        ws_root = ET.fromstring(zf.read(sheet_names[0]))
        for elem in ws_root.iter():
            if elem.tag.endswith("}c") or elem.tag == "c":
                ref = elem.attrib.get("r")
                if not ref:
                    continue
                r_idx, c_idx = _parse_cell_ref(ref)
                c_type = elem.attrib.get("t", "")
                val = ""

                if c_type == "inlineStr":
                    val = "".join(t.text or "" for t in elem.iter() if t.tag.endswith("}t") or t.tag == "t")
                else:
                    v_node = next((ch for ch in elem if ch.tag.endswith("}v") or ch.tag == "v"), None)
                    if v_node is not None and v_node.text is not None:
                        if c_type == "s":
                            idx = int(v_node.text)
                            val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                        else:
                            val = v_node.text

                val = val.replace('\xa0', ' ').strip()
                cells_map[(r_idx, c_idx)] = val
                if r_idx > max_row:
                    max_row = r_idx
                if c_idx > max_col:
                    max_col = c_idx

            elif elem.tag.endswith("}mergeCell") or elem.tag == "mergeCell":
                m_ref = elem.attrib.get("ref", "")
                if ":" in m_ref:
                    start_ref, end_ref = m_ref.split(":", 1)
                    r1, c1 = _parse_cell_ref(start_ref)
                    r2, c2 = _parse_cell_ref(end_ref)
                    top_val = cells_map.get((r1, c1), "")
                    for rr in range(r1, r2 + 1):
                        for cc in range(c1, c2 + 1):
                            if (rr, cc) == (r1, c1):
                                continue
                            if not cells_map.get((rr, cc)):
                                cells_map[(rr, cc)] = _span_value(top_val, c1, col=cc, row_off=rr - r1, col_off=cc - c1)

    return [[cells_map.get((r, c), "") for c in range(max_col + 1)] for r in range(max_row + 1)]


def _spreadsheetml_to_grid(content: bytes) -> List[List[str]]:
    root = ET.fromstring(content)
    cells_map: Dict[Tuple[int, int], str] = {}
    max_row = 0
    max_col = 0

    def _attr(elem, name: str) -> Optional[str]:
        for k, v in elem.attrib.items():
            if k == name or k.endswith(f"}}{name}"):
                return v
        return None

    table_elem = next((e for e in root.iter() if e.tag.endswith("}Table") or e.tag == "Table"), None)
    if table_elem is None:
        return []

    r_idx = 0
    for row_elem in table_elem:
        if not (row_elem.tag.endswith("}Row") or row_elem.tag == "Row"):
            continue
        r_attr = _attr(row_elem, "Index")
        if r_attr and r_attr.isdigit():
            r_idx = int(r_attr) - 1

        c_idx = 0
        for cell_elem in row_elem:
            if not (cell_elem.tag.endswith("}Cell") or cell_elem.tag == "Cell"):
                continue
            c_attr = _attr(cell_elem, "Index")
            if c_attr and c_attr.isdigit():
                c_idx = int(c_attr) - 1

            data_elem = next((ch for ch in cell_elem if ch.tag.endswith("}Data") or ch.tag == "Data"), None)
            val = "".join(data_elem.itertext()).replace('\xa0', ' ').strip() if data_elem is not None else ""

            merge_across = int(_attr(cell_elem, "MergeAcross") or 0)
            merge_down = int(_attr(cell_elem, "MergeDown") or 0)

            for dr in range(merge_down + 1):
                for dc in range(merge_across + 1):
                    rr, cc = r_idx + dr, c_idx + dc
                    cells_map[(rr, cc)] = _span_value(val, c_idx, col=cc, row_off=dr, col_off=dc)
                    if rr > max_row:
                        max_row = rr
                    if cc > max_col:
                        max_col = cc

            c_idx += 1 + merge_across
        r_idx += 1

    return [[cells_map.get((r, c), "") for c in range(max_col + 1)] for r in range(max_row + 1)]


def _content_to_grid(content: bytes | str) -> List[List[str]]:
    if isinstance(content, str):
        raw_bytes = content.encode("utf-8", errors="replace")
    else:
        raw_bytes = content

    if raw_bytes[:2] == b"PK":
        try:
            return _xlsx_to_grid(raw_bytes)
        except Exception as e:
            logging.debug(f"XLSX parse failed: {e}")

    head = raw_bytes[:512].lstrip().lower()
    if head.startswith(b"<?xml") or b"<workbook" in head:
        try:
            grid = _spreadsheetml_to_grid(raw_bytes)
            if grid:
                return grid
        except Exception as e:
            logging.debug(f"SpreadsheetML parse failed: {e}")

    if raw_bytes[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        logging.warning("Binary BIFF .xls file encountered; HTML/XLSX/XML format is required.")
        return []

    return _html_to_grid(raw_bytes)


def _find_header_and_cols(grid: List[List[str]]) -> Tuple[int, int, List[Tuple[int, str]]]:
    """Finds header row index, time column index, and (col_idx, teacher_name) pairs."""
    if not grid:
        return -1, 1, []

    header_row_idx = 1 if len(grid) > 1 else 0
    time_col_idx = 1

    for idx, row in enumerate(grid[:5]):
        lowered = [c.strip().lower() for c in row]
        if "интервал" in lowered:
            header_row_idx = idx
            time_col_idx = lowered.index("интервал")
            break
        if "день" in lowered:
            header_row_idx = idx
            time_col_idx = lowered.index("день") + 1
            break

    header_row = grid[header_row_idx]
    teacher_cols: List[Tuple[int, str]] = []
    for col_idx, cell in enumerate(header_row):
        if col_idx <= time_col_idx:
            continue
        name = cell.replace('\xa0', ' ').strip()
        if name:
            teacher_cols.append((col_idx, name))

    return header_row_idx, time_col_idx, teacher_cols


def extract_teachers_from_html_report(html: bytes | str) -> List[str]:
    """Extracts unique teacher names from a department report (HTML or Excel)."""
    grid = _content_to_grid(html)
    _, _, teacher_cols = _find_header_and_cols(grid)
    return [name for _, name in teacher_cols]


def parse_teacher_html_report(html: bytes | str, dept_name: str) -> List[Lesson]:
    """Parses a department teacher report (HTML, XLSX, or XML SpreadsheetML) via 2D merged grid."""
    grid = _content_to_grid(html)
    header_row_idx, time_col_idx, teacher_cols = _find_header_and_cols(grid)
    if header_row_idx < 0 or not teacher_cols:
        return []

    current_date = None
    results: List[Lesson] = []
    TIME_SLOTS = config.TIME_SLOTS

    for row in grid[header_row_idx + 1:]:
        if not row:
            continue

        # Search date in columns 0..time_col_idx
        for c in range(min(time_col_idx + 1, len(row))):
            date_match = re.search(r'(\d{2}\.\d{2}\.\d{2,4})', row[c])
            if date_match:
                try:
                    date_str = date_match.group(1)
                    fmt = '%d.%m.%y' if len(date_str.split('.')[2]) == 2 else '%d.%m.%Y'
                    current_date = datetime.strptime(date_str, fmt).date()
                except ValueError:
                    pass
                break

        if not current_date:
            continue

        time_cell = row[time_col_idx].strip() if time_col_idx < len(row) else ""
        if not re.match(r'\d{2}:\d{2}\s*-\s*\d{2}:\d{2}', time_cell):
            # Fallback: search interval across leading columns
            found_time = None
            for c in range(min(time_col_idx + 1, len(row))):
                m_t = re.search(r'(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})', row[c])
                if m_t:
                    found_time = f"{m_t.group(1)}-{m_t.group(2)}"
                    break
            if not found_time:
                continue
            time_cell = found_time

        t_parts = [p.strip() for p in time_cell.split('-', 1)]
        start_time = t_parts[0]
        end_time = t_parts[1] if len(t_parts) > 1 else None
        pair_num = TIME_SLOTS.get(start_time)

        for col_idx, teacher_name in teacher_cols:
            if col_idx >= len(row):
                continue
            cell_text = row[col_idx].strip()
            if not cell_text:
                continue

            lines = [l.strip() for l in cell_text.split('\n') if l.strip()]
            for line in lines:
                entry = parse_teacher_cell_entry(line)
                results.append(Lesson(
                    group_name=entry['groups_str'] or "Не указана",
                    date=current_date.isoformat(),
                    pair_number=pair_num,
                    start_time=start_time,
                    end_time=end_time,
                    teacher=teacher_name,
                    building=entry['building'],
                    room=entry['room'],
                    class_type=entry['class_type'],
                    subject=entry['subject'],
                    raw_info=line
                ))

    return results


def _lesson_to_dict(l: Lesson) -> dict:
    return {
        "date": l.date,
        "pair_number": l.pair_number,
        "start_time": l.start_time,
        "end_time": l.end_time,
        "subject": l.subject,
        "class_type": l.class_type,
        "building": l.building,
        "room": l.room,
        "groups": l.group_name,
        "group_name": l.group_name,
        "raw_info": l.raw_info,
        "teacher": l.teacher,
    }


class TeacherMappingManager:
    """
    Manages automatic, dynamic mapping of teachers to their curriculum reports (HTML and XML/XLS links).
    """
    def __init__(self):
        self._is_mapped: bool = False
        self._mapped_at: float = 0.0
        self._lock = asyncio.Lock()

        self._teacher_to_depts: Dict[str, Set[str]] = {}
        self._dept_to_reports: Dict[str, List[Dict]] = {}
        self._teacher_to_reports: Dict[str, List[Dict]] = {}
        self._teacher_names: List[str] = []
        self._report_lessons_cache: Dict[str, List[Lesson]] = {}
        # (teacher_name, tuple(report_urls)) -> (timestamp, List[dict])
        self._teacher_lessons_cache: Dict[Tuple[str, Tuple[str, ...]], Tuple[float, List[dict]]] = {}

    def is_mapped(self) -> bool:
        return self._is_mapped and (time.time() - self._mapped_at < 12 * 3600)

    async def load_from_db(self, engine=None) -> bool:
        if engine is None:
            engine = create_engine(f"sqlite:///{config.DB_NAME}")

        def _sync_load():
            with Session(engine) as session:
                stmt = select(TeacherCurriculum)
                return list(session.execute(stmt).scalars().all())

        try:
            records = await asyncio.to_thread(_sync_load)
            if not records:
                return False

            self._teacher_to_depts.clear()
            self._teacher_to_reports.clear()
            self._dept_to_reports.clear()

            for rec in records:
                t = rec.teacher
                d = rec.department
                self._teacher_to_depts.setdefault(t, set()).add(d)
                rep = {
                    "period": rec.period,
                    "start_date": rec.start_date,
                    "end_date": rec.end_date,
                    # Rows written before the old.vyatsu.ru fix still carry the www
                    # host; normalise on load so bot buttons and API links work.
                    "html_url": normalize_report_url(rec.html_url),
                    "xml_url": normalize_report_url(rec.xml_url),
                    "url": normalize_report_url(rec.html_url or rec.xml_url),
                    "department": d,
                }
                self._dept_to_reports.setdefault(d, []).append(rep)
                self._teacher_to_reports.setdefault(t, []).append(rep)

            self._teacher_names = sorted(list(self._teacher_to_depts.keys()))
            self._is_mapped = True
            self._mapped_at = time.time()
            logging.info(f"✅ Loaded {len(self._teacher_names)} mapped teachers from database.")
            return True
        except Exception as e:
            logging.debug(f"Failed to load teacher curriculum from DB: {e}")
            return False

    async def build_dynamic_mapping(self, progress=None, force: bool = False, engine=None) -> bool:
        async with self._lock:
            if not force and self.is_mapped():
                return True

            if progress:
                await progress.report("🔍 Сканирую кафедры и учебные планы ВятГУ...", 0.15)

            nav_data = await get_teacher_navigation_data()
            if not nav_data:
                logging.error("Failed to fetch teacher navigation data for mapping.")
                return False

            dept_reports_map: Dict[str, List[Dict]] = {}
            for inst in nav_data:
                for fac in inst.get("faculties", []):
                    for dept in fac.get("departments", []):
                        d_name = dept.get("name", "")
                        reps = dept.get("reports", [])
                        if d_name and reps:
                            for r in reps:
                                r["department"] = d_name
                            dept_reports_map[d_name] = reps

            self._dept_to_reports = dept_reports_map

            active_reports = find_active_teacher_reports(nav_data)
            if not active_reports:
                logging.warning("No active teacher reports found.")
                return False

            if progress:
                await progress.report(f"⏳ Сканирую {len(active_reports)} кафедр для построения карты преподавателей...", 0.35)

            sem = asyncio.Semaphore(25)
            async with aiohttp.ClientSession(
                headers=config.HTTP_HEADERS,
                connector=aiohttp.TCPConnector(limit=30)
            ) as session:
                async def fetch_dept_info(d_name: str, url: str):
                    async with sem:
                        try:
                            async with session.get(url, timeout=15) as resp:
                                if resp.status == 200:
                                    raw_bytes = await resp.read()
                                    teachers = extract_teachers_from_html_report(raw_bytes)
                                    lessons = parse_teacher_html_report(raw_bytes, d_name)
                                    return d_name, url, teachers, lessons
                        except Exception as e:
                            logging.debug(f"Error scanning department {d_name}: {e}")
                        return d_name, url, [], []

                tasks = [fetch_dept_info(d, u) for d, u in active_reports]
                dept_results = await asyncio.gather(*tasks)

            teacher_to_depts: Dict[str, Set[str]] = {}
            report_lessons_cache: Dict[str, List[Lesson]] = {}
            teacher_lessons_map: Dict[Tuple[str, str], List[dict]] = {}

            for d_name, url, teachers, lessons in dept_results:
                if lessons:
                    report_lessons_cache[url] = lessons

                for t in teachers:
                    norm_t = t.strip()
                    if norm_t:
                        teacher_to_depts.setdefault(norm_t, set()).add(d_name)

                for l in lessons:
                    t_name = (l.teacher or "").strip()
                    if not t_name:
                        continue
                    teacher_lessons_map.setdefault((t_name, url), []).append(_lesson_to_dict(l))

            self._teacher_to_depts = teacher_to_depts
            self._report_lessons_cache.update(report_lessons_cache)

            teacher_to_reports: Dict[str, List[Dict]] = {}
            db_records: List[TeacherCurriculum] = []
            today_iso = date.today().isoformat()

            for t_name, depts in teacher_to_depts.items():
                seen_periods = set()
                t_reports = []
                for d in depts:
                    for rep in self._dept_to_reports.get(d, []):
                        p_key = (rep.get("period"), _report_primary_url(rep))
                        if p_key not in seen_periods:
                            seen_periods.add(p_key)
                            t_reports.append(rep)
                            db_records.append(TeacherCurriculum(
                                teacher=t_name,
                                department=d,
                                period=rep.get("period", ""),
                                start_date=rep.get("start_date"),
                                end_date=rep.get("end_date"),
                                html_url=normalize_report_url(
                                    rep.get("html_url") or rep.get("xml_url") or ""
                                ) or "",
                                xml_url=normalize_report_url(rep.get("xml_url")),
                                last_updated=today_iso
                            ))
                t_reports.sort(key=lambda x: x.get("start_date") or "")
                teacher_to_reports[t_name] = t_reports

            self._teacher_to_reports = teacher_to_reports
            self._teacher_names = sorted(list(teacher_to_depts.keys()))
            self._is_mapped = True
            self._mapped_at = time.time()

            if engine is None:
                engine = create_engine(f"sqlite:///{config.DB_NAME}")

            def _sync_save():
                with Session(engine) as session:
                    session.execute(delete(TeacherCurriculum))
                    session.add_all(db_records)
                    session.commit()

            try:
                await asyncio.to_thread(_sync_save)
                logging.info(f"✅ Saved {len(db_records)} teacher curriculum mappings to database.")
            except Exception as e:
                logging.error(f"Error saving teacher curriculum to DB: {e}")

            if progress:
                await progress.report(f"✅ Карта построена: {len(self._teacher_names)} преподавателей!", 0.9)

            return True

    async def ensure_mapping(self, progress=None, force: bool = False, engine=None) -> bool:
        if not force and self.is_mapped():
            return True
        if not force:
            loaded = await self.load_from_db(engine)
            if loaded and self.is_mapped():
                return True
        return await self.build_dynamic_mapping(progress=progress, force=force, engine=engine)

    def search_teachers(self, query: str) -> List[str]:
        query_clean = query.strip().lower()
        if not query_clean:
            return []
        matches = [t for t in self._teacher_names if query_clean in t.lower()]
        matches.sort(key=lambda x: (
            0 if x.lower() == query_clean
            else 1 if x.lower().startswith(query_clean)
            else 2
        ))
        return matches

    def get_all_teacher_names(self) -> List[str]:
        return list(self._teacher_names)

    def resolve_teacher_name(self, query: str) -> str:
        clean = query.strip()
        if not clean:
            return clean
        if clean in self._teacher_to_depts:
            return clean
        clean_lower = clean.lower()
        for name in self._teacher_names:
            if name.lower() == clean_lower:
                return name
        for name in self._teacher_names:
            if name.lower().startswith(clean_lower):
                return name
        for name in self._teacher_names:
            if clean_lower in name.lower():
                return name
        return clean

    def get_teacher_department(self, teacher_name: str) -> Optional[str]:
        depts = self._teacher_to_depts.get(teacher_name)
        if depts:
            return next(iter(depts))
        canonical = self.resolve_teacher_name(teacher_name)
        canonical_depts = self._teacher_to_depts.get(canonical)
        if canonical_depts:
            return next(iter(canonical_depts))
        for t, d_set in self._teacher_to_depts.items():
            if t.lower() == teacher_name.lower():
                return next(iter(d_set))
        return None

    def get_teacher_departments(self, teacher_name: str) -> List[str]:
        depts = self._teacher_to_depts.get(teacher_name)
        if depts:
            return sorted(list(depts))
        canonical = self.resolve_teacher_name(teacher_name)
        if canonical in self._teacher_to_depts:
            return sorted(list(self._teacher_to_depts[canonical]))
        for t, d_set in self._teacher_to_depts.items():
            if t.lower() == teacher_name.lower():
                return sorted(list(d_set))
        return []

    def get_teacher_curriculum(self, teacher_name: str) -> List[Dict]:
        if teacher_name in self._teacher_to_reports:
            return self._teacher_to_reports[teacher_name]
        canonical = self.resolve_teacher_name(teacher_name)
        if canonical in self._teacher_to_reports:
            return self._teacher_to_reports[canonical]
        for t, reps in self._teacher_to_reports.items():
            if t.lower() == teacher_name.lower():
                return reps
        return []

    def get_teacher_reports_for_date(self, teacher_name: str, target_date: date) -> List[Dict]:
        curriculum = self.get_teacher_curriculum(teacher_name)
        if not curriculum:
            return []

        def _covers(rep: Dict) -> bool:
            s_str = rep.get("start_date")
            e_str = rep.get("end_date")
            if s_str and e_str:
                try:
                    s_d = date.fromisoformat(s_str)
                    e_d = date.fromisoformat(e_str)
                except ValueError:
                    return False
            else:
                s_d, e_d = parse_period_dates(rep.get("period", ""))
            return bool(s_d and e_d and s_d <= target_date <= e_d)

        matching: List[Dict] = []
        seen = set()
        for rep in curriculum:
            key = (rep.get("department"), _report_primary_url(rep))
            if key in seen:
                continue
            if _covers(rep):
                seen.add(key)
                matching.append(rep)

        if matching:
            return matching

        by_dept: Dict[Optional[str], Dict] = {}
        seen = set()
        for rep in curriculum:
            key = (rep.get("department"), _report_primary_url(rep))
            if key in seen:
                continue
            seen.add(key)
            by_dept.setdefault(rep.get("department"), rep)

        if by_dept:
            return list(by_dept.values())

        return []

    def get_teacher_report_for_date(self, teacher_name: str, target_date: date) -> Optional[Dict]:
        reports = self.get_teacher_reports_for_date(teacher_name, target_date)
        return reports[0] if reports else None

    async def fetch_teacher_lessons(self, teacher_name: str, target_date: Optional[date] = None) -> List[dict]:
        now = time.time()
        if target_date is None:
            target_date = date.today()

        if not self.is_mapped():
            await self.ensure_mapping()

        canonical_teacher = self.resolve_teacher_name(teacher_name)

        reps = [
            rep for rep in self.get_teacher_reports_for_date(canonical_teacher, target_date)
            if rep and _report_primary_url(rep)
        ]
        rep_urls = tuple(sorted({_report_primary_url(rep) for rep in reps}))

        cache_key = (canonical_teacher, rep_urls)
        if rep_urls and cache_key in self._teacher_lessons_cache:
            ts, cached = self._teacher_lessons_cache[cache_key]
            if (now - ts) < 3600:
                return cached

        if reps:
            default_dept = self.get_teacher_department(canonical_teacher) or ""

            async with aiohttp.ClientSession(
                headers=config.HTTP_HEADERS,
                connector=aiohttp.TCPConnector(limit=30)
            ) as session:

                async def fetch_report(rep: Dict) -> Tuple[str, List[Lesson]]:
                    # Stored rows still carry the www host; normalise here so they work
                    # without a database migration.
                    urls_to_try = [
                        u for u in (
                            normalize_report_url(rep.get("html_url")),
                            normalize_report_url(rep.get("xml_url")),
                        ) if u
                    ]
                    dept_name = rep.get("department") or default_dept
                    lessons = None

                    for url in urls_to_try:
                        lessons = self._report_lessons_cache.get(url)
                        if lessons is not None:
                            break
                        try:
                            async with session.get(url, timeout=15) as resp:
                                if resp.status == 200:
                                    raw_bytes = await resp.read()
                                    parsed = parse_teacher_html_report(raw_bytes, dept_name)
                                    if parsed or url == urls_to_try[-1]:
                                        lessons = parsed
                                        self._report_lessons_cache[url] = lessons
                                        break
                        except Exception as e:
                            logging.debug(f"Error fetching report {url} for {canonical_teacher}: {e}")

                    matched = [
                        l for l in (lessons or [])
                        if l.teacher and canonical_teacher.lower() in l.teacher.lower()
                    ]
                    return dept_name, matched

                results = await asyncio.gather(*(fetch_report(rep) for rep in reps))

            all_lessons = [l for _, matched in results for l in matched]
            formatted = []
            seen_keys = set()
            for l in all_lessons:
                key = (l.date, l.pair_number, l.start_time, l.subject, l.class_type, l.room, l.group_name)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                formatted.append(_lesson_to_dict(l))
            formatted.sort(key=lambda x: (x["date"] or "", x["pair_number"] or 0))
            if formatted:
                self._teacher_lessons_cache[cache_key] = (now, formatted)
                return formatted

        # Fallback: scan active reports
        nav_data = await get_teacher_navigation_data()
        active_reports = find_active_teacher_reports(nav_data, target_date)
        sem = asyncio.Semaphore(25)
        async with aiohttp.ClientSession(
            headers=config.HTTP_HEADERS,
            connector=aiohttp.TCPConnector(limit=30)
        ) as session:
            async def fetch_fallback(d_name: str, u: str) -> List[Lesson]:
                async with sem:
                    try:
                        async with session.get(u, timeout=15) as resp:
                            if resp.status == 200:
                                raw_bytes = await resp.read()
                                l_list = parse_teacher_html_report(raw_bytes, d_name)
                                return [l for l in l_list if l.teacher and canonical_teacher.lower() in l.teacher.lower()]
                    except Exception:
                        pass
                    return []

            tasks = [fetch_fallback(d, u) for d, u in active_reports]
            batch_results = await asyncio.gather(*tasks)

        all_l = [l for sublist in batch_results for l in sublist]
        formatted = []
        seen_keys = set()
        for l in all_l:
            key = (l.date, l.pair_number, l.start_time, l.subject, l.class_type, l.room, l.group_name)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            formatted.append(_lesson_to_dict(l))

        formatted.sort(key=lambda x: (x["date"] or "", x["pair_number"] or 0))
        self._teacher_lessons_cache[cache_key] = (now, formatted)
        return formatted


teacher_mapping_manager = TeacherMappingManager()


async def update_all_teachers_data():
    """Forces dynamic mapping of all teachers and curriculum reports."""
    await teacher_mapping_manager.build_dynamic_mapping(force=True)
