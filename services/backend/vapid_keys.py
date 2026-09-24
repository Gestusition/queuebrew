import base64

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


private_key = ec.generate_private_key(ec.SECP256R1())
private_bytes = private_key.private_numbers().private_value.to_bytes(32, "big")
public_bytes = private_key.public_key().public_bytes(
    Encoding.X962, PublicFormat.UncompressedPoint
)
print(f"VAPID_PUBLIC_KEY={encode(public_bytes)}")
print(f"VAPID_PRIVATE_KEY={encode(private_bytes)}")
