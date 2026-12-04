"""Generate the secrets used by the middleware and the Corda bridge.

Prints lines to paste into .env (never commit them). Run once, keep the output safe.
The Corda bridge and deployNodes read the same variables from the environment.
"""
import secrets

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

key = Ed25519PrivateKey.generate()
seed = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()
public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

print(f"PROOF_SIGNING_KEY={seed}")
print(f"CORDA_BRIDGE_API_KEY={secrets.token_urlsafe(32)}")
print(f"CORDA_RPC_PASSWORD={secrets.token_urlsafe(24)}")
print(f"# Proof verification public key (safe to share): {public}")
