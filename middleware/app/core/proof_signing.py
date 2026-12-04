"""Signature Ed25519 des preuves publiées sur Hedera.

Message publié sur le topic : {"alg": "Ed25519", "proof": {...}, "signature": "<hex>"}
La signature porte sur la forme canonique de "proof" (clés triées, sans espaces).
Toute personne qui connaît la clé publique du middleware peut vérifier qu'une preuve
vient bien de lui et n'a pas été modifiée.
"""
import json
from enum import Enum
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ALGORITHM = "Ed25519"


class SignatureStatus(str, Enum):
    VALID = "VALID"
    INVALID = "INVALID"      # signature présente mais fausse : preuve falsifiée
    UNSIGNED = "UNSIGNED"    # message sans signature : origine inconnue


def canonical_proof(proof: dict) -> bytes:
    return json.dumps(proof, sort_keys=True, separators=(",", ":")).encode("utf-8")


class ProofSigner:
    def __init__(self, private_key: Ed25519PrivateKey):
        self._key = private_key
        self._public: Ed25519PublicKey = private_key.public_key()

    @classmethod
    def from_hex(cls, seed_hex: str) -> "ProofSigner":
        try:
            seed = bytes.fromhex(seed_hex.strip())
        except ValueError as e:
            raise ValueError("PROOF_SIGNING_KEY doit être en hexadécimal") from e
        if len(seed) != 32:
            raise ValueError("PROOF_SIGNING_KEY doit faire 32 octets (64 caractères hex)")
        return cls(Ed25519PrivateKey.from_private_bytes(seed))

    @classmethod
    def generate(cls) -> "ProofSigner":
        return cls(Ed25519PrivateKey.generate())

    def public_key_hex(self) -> str:
        return self._public.public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

    def wrap(self, proof_json: str) -> str:
        """Preuve JSON -> message signé, prêt à publier sur Hedera."""
        proof = json.loads(proof_json)
        signature = self._key.sign(canonical_proof(proof)).hex()
        return json.dumps({"alg": ALGORITHM, "proof": proof, "signature": signature},
                          sort_keys=True, separators=(",", ":"))

    def unwrap(self, message: dict) -> tuple[Optional[dict], SignatureStatus]:
        """Message lu sur Hedera -> (preuve, statut de la signature)."""
        proof = message.get("proof")
        signature = message.get("signature")
        if not isinstance(proof, dict) or not isinstance(signature, str):
            return message, SignatureStatus.UNSIGNED
        try:
            self._public.verify(bytes.fromhex(signature), canonical_proof(proof))
        except (InvalidSignature, ValueError):
            return proof, SignatureStatus.INVALID
        return proof, SignatureStatus.VALID
