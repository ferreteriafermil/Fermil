"""
Explorador de solo lectura para el emprendimiento (helados, refrescos y chucherías).

No cambia nada en PLADE ni en la página: solo hace consultas (GET) a reportes.
  1. Busca esos productos en el inventario de las tiendas (código, nombre, categoría, precio de venta).
  2. Lista los reportes del menú de PLADE y los campos de los reportes de ventas.
El resultado se guarda cifrado (solo lo puede abrir quien tiene la llave privada), porque este
repositorio es público. En el registro de GitHub solo salen conteos.
"""
import base64
import io
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import openpyxl  # noqa: E402
from sync import BASE, CATEGORIAS_PLADE, entrar, aviso, log, leer_tasa  # noqa: E402
from parse_plade import norm  # noqa: E402

LLAVE_PUBLICA = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsLgCEEZbB0MxdQPr8oBI
rcehPEjMnxDc+c+M0kyASR3R/x1EDcq9L2qVCiCnLRSuQdHFf03qFb7gx3zw3Sh8
Vs41TzU5IIWXLcREr9dZIy7kVQCk4Dt1Ylohw5gefHAnUzspdNLeEyWm7XRjUVSH
1HJ07Ot/L2KI0g3Sei800PotOBKB/dBcUmTz1DyWo3i3oLTUveH5TL3grJgQx/Ee
Irqy0560x3HqqvsUYYd6kJ5D/Kj/XjveSBgEjyDM+cgndMPYWFu5si167LlU/PrQ
1p0UzDFCBuIvoONzxZfF9xORR2Ys5UdWrlt1YxQ6fvB4FJYUSTcBOQDFav/zmapp
V/U1bDFp170gV0OVOzpqVxbfQ4BkQClKmcMupHy6hDGnhuWKosVbVdxpCrj9pOty
b83o7TnQvA7gOx27lcuFHgSqUUlbs2U8G8Wz1hVpZ5c8dMoc9uDSN+O9YjTmbM1n
hqeC4aecFg35H3E2tL5AiqHPvooqzMnm8J4RVtaouChHAgMBAAE=
-----END PUBLIC KEY-----
"""

TIENDAS = [(1, 'unda'), (7, 'quinta'), (5, 'colonia'), (6, 'biscucuy'), (11, 'ingco')]
PALABRAS = ('PEPSI', 'GOLDEN', 'MALTA', 'GATORADE', 'AGUA ', 'REFRESCO', 'HELADO', 'PALETA', 'BARQUILLA', 'CHISK', 'CHEESE',
            'FLAQUITO', 'DUNGA', 'GALLETA', 'MUNCH', 'TOSTON', 'BOTECITO', 'CHESITO', 'CHICLE', 'PUNCH', 'STADIUM',
            'TRIPLE PLAY', 'MARILU', 'MARIELITA', 'MARIA ', 'SNACHO', 'TOCINET', 'CHICHARR', 'CHURRIK', 'BOKAS',
            'PANQUE', 'CHOCO', 'SODA', 'CHUCHER', 'SNACK', 'BEBIDA', 'JUGO', 'CARAMELO', 'CALI')
LIMITE_MIN = 28


def url_excel(almacen, categoria, solo_exi=True):
    return (f'{BASE}/reportes/spreadsheets/reporte_inventario.php?estatus=1&id_almacen={almacen}'
            f'&cate={categoria}&id_tipo_rotacion=&consignacion=&id_clasificacion_inventario=&linea=&costo='
            f'&mostrar_exi=on{"&solo_exi=on" if solo_exi else ""}&orden=V.cod_inv&multi_moneda=1&solo_sin_exi=&letra_desde=&letra_hasta='
            f'&precio_utilidad[]=venta&precio_utilidad[]=1&precio_utilidad[]=2')


def filas_excel(contenido):
    ws = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True).worksheets[0]
    hdr = None
    out = []
    for row in ws.iter_rows(values_only=True):
        if hdr is None:
            if row and row[0] is not None and norm(row[0]) == 'CODIGO':
                hdr = [norm(h) if h is not None else f'col{i}' for i, h in enumerate(row)]
            continue
        if not row or row[0] is None or norm(row[0]).startswith(('TOTAL', 'UTILIDAD', '%')):
            continue
        out.append({h: (v if isinstance(v, (int, float)) or v is None else str(v).strip()) for h, v in zip(hdr, row)})
    return hdr or [], out


def opciones(html, nombre):
    res = {}
    for m in re.finditer(r'<select[^>]*name=["\']?' + nombre + r'[^>]*>(.*?)</select>', html, re.S | re.I):
        for o in re.finditer(r'<option[^>]*value=["\']?([^"\'> ]*)["\']?[^>]*>([^<]*)<', m.group(1), re.I):
            res[o.group(1)] = ' '.join(o.group(2).split())
    return res


def formulario(html):
    """Campos de los formularios de una pantalla (nombres y opciones), sin datos de clientes ni montos."""
    campos = []
    for m in re.finditer(r'<(input|select|textarea)\b([^>]*)>(.*?</select>)?', html, re.S | re.I):
        tipo, attrs, resto = m.group(1).lower(), m.group(2), m.group(3) or ''
        n = re.search(r'name=["\']?([^"\'> ]+)', attrs)
        if not n:
            continue
        c = {'campo': n.group(1), 'tipo': tipo}
        t = re.search(r'type=["\']?([^"\'> ]+)', attrs)
        if t:
            c['type'] = t.group(1)
        if tipo == 'select':
            ops = [(o.group(1), ' '.join(o.group(2).split())) for o in re.finditer(r'<option[^>]*value=["\']?([^"\'>]*)["\']?[^>]*>([^<]*)<', resto, re.I)]
            c['n_opciones'] = len(ops)
            c['opciones'] = ops[:60]
        campos.append(c)
    acciones = re.findall(r'<form[^>]*action=["\']?([^"\'> ]*)', html, re.I)
    enlaces = sorted(set(re.findall(r'(?:reportes/[\w/]+\.php|op=reporte\w+)', html)))
    return {'campos': campos, 'acciones': acciones, 'enlaces_reporte': enlaces[:80], 'bytes': len(html)}


def cifrar(datos):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    k = Fernet.generate_key()
    pub = serialization.load_pem_public_key(LLAVE_PUBLICA)
    ek = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    return json.dumps({'k': base64.b64encode(ek).decode(), 'd': Fernet(k).encrypt(datos).decode()})


def main():
    t0 = time.time()
    s, inicio = entrar()
    res = {'tasa': leer_tasa(inicio), 'productos': [], 'encabezados': [], 'categorias': {}, 'almacenes': {}, 'menu': [], 'reportes': {}, 'notas': []}

    # --- 1. Menú de PLADE: enlaces con op= y su texto
    vistos = {}
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']*op=([\w]+)[^"\']*)["\'][^>]*>(.*?)</a>', inicio, re.S | re.I):
        texto = ' '.join(re.sub(r'<[^>]+>', ' ', m.group(3)).split())
        vistos.setdefault(m.group(2), texto)
    res['menu'] = sorted(vistos.items())
    log(f'menú: {len(vistos)} pantallas')

    # --- 2. Categorías y almacenes del reporte de inventario
    inv = s.get(f'{BASE}/panel/index.php?op=reporte_inventario', timeout=120).text
    res['categorias'] = opciones(inv, 'cate')
    res['almacenes'] = opciones(inv, r'id_almacen')
    res['form_inventario'] = formulario(inv)
    cats = [c for c in res['categorias'] if c.isdigit()] or [str(c) for c in CATEGORIAS_PLADE]
    nuevas = [c for c in cats if int(c) not in CATEGORIAS_PLADE]
    log(f'categorías: {len(cats)} ({len(nuevas)} que el robot no usa)')

    # --- 3. Productos: categorías nuevas completas (aunque no tengan existencia) y, en las demás, por palabra clave
    for alm, suc in TIENDAS:
        for cat in nuevas + [c for c in cats if c not in nuevas]:
            if time.time() - t0 > LIMITE_MIN * 60:
                res['notas'].append(f'se acabó el tiempo en almacén {alm} categoría {cat}')
                break
            es_nueva = cat in nuevas
            try:
                r = s.get(url_excel(alm, cat, solo_exi=not es_nueva), timeout=600)
                if r.status_code != 200 or r.content[:2] != b'PK':
                    res['notas'].append(f'alm {alm} cat {cat}: HTTP {r.status_code}, {len(r.content)} bytes')
                    continue
                hdr, filas = filas_excel(r.content)
                if hdr and hdr not in res['encabezados']:
                    res['encabezados'].append(hdr)
                n = 0
                for f in filas:
                    nom = ' ' + norm(f.get('PRODUCTO')) + ' '
                    if es_nueva or any(p in nom for p in PALABRAS):
                        f['_alm'], f['_suc'], f['_cat'] = alm, suc, cat
                        res['productos'].append(f)
                        n += 1
                log(f'almacén {alm} categoría {cat}: {len(filas)} filas, {n} guardadas')
            except Exception as e:  # noqa: BLE001
                res['notas'].append(f'alm {alm} cat {cat}: {type(e).__name__}')

    # --- 4. Reportes de ventas: solo se abre la pantalla (sin filtrar ni enviar nada) para ver sus campos
    candidatos = [op for op, txt in res['menu'] if op.startswith('reporte') and re.search(r'vent|factur|product|rotaci|utilid|movim|kardex', op + ' ' + txt, re.I)]
    for op in candidatos[:25]:
        try:
            h = s.get(f'{BASE}/panel/index.php?op={op}', timeout=120).text
            res['reportes'][op] = formulario(h)
        except Exception as e:  # noqa: BLE001
            res['notas'].append(f'{op}: {type(e).__name__}')
    log(f'reportes revisados: {len(res["reportes"])}')

    Path('salida').mkdir(exist_ok=True)
    Path('salida/exploracion.enc').write_text(cifrar(json.dumps(res, ensure_ascii=False, default=str).encode()))
    aviso('notice', f'Exploración lista: {len(res["productos"])} filas de productos, {len(res["menu"])} pantallas, {len(res["reportes"])} reportes, {len(res["notas"])} notas. Resultado cifrado.')


if __name__ == '__main__':
    main()
