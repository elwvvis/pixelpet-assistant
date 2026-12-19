import hashlib
import ssl
from pathlib import Path

from pixelpet.errors import PetError

_ROOT_SHA256 = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"


def tls_context() -> ssl.SSLContext:
    try:
        pem = Path(__file__).with_name("russian_trusted_root_ca.pem").read_text(encoding="ascii")
        der = ssl.PEM_cert_to_DER_cert(pem)
        if hashlib.sha256(der).hexdigest() != _ROOT_SHA256:
            raise ValueError
        context = ssl.create_default_context()
        context.load_verify_locations(cadata=der)
        return context
    except (ValueError, OSError):
        raise PetError("Не удалось проверить сертификат GigaChat. Проверьте установку.") from None
