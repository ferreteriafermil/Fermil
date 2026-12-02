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


PREFIJOS = ('CONF', 'HELA', 'REFR', 'AGUA', 'MALT', 'GATO', 'JUGO')


def main():
    """Tercera pasada: baja el reporte de utilidad en ventas (solo lectura) de La Unda, categorías 22 y 20,
    y guarda cifradas las filas de los productos del emprendimiento."""
    from datetime import date, timedelta
    s, inicio = entrar()
    hoy = date.today()
    f1, f2 = (hoy - timedelta(days=45)).isoformat(), hoy.isoformat()
    res = {'f1': f1, 'f2': f2, 'pruebas': [], 'notas': []}
    comunes = f'&cod=&cli=&sub_cat=&vendedor=&id_zona=&origen_del_pedido=&clasificacion=&consignacion=&tipo=&t=&multi_moneda=1&sumar_iva=0&tipo_factura=&id_linea=&filtrar_por=fecha_factura&tipo_precio=&ordenar=I.cod_inv+ASC'
    for ver in ('detalle',):
        for cat in ('22',):
            for variante, q in (('cat', f'cat={cat}&categorias={cat}'), ('categorias[]', f'cat=&categorias%5B%5D={cat}')):
                url = f'{BASE}/reportes/spreadsheets/utilidad_ventas.php?ida=1&id_almacen=1&almacen=1&f1={f1}&f2={f2}&{q}&ver={ver}{comunes}'
                try:
                    r = s.get(url, timeout=600)
                    p = {'ver': ver, 'cat': cat, 'variante': variante, 'http': r.status_code, 'bytes': len(r.content), 'excel': r.content[:2] == b'PK'}
                    if p['excel']:
                        ws = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True, data_only=True).worksheets[0]
                        filas = [[(v if isinstance(v, (int, float)) or v is None else str(v).strip()) for v in row] for row in ws.iter_rows(values_only=True)]
                        p['total_filas'] = len(filas)
                        for f in filas:
                            if any(isinstance(v, str) and v.strip().upper() in ('PRODUCTO', 'CÓDIGO', 'CODIGO') for v in f):
                                log('ENCABEZADO: ' + ' | '.join(str(v) for v in f))
                                break
                        p['primeras'] = filas[:8]
                        p['mias'] = [f for f in filas if any(isinstance(v, str) and v[:4] in PREFIJOS and v[4:8].isdigit() for v in f[:6])]
                        p['ultimas'] = filas[-4:]
                    else:
                        p['inicio'] = r.text[:300]
                    res['pruebas'].append(p)
                    log(f"{ver} cat {cat} {variante}: {p['bytes']} bytes, excel={p['excel']}, mias={len(p.get('mias', []))}")
                    if p['excel'] and p.get('mias'):
                        break
                except Exception as e:  # noqa: BLE001
                    res['notas'].append(f'{ver} {cat} {variante}: {type(e).__name__}')
    Path('salida').mkdir(exist_ok=True)
    Path('salida/exploracion.enc').write_text(cifrar(json.dumps(res, ensure_ascii=False, default=str).encode()))
    aviso('notice', f'Prueba del reporte de utilidad lista: {len(res["pruebas"])} descargas. Resultado cifrado.')


if __name__ == '__main__':
    main()
