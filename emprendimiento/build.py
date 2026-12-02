"""Arma _site con la página del emprendimiento (pone la dirección pública de Supabase de nube.json)."""
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
nube = json.loads((RAIZ / 'nube.json').read_text())
html = (RAIZ / 'emprendimiento' / 'index.html').read_text(encoding='utf-8')
html = html.replace('__SUPABASE_URL__', nube['supabase_url']).replace('__SUPABASE_KEY__', nube['supabase_key'])
sitio = RAIZ / '_site'
sitio.mkdir(exist_ok=True)
(sitio / 'index.html').write_text(html, encoding='utf-8')
(sitio / 'robots.txt').write_text('User-agent: *\nDisallow: /\n')
(sitio / '_headers').write_text('/*\n  X-Robots-Tag: noindex, nofollow\n  Cache-Control: no-cache\n')
print('página armada:', len(html), 'bytes')
