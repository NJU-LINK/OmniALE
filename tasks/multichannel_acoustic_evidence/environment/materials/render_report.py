"""Optional solver-side renderer; deterministic navigation never claims truth."""
import argparse,html,json
from pathlib import Path
def render(folder):
    folder=Path(folder);doc=json.loads((folder/'findings.json').read_text(encoding='utf-8'));ev={e['evidence_id']:e for e in json.loads((folder/'evidence_manifest.json').read_text(encoding='utf-8'))['evidence']}
    E=html.escape;parts=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>调查证据报告</title><style>body{max-width:960px;margin:36px auto;padding:20px;font:16px/1.7 system-ui}section{border-top:1px solid #ccc;padding:20px 0}video{max-width:100%}pre{white-space:pre-wrap}a{margin-right:14px}</style><h1>多声源调查报告</h1><p>结论是答题者的判断；双声道预览只用于浏览，四通道原件供分析。</p><nav>']
    parts+=['<a href="#'+E(r['report_anchor'])+'">'+E(r['record_id'])+'</a>' for r in doc['findings']];parts.append('</nav>')
    for r in doc['findings']:
        parts.append('<section id="'+E(r['report_anchor'])+'"><h2>'+E(r['record_id']+' / '+r['source_id'])+'</h2><pre>'+E(json.dumps(r,ensure_ascii=False,indent=2))+'</pre>')
        for f in r['evidence_focus']:
            e=ev[f['evidence_id']];start=f['start_s']-e['start_s'];end=f['end_s']-e['start_s'];url=E(e['preview_path'])+f'#t={start:.6f},{end:.6f}'
            parts.append(f'<a data-record="{E(r["record_id"])}" data-evidence="{E(f["evidence_id"])}" href="{url}">定位证据 {f["start_s"]}–{f["end_s"]} 秒</a><a href="{E(e["path"])}">四通道原件</a><video controls preload="none" src="{url}"></video>')
        parts.append('</section>')
    parts.append('<script type="application/json" id="structured-findings">'+json.dumps(doc,ensure_ascii=False).replace('</',r'<\/')+'</script></html>')
    (folder/'report.html').write_text('\n'.join(parts),encoding='utf-8')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('submission');render(p.parse_args().submission)
