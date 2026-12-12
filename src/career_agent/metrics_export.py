"""Build a portable, anonymized dashboard snapshot without external requests."""
import html
import json
from pathlib import Path
from .metrics import read_snapshot, dashboard_data

STATIC = Path(__file__).parent/'static'
METHOD = Path(__file__).resolve().parents[2]/'docs'/'BUSINESS_METRICS.md'


def methodology_html(view):
    body, table = [], False
    for line in METHOD.read_text(encoding='utf-8').splitlines():
        if line.startswith('|'):
            if not table:
                body.append('<div class="table-scroll"><table>');table=True
            if set(line.replace('|','').replace(':','').replace('-','').strip()) == set():
                continue
            body.append('<tr>'+''.join('<td>'+html.escape(c.strip())+'</td>' for c in line.strip('|').split('|'))+'</tr>')
            continue
        if table:
            body.append('</table></div>');table=False
        if line.startswith('#'):
            level=min(len(line)-len(line.lstrip('#')),3)
            body.append(f'<h{level}>'+html.escape(line.lstrip('# '))+f'</h{level}>')
        elif line.strip():
            body.append('<p>'+html.escape(line)+'</p>')
    if table:body.append('</table></div>')
    rows=''.join('<tr><td>'+html.escape(m['title'])+'</td><td>'+str(m['value'] if m['value'] is not None else 'Нет данных')+'</td><td>'+html.escape(m['unit'])+'</td><td>'+str(m['numerator'])+' / '+str(m['denominator'])+'</td></tr>' for m in view['current']['metrics'])
    return ('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Бизнес-метрики · методика</title><link rel="stylesheet" href="metrics.css"><body><main>'
        '<a href="metrics.html">Дашборд</a>'+''.join(body)+'<h2>Проверяемые значения текущего снимка</h2><p>Обновлено: '+html.escape(view['generated_at'])+
        '</p><p>Когорта: '+html.escape(view['current']['period']['start'])+' — '+html.escape(view['current']['period']['end'])+
        ' (UTC). Состояние вакансий — на момент снимка.</p><div class="table-scroll"><table><tr><th>Метрика</th><th>Значение</th><th>Единица</th><th>Числитель / знаменатель</th></tr>'+rows+'</table></div>'
        '<p><a href="metrics-data.json">Скачать исходный обезличенный снимок и расчёты</a></p></main></body></html>')


def build_dashboard(db_path, output, *, include_synthetic=False):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    snapshot=read_snapshot(db_path,include_synthetic=include_synthetic)
    bundle=dict(snapshot=snapshot,views={str(d):dashboard_data(snapshot,days=d) for d in (1,7,30,90)})
    for name in ('metrics.html','metrics.css','metrics.js'):
        (output/name).write_bytes((STATIC/name).read_bytes())
    (output/'index.html').write_bytes((STATIC/'metrics.html').read_bytes())
    (output/'metrics-data.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (output/'business-metrics.html').write_text(methodology_html(bundle['views']['30']),encoding='utf-8')
    (output/'BUSINESS_METRICS.md').write_bytes(METHOD.read_bytes())
    return bundle
