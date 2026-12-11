"""Memory: Obsidian-compatible Markdown vault, fact extraction/recall, LanceDB vectors, redaction, trace retention."""

from .redact import redact
from .retention import purge_traces
from .store import LocalMemory, chunks, local_embedder, provider_embedder
from .vault import Vault

__all__ = ["LocalMemory", "Vault", "chunks", "local_embedder", "provider_embedder", "purge_traces", "redact"]
