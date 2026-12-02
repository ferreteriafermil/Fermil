"""
Robot del emprendimiento (helados, refrescos y chucherías que se venden en Fermil La Unda).

Solo LEE PLADE (reporte de inventario y reporte de utilidad en ventas) y sube a Supabase, en tablas
privadas (emp_productos, emp_ventas, emp_estado), lo que usa la página privada de los socios.
No cambia nada en PLADE ni en la página de Fermil. En el registro de GitHub solo salen conteos.

Secretos: PLADE_URL, PLADE_USUARIO, PLADE_CLAVE, SUPABASE_URL, SUPABASE_SECRET
"""
import io
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import requests

sys.path.insert(0, str(Path(__file__).parent))
from sync import BASE, entrar, aviso, log, buscar_tasa, solo_sitio, _sb_headers  # noqa: E402
from parse_plade import norm, num  # noqa: E402

ALMACEN = 1                 # Inversiones Fermil Centro (Fermil La Unda)
CATEGORIAS = ('22', '20')   # GENERICA (chucherías y helados) y HOGAR (hidratación)
GRUPOS = {'CONF': 'chucherias', 'HELA': 'helados', 'REFR': 'bebidas', 'AGUA': 'bebidas', 'MALT': 'bebidas', 'GATO': 'bebidas', 'JUGO': 'bebidas'}
EXCLUIR = ('PURIFICADOR',)
DIAS_VENTAS = int(os.environ.get('EMP_DIAS_VENTAS', '75'))


def es_mio(cod, nombre=''):
    cod = str(cod or '').strip().upper()
    return cod[:4] in GRUPOS and cod[4:].isdigit() and not any(x in norm(nombre) for x in EXCLUIR)


def filas_excel(contenido, obligatorias=('CODIGO', 'PRODUCTO')):
    ws = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True).worksheets[0]
    hdr, out = None, []
    for row in ws.iter_rows(values_only=True):
        if hdr is None:
            nombres = [norm(c) for c in (row or [])]
            if all(o in nombres for o in obligatorias):
                hdr = nombres
            continue
        out.append(dict(zip(hdr, row)))
    return out


def bajar(s, url):
    for intento in range(3):
        try:
            r = s.get(url, timeout=600)
            if r.status_code == 200 and r.content[:2] == b'PK':
                return r.content
        except requests.RequestException:
            pass
        time.sleep(5)
    return None


def leer_productos(s):
    prods = {}
    for cat in CATEGORIAS:
        base = (f'{BASE}/reportes/spreadsheets/reporte_inventario.php?estatus=1&id_almacen={ALMACEN}&cate={cat}'
                f'&id_tipo_rotacion=&consignacion=&id_clasificacion_inventario=&linea=&costo=&mostrar_exi=on'
                f'&orden=V.cod_inv&multi_moneda=1&solo_sin_exi=&letra_desde=&letra_hasta=&precio_utilidad[]=venta')
        # Primero con existencia; después todos (para ver también los que están en cero)
        for extra in ('&solo_exi=on', ''):
            x = bajar(s, base + extra)
            if not x:
                continue
            for f in filas_excel(x):
                cod = str(f.get('CODIGO') or '').strip().upper()
                if not es_mio(cod, f.get('PRODUCTO')):
                    continue
                prods[cod] = {
                    'cod': cod, 'nombre': ' '.join(str(f.get('PRODUCTO') or '').split()), 'grupo': GRUPOS[cod[:4]],
                    'costo': round(num(f.get('COSTO UNI.')), 4), 'precio': round(num(f.get('PRECIO UNI.')), 4),
                    'iva': num(f.get('IVA')), 'existencia': num(f.get('EXISTENCIA')),
                }
    return list(prods.values())


def leer_ventas(s, f1, f2):
    dias = {}
    for cat in CATEGORIAS:
        url = (f'{BASE}/reportes/spreadsheets/utilidad_ventas.php?ida={ALMACEN}&f1={f1}&f2={f2}&cat={cat}&categorias={cat}'
               f'&ver=detalle&cod=&cli=&sub_cat=&vendedor=&id_zona=&origen_del_pedido=&clasificacion=&consignacion=&tipo=&t='
               f'&multi_moneda=1&sumar_iva=0&tipo_factura=&id_linea=&filtrar_por=fecha_factura&tipo_precio=&ordenar=I.cod_inv+ASC')
        x = bajar(s, url)
        if not x:
            aviso('warning', f'Emprendimiento: PLADE no entregó las ventas de la categoría {cat}')
            return None
        for f in filas_excel(x, ('FECHA', 'CODIGO', 'CANT. VENDIDA')):
            cod = str(f.get('CODIGO') or '').strip().upper()
            fecha = str(f.get('FECHA') or '')[:10]
            if not es_mio(cod, f.get('PRODUCTO')) or len(fecha) != 10:
                continue
            venta, util = num(f.get('VENTA')), num(f.get('UTILIDAD'))
            d = dias.setdefault((fecha, cod), {'fecha': fecha, 'cod': cod, 'cant': 0.0, 'costo': 0.0, 'venta': 0.0})
            d['cant'] += num(f.get('CANT. VENDIDA'))
            d['venta'] += venta
            d['costo'] += venta - util
    for d in dias.values():
        d['cant'], d['costo'], d['venta'] = round(d['cant'], 3), round(d['costo'], 4), round(d['venta'], 4)
    return list(dias.values())


def main():
    url = solo_sitio(os.environ.get('SUPABASE_URL'), '') if os.environ.get('SUPABASE_URL', '').strip() else ''
    key = os.environ.get('SUPABASE_SECRET', '').strip()
    if not url or not key:
        aviso('warning', 'Emprendimiento: faltan SUPABASE_URL o SUPABASE_SECRET')
        return
    if requests.get(f'{url}/rest/v1/emp_productos?select=cod&limit=1', headers=_sb_headers(key), timeout=60).status_code >= 300:
        aviso('warning', 'Emprendimiento: todavía no se ha corrido emprendimiento/supabase-emprendimiento.sql en Supabase. No se sube nada.')
        return
    s, inicio = entrar()
    tasa = buscar_tasa(s, inicio)
    h = _sb_headers(key, {'Prefer': 'resolution=merge-duplicates,return=minimal'})
    ahora = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

    prods = leer_productos(s)
    if len(prods) < 5:
        aviso('error', f'Emprendimiento: solo llegaron {len(prods)} productos; no se toca nada')
        sys.exit(1)
    for p in prods:
        p['actualizado'] = ahora
    # Los que ya no aparecen quedan con existencia 0 (no se borran: conservan su historial)
    requests.patch(f'{url}/rest/v1/emp_productos?cod=not.in.({",".join(p["cod"] for p in prods)})', headers=h,
                   data=json.dumps({'existencia': 0, 'actualizado': ahora}), timeout=120)
    r = requests.post(f'{url}/rest/v1/emp_productos?on_conflict=cod', headers=h, data=json.dumps(prods), timeout=120)
    if r.status_code >= 300:
        aviso('error', f'Emprendimiento: no se pudieron subir los productos ({r.status_code})')
        sys.exit(1)

    hoy = date.today()
    f1, f2 = (hoy - timedelta(days=DIAS_VENTAS)).isoformat(), (hoy + timedelta(days=1)).isoformat()
    ventas = leer_ventas(s, f1, f2)
    n_ventas = 'sin cambios'
    if ventas is not None:
        requests.delete(f'{url}/rest/v1/emp_ventas?fecha=gte.{f1}', headers=h, timeout=120)
        for i in range(0, len(ventas), 1000):
            r = requests.post(f'{url}/rest/v1/emp_ventas?on_conflict=fecha,cod', headers=h, data=json.dumps(ventas[i:i + 1000]), timeout=120)
            if r.status_code >= 300:
                aviso('error', f'Emprendimiento: no se pudieron subir las ventas ({r.status_code})')
                sys.exit(1)
        n_ventas = len(ventas)

    estado = [{'clave': 'sincronizado', 'valor': {'momento': ahora, 'productos': len(prods), 'ventas_desde': f1}, 'actualizado': ahora}]
    if tasa:
        estado.append({'clave': 'tasa_bcv', 'valor': {'tasa': tasa, 'momento': ahora}, 'actualizado': ahora})
    requests.post(f'{url}/rest/v1/emp_estado?on_conflict=clave', headers=h, data=json.dumps(estado), timeout=60)
    aviso('notice', f'Emprendimiento: {len(prods)} productos y {n_ventas} días-producto de ventas subidos a Supabase')
    log('listo')


if __name__ == '__main__':
    main()
