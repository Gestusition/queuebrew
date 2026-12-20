"""Generate Web Push keys into a new local settings file without printing them."""

import argparse
import base64
import os

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", help="New, private file outside the repository")
    parser.add_argument("subject", help="mailto: or https: contact")
    args = parser.parse_args()
    if "\n" in args.subject or "\r" in args.subject:
        parser.error("Provide a single contact URI.")
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as file:
        file.write(
            f"VAPID_PUBLIC_KEY={encode(public)}\nVAPID_PRIVATE_KEY={encode(private)}\nVAPID_SUBJECT={args.subject}\n"
        )
