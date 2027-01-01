"""Consulta de solo lectura: existencias, precios y ventas recientes de los productos del emprendimiento.
El resultado se guarda cifrado porque el repositorio es público; en el registro solo salen conteos."""
import base64
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sync import entrar, aviso, buscar_tasa  # noqa: E402
from emprendimiento import leer_productos, leer_ventas  # noqa: E402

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


def cifrar(datos):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    k = Fernet.generate_key()
    import os
    llave = base64.b64decode(os.environ['LLAVE_B64']) if os.environ.get('LLAVE_B64', '').strip() else LLAVE_PUBLICA
    pub = serialization.load_pem_public_key(llave)
    ek = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    return json.dumps({'k': base64.b64encode(ek).decode(), 'd': Fernet(k).encrypt(datos).decode()})


s, inicio = entrar()
hoy = date.today()
res = {'tasa': buscar_tasa(s, inicio), 'productos': leer_productos(s),
       'ventas': leer_ventas(s, (hoy - timedelta(days=30)).isoformat(), (hoy + timedelta(days=1)).isoformat())}
Path('salida').mkdir(exist_ok=True)
Path('salida/consulta.enc').write_text(cifrar(json.dumps(res, ensure_ascii=False, default=str).encode()))
aviso('notice', f'Consulta lista: {len(res["productos"])} productos. Resultado cifrado.')
