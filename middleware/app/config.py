"""Configuration lue depuis les variables d'environnement (voir .env.example)."""
import os
from dataclasses import dataclass


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    use_mocks: bool = _bool("USE_MOCKS", True)
    use_mock_corda: bool = _bool("USE_MOCK_CORDA", _bool("USE_MOCKS", True))
    use_mock_hedera: bool = _bool("USE_MOCK_HEDERA", _bool("USE_MOCKS", True))
    storage_dir: str = os.getenv("STORAGE_DIR", "./data/storage")
    sync_db_path: str = os.getenv("SYNC_DB_PATH", "./data/sync.db")
    poll_interval_s: float = float(os.getenv("POLL_INTERVAL_S", "2"))

    hedera_topic_id: str = os.getenv("HEDERA_TOPIC_ID", "")
    hedera_account_id: str = os.getenv("HEDERA_ACCOUNT_ID", "")
    hedera_private_key: str = os.getenv("HEDERA_PRIVATE_KEY", "")
    mirror_node_url: str = os.getenv("MIRROR_NODE_URL", "https://testnet.mirrornode.hedera.com")

    corda_bridge_url: str = os.getenv("CORDA_BRIDGE_URL", "http://localhost:10050")
    corda_bridge_api_key: str = os.getenv("CORDA_BRIDGE_API_KEY", "")

    # Clé Ed25519 (32 octets en hex) qui signe les preuves publiées sur Hedera.
    proof_signing_key: str = os.getenv("PROOF_SIGNING_KEY", "")

    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
    ollama_timeout_s: float = float(os.getenv("OLLAMA_TIMEOUT_S", "120"))
    security_admin_key: str = os.getenv("SECURITY_ADMIN_KEY", "")
