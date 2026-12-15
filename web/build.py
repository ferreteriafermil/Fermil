"""Arma index.html a partir de la plantilla, los estilos, el catálogo y las fotos.

Versión de prueba (todo dentro de un solo archivo):
    python build.py data/catalogo.json data/fotos.json index.html

Versión para la nube (la usa el robot en GitHub):
    python build.py --nube nube.json --catalogo salida/catalogo.json \
        --fotos-cache fotos_cache.json --fotos-dir fotos --salida _site
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

base = Path(__file__).parent
CSS_EXTRA = ['extra.css', 'v4.css', 'v5.css', 'tabulador.css']


# Fotos de pintura que en PLADE son solo una muestra de color (un cuadro liso): en la página se
# muestra un dibujo de lata con ese color en vez del cuadro, para que no parezca una foto dañada.
PREFIJOS_MUESTRA = ('PINT', 'ESMA', 'FOND', 'SPRA', 'BARN', 'IMPE')


def color_de_muestra(archivo):
    try:
        from collections import Counter
        from PIL import Image
        im = Image.open(archivo).convert('RGB')
        im.thumbnail((60, 60))
        w, h = im.size
        im = im.crop((w // 5, h // 5, w - w // 5, h - h // 5))
        px = list(im.get_flattened_data() if hasattr(im, 'get_flattened_data') else im.getdata())
        k, n = Counter((r // 24, g // 24, b // 24) for r, g, b in px).most_common(1)[0]
        if n / len(px) < 0.80:
            return None
        sel = [q for q in px if (q[0] // 24, q[1] // 24, q[2] // 24) == k]
        r, g, b = (sum(q[i] for q in sel) // len(sel) for i in range(3))
        if min(r, g, b) > 228:  # blanco: se deja la foto
            return None
        return '#%02x%02x%02x' % (r, g, b)
    except Exception:
        return None


def safe(obj):
    # JSON dentro de <script>: evitar que "</script>" cierre la etiqueta
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')


def armar(catalogo, fotos, nube=None):
    tpl = (base / 'app.template.html').read_text(encoding='utf-8')
    css = (base / 'base.css').read_text(encoding='utf-8')
    extra = '\n'.join((base / f).read_text(encoding='utf-8') for f in CSS_EXTRA)
    nube_js = ''
    if nube:
        # En la nube los códigos de mayoristas viven en Supabase, nunca dentro de la página
        tpl = re.sub(r"codigo:'[^']*'", "codigo:''", tpl)
        tpl = re.sub(r'<!--PRUEBA-->.*?<!--/PRUEBA-->', '<p class="hint">Tu código te lo da Ferretería Fermil o tu vendedor mayorista.</p>', tpl, flags=re.S)
        nube_js = 'window.FERMIL_NUBE = ' + safe({'url': nube['supabase_url'].rstrip('/'), 'key': nube['supabase_key']}) + ';'
    tab_js = (base / 'tabulador.js').read_text(encoding='utf-8')
    return (tpl.replace('/*__TABULADOR__*/', tab_js)
               .replace('/*__BASECSS__*/', css)
               .replace('/*__EXTRACSS__*/', extra)
               .replace('/*__NUBE__*/', nube_js)
               .replace('__CATALOGO__', safe(catalogo))
               .replace('__FOTOS__', safe(fotos)))


def prueba(argv):
    cat_path = Path(argv[0]) if len(argv) > 0 else base / 'data' / 'catalogo.json'
    fotos_path = Path(argv[1]) if len(argv) > 1 else base / 'data' / 'fotos.json'
    out_path = Path(argv[2]) if len(argv) > 2 else base / 'index.html'
    catalogo = json.loads(cat_path.read_text(encoding='utf-8'))
    fotos = json.loads(fotos_path.read_text(encoding='utf-8')) if fotos_path.exists() else {}
    html = armar(catalogo, fotos)
    out_path.write_text(html, encoding='utf-8')
    print(f'{out_path} · {len(html)/1024:.0f} KB · {len(catalogo["productos"])} productos · {len(fotos)} fotos')


def nube(args):
    cfg = json.loads(Path(args.nube).read_text(encoding='utf-8'))
    if not cfg.get('supabase_url') or not cfg.get('supabase_key'):
        sys.exit('Falta supabase_url o supabase_key en ' + args.nube)
    catalogo = json.loads(Path(args.catalogo).read_text(encoding='utf-8'))
    for p in catalogo['productos']:
        p.pop('y', None)  # el precio al mayor nunca va en la página pública
        p.get('e', {}).pop('mayorista', None)
    cache = json.loads(Path(args.fotos_cache).read_text(encoding='utf-8')) if Path(args.fotos_cache).exists() else {}
    fotos_dir = Path(args.fotos_dir)
    salida = Path(args.salida)
    if salida.exists():
        shutil.rmtree(salida)
    (salida / 'fotos').mkdir(parents=True)
    codigos = {p['c'] for p in catalogo['productos']}
    pintura = {p['c']: p for p in catalogo['productos'] if p.get('k') == 'pintura'}
    fotos = {}
    for cod, ruta in cache.items():
        if not ruta or cod not in codigos:
            continue
        archivo = fotos_dir / Path(ruta).name
        if archivo.exists():
            if cod in pintura and cod.startswith(PREFIJOS_MUESTRA):
                col = color_de_muestra(archivo)
                if col:
                    pintura[cod]['col'] = col
                    continue
            shutil.copy2(archivo, salida / 'fotos' / archivo.name)
            fotos[cod] = 'fotos/' + archivo.name
    if (base / 'media').exists():
        shutil.copytree(base / 'media', salida / 'media')
    # Páginas aparte (invitaciones, etc.): cada carpeta de web/paginas/ sale en /<carpeta>/
    if (base / 'paginas').exists():
        for carpeta in (base / 'paginas').iterdir():
            if carpeta.is_dir():
                shutil.copytree(carpeta, salida / carpeta.name)
    html = armar(catalogo, fotos, cfg)
    (salida / 'index.html').write_text(html, encoding='utf-8')
    (salida / '_headers').write_text('/fotos/*\n  Cache-Control: public, max-age=604800\n/media/*\n  Cache-Control: public, max-age=86400\n/index.html\n  Cache-Control: no-cache\n', encoding='utf-8')
    print(f'{salida} · index {len(html)/1024:.0f} KB · {len(catalogo["productos"])} productos · {len(fotos)} fotos · {sum(1 for p in pintura.values() if p.get("col"))} muestras de color')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1].startswith('--'):
        ap = argparse.ArgumentParser()
        ap.add_argument('--nube', required=True)
        ap.add_argument('--catalogo', required=True)
        ap.add_argument('--fotos-cache', default='fotos_cache.json')
        ap.add_argument('--fotos-dir', default='fotos')
        ap.add_argument('--salida', default='_site')
        nube(ap.parse_args())
    else:
        prueba(sys.argv[1:])
