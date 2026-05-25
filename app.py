"""
在线PDF解析服务 - 部署到Railway/Render等免费平台
"""
import os
import json
import base64
import re
import tempfile
from flask import Flask, request, jsonify
from flask_cors import CORS

try:
    import pdfplumber
except ImportError:
    print("请先安装: pip install pdfplumber flask flask-cors")
    exit(1)

app = Flask(__name__)
CORS(app)

COLORS = [
    '#4A90D9', '#5CB85C', '#F0AD4E', '#D9534F',
    '#8E44AD', '#1ABC9C', '#E67E22', '#3498DB',
    '#2ECC71', '#E74C3C', '#9B59B6', '#16A085',
    '#F39C12', '#2980B9', '#27AE60', '#C0392B'
]


@app.route('/parse', methods=['POST', 'OPTIONS'])
def parse():
    if request.method == 'OPTIONS':
        return '', 200

    data = request.get_json(force=True)
    file_b64 = data.get('fileContent', '')

    try:
        content = base64.b64decode(file_b64)
        fd, file_path = tempfile.mkstemp(suffix='.pdf')
        with os.fdopen(fd, 'wb') as f:
            f.write(content)

        courses = parse_pdf(file_path)
        os.unlink(file_path)

        return jsonify({'success': True, 'courses': courses, 'count': len(courses)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok'})


def parse_pdf(file_path):
    all_courses = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables()
            if not tables:
                continue
            table = tables[0]
            for row in table:
                if len(row) < 9:
                    continue
                ps = str(row[1] or '').strip()
                pm = re.match(r'(\d+)', ps)
                if not pm:
                    continue
                for di in range(2, 9):
                    ct = str(row[di] or '').strip()
                    if not ct:
                        continue
                    all_courses.extend(parse_cell(ct, di - 1))

    merged = merge_courses(all_courses)
    color_map = {}
    for c in merged:
        if c['name'] not in color_map:
            color_map[c['name']] = COLORS[len(color_map) % len(COLORS)]
        c['color'] = color_map[c['name']]
    return merged


def parse_cell(cell_text, day):
    courses = []
    text = cell_text.replace('\n', '').replace(' ', '')
    if not text:
        return courses

    name_positions = list(re.finditer(r'[一-鿿]{2,30}[◇◆]', text))
    if not name_positions:
        return courses

    for i, m in enumerate(name_positions):
        start = m.start()
        end = name_positions[i + 1].start() if i + 1 < len(name_positions) else len(text)
        block = text[start:end]

        nm = re.match(r'([一-鿿]{2,30})[◇◆]', block)
        if not nm:
            continue
        name = nm.group(1)
        tc = m.group()[-1]
        course_type = '讲课' if tc == '◇' else '实验/实践'

        pm = re.search(r'\((\d+)-(\d+)节\)', block)
        if not pm:
            continue
        sp, ep = int(pm.group(1)), int(pm.group(2))

        wp = re.search(r'\)([^/]+?)(?:/校区)', block)
        wr = wp.group(1).strip() if wp else ''

        teacher = extract_field(block, '教师')
        location = extract_field(block, '场地')
        campus = extract_field(block, '校区')
        course_code = extract_field(block, '教学班')

        wi = parse_week_pattern(wr)

        courses.append({
            'name': name, 'type': course_type, 'day': day,
            'startPeriod': sp, 'endPeriod': ep,
            'startWeek': wi['startWeek'], 'endWeek': wi['endWeek'],
            'weekPattern': wr, 'weeks': wi['weeks'],
            'teacher': teacher, 'location': location,
            'campus': campus, 'courseCode': course_code
        })
    return courses


def extract_field(text, field_name):
    m = re.search(field_name + r'[:：]([^/]+)', text)
    return m.group(1).strip() if m else ''


def parse_week_pattern(raw):
    if not raw:
        return {'startWeek': 1, 'endWeek': 16, 'weeks': list(range(1, 17))}
    cleaned = raw.replace('周', '')
    is_odd = '(单)' in cleaned
    is_even = '(双)' in cleaned
    cleaned = re.sub(r'\(单\)|\(双\)', '', cleaned)
    weeks = []
    for part in cleaned.split(','):
        part = part.strip()
        if '-' in part:
            try:
                s, e = int(part.split('-')[0]), int(part.split('-')[1])
                weeks.extend(range(s, e + 1))
            except ValueError:
                pass
        else:
            try:
                weeks.append(int(part))
            except ValueError:
                pass
    if not weeks:
        return {'startWeek': 1, 'endWeek': 16, 'weeks': list(range(1, 17))}
    if is_odd:
        weeks = [w for w in weeks if w % 2 == 1]
    elif is_even:
        weeks = [w for w in weeks if w % 2 == 0]
    weeks = sorted(set(weeks))
    return {'startWeek': min(weeks), 'endWeek': max(weeks), 'weeks': weeks}


def merge_courses(courses):
    merged = {}
    for c in courses:
        key = f"{c['name']}|{c['day']}|{c['startPeriod']}|{c['endPeriod']}|{c['teacher']}"
        if key in merged:
            ex = merged[key]
            ex['weeks'] = sorted(set(ex['weeks']) | set(c['weeks']))
            ex['startWeek'] = min(ex['startWeek'], c['startWeek'])
            ex['endWeek'] = max(ex['endWeek'], c['endWeek'])
            if not ex['teacher'] and c['teacher']:
                ex['teacher'] = c['teacher']
            if not ex['location'] and c['location']:
                ex['location'] = c['location']
        else:
            merged[key] = dict(c)
    return list(merged.values())


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
