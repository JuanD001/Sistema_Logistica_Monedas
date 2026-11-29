"""Abre el dashboard en modo HTTPS para usarlo desde el celular con micrófono.

Los navegadores del celular solo permiten el micrófono en páginas seguras (https).
Este script:
  1. crea (una sola vez) un certificado autofirmado en la carpeta cert/,
  2. muestra la dirección que debe abrir en el celular,
  3. inicia Streamlit con HTTPS.

Uso:  python iniciar_celular.py
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import socket
import subprocess
import sys
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
CERT = CARPETA / "cert" / "cert.pem"
CLAVE = CARPETA / "cert" / "key.pem"
PUERTO = 8501


def ips_locales() -> list[str]:
    ips = set()
    try:  # IP de la interfaz que sale a la red
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def crear_certificado(ips: list[str]) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Carro LIRA")])
    alt = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    alt += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    ahora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(nombre).issuer_name(nombre)
            .public_key(clave.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(ahora - dt.timedelta(days=1))
            .not_valid_after(ahora + dt.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .sign(clave, hashes.SHA256()))
    CERT.parent.mkdir(exist_ok=True)
    CLAVE.write_bytes(clave.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.TraditionalOpenSSL,
                                          serialization.NoEncryption()))
    CERT.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def main() -> None:
    ips = ips_locales()
    if not (CERT.exists() and CLAVE.exists()):
        print("Creando certificado HTTPS (solo la primera vez)...")
        crear_certificado(ips)

    print("\n" + "=" * 62)
    print(" En el CELULAR (conectado a la misma red Wi-Fi) abra:")
    for ip in ips or ["<IP-del-computador>"]:
        print(f"     https://{ip}:{PUERTO}")
    print(" Si aparece 'La conexión no es privada': Configuración avanzada >")
    print(" Continuar. Luego permita el micrófono cuando lo pida.")
    print("=" * 62 + "\n")

    subprocess.run([sys.executable, "-m", "streamlit", "run", str(CARPETA / "app.py"),
                    "--server.address", "0.0.0.0", "--server.port", str(PUERTO),
                    "--server.sslCertFile", str(CERT), "--server.sslKeyFile", str(CLAVE)],
                   cwd=CARPETA, check=False)


if __name__ == "__main__":
    main()
