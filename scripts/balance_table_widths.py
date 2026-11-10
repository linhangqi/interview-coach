#!/usr/bin/env python3
"""Suggest per-table widths for two-column ASR tables; never writes documents.

Line counts approximate Chinese/Latin glyph widths and paragraph spacing.
Always verify the rendered document before accepting a suggestion.
"""
import argparse
import json
import math
import unicodedata
import xml.etree.ElementTree as ET


def text_units(text):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1
               for c in text if not c.isspace() or c == ' ')


def paragraphs(cell):
    blocks = cell.findall('p') or [cell]
    return [''.join(b.itertext()).strip() for b in blocks]


def cell_lines(cell, width):
    # 15 px Chinese glyph, 24 px combined horizontal padding.
    capacity = max(1, (width - 24) / 7.5)
    parts = paragraphs(cell)
    return sum(max(1, math.ceil(text_units(p) / capacity)) for p in parts) + max(0, len(parts) - 1)


def estimated_lines(rows, widths):
    return sum(max(cell_lines(c, w) for c, w in zip(row, widths)) for row in rows)


def plans(xml, total_width=820):
    if total_width < 200:
        raise ValueError('total width must be at least 200')
    root = ET.fromstring('<document>' + xml + '</document>')
    result = []
    for table in root.iter('table'):
        header = table.find('thead/tr')
        rows = table.findall('tbody/tr') or table.findall('tr')
        if header is None and rows:
            header, rows = rows[0], rows[1:]
        if header is None or len(header) != 2:
            continue
        labels = [''.join(c.itertext()).strip() for c in header]
        if not all('ASR' in label for label in labels):
            continue
        item = {'table_id': table.get('id'), 'headers': labels}
        if not rows or any(len(r) != 2 or any(c.get('colspan', '1') != '1' or c.get('rowspan', '1') != '1' for c in r) for r in [header] + rows):
            result.append({**item, 'skipped': True, 'reason': 'Empty or merged table requires manual review'})
            continue
        cols = [int(c.get('width', '0')) for col in table.findall('colgroup/col')
                for c in [col] * int(col.get('span', '1'))]
        current = cols if len(cols) == 2 and all(w > 0 for w in cols) else [total_width // 2, total_width - total_width // 2]
        units = [sum(text_units(''.join(r[i].itertext())) for r in rows) for i in range(2)]
        peaks = [max(text_units(''.join(r[i].itertext())) for r in rows) for i in range(2)]
        target = max(.27, min(.73, units[0] / sum(units))) if sum(units) else .5
        candidates = []
        ratios = {i / 100 for i in range(27, 74)}
        current_ratio = current[0] / sum(current)
        if .27 <= current_ratio <= .73:
            ratios.add(current_ratio)
        for ratio in sorted(ratios):
            left = round(total_width * ratio)
            widths = [left, total_width - left]
            candidates.append((estimated_lines(rows, widths), abs(ratio - target), widths))
        # Minimize row height first; use content share only to break ties.
        chosen = min(candidates)
        result.append({**item, 'current_widths': current, 'content_units': units,
                       'peak_units': peaks, 'widths': chosen[2],
                       'total_before': sum(current), 'total_after': total_width,
                       'estimated_lines_before': estimated_lines(rows, current),
                       'estimated_lines_after': chosen[0],
                       'requires_visual_review': True})
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xml_file', help='XML or lark-cli fetch JSON')
    parser.add_argument('--total-width', type=int, default=820)
    args = parser.parse_args()
    with open(args.xml_file, encoding='utf-8') as f:
        data = f.read()
    if data.lstrip().startswith('{'):
        data = json.loads(data)['data']['document']['content']
    print(json.dumps(plans(data, args.total_width), ensure_ascii=False, indent=2))
