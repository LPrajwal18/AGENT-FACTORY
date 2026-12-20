"""Shared contracts between modules. Change only with a note in docs/ARCHITECTURE.md.

Every module depends on this file, never on another module's internals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    extra: dict[str, Any] = field(default_factory=dict)  # vendor extras, e.g. Gemini thought_signature


@dataclass
class Message:
    role: Role
    content: str
    name: str | None = None  # tool name when role == "tool"
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)  # assistant turns that requested tools
    extra: dict[str, Any] = field(default_factory=dict)  # vendor extras replayed on the next turn


@dataclass
class Usage:
    input_tokens: int = 0  # includes cached_tokens
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    extra: dict[str, Any] = field(default_factory=dict)  # vendor extras for the assistant turn


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema
    level: int = 0  # permission ladder: 0 read, 1 sandbox write, 2 network, 3 external write (approval), 4 never


@runtime_checkable
class Provider(Protocol):
    """providers/: one implementation per vendor; the user picks one model for all agents."""

    id: str

    async def chat(self, messages: list[Message], *, model: str, tools: list[ToolSpec] | None = None,
                   max_tokens: int = 4096, on_text: Callable[[str], None] | None = None) -> ChatResult: ...
    # on_text receives streamed text deltas; the returned ChatResult is always complete.

    async def embed(self, texts: list[str], *, model: str | None = None) -> list[list[float]]: ...


@runtime_checkable
class Tool(Protocol):
    """tools/: anything an agent can call. The runtime enforces `spec.level` before `run`."""

    spec: ToolSpec

    async def run(self, args: dict[str, Any], ctx: RunContext) -> str: ...


@dataclass
class AgentSpec:
    """manager/ produces these; runtime/ executes them."""

    id: str
    name: str
    role: str  # e.g. "coding", "research", "data", "qa", "monitor", "critic", "manager"
    system_prompt: str
    tools: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)  # e.g. ["rules/ponytail/AGENTS.md"] for coding agents
    token_slice: int = 0  # 0 = no per-agent slice


@dataclass
class RunContext:
    run_id: str
    agent_id: str
    workspace: str  # sandbox directory for level-1 writes
    approve: Any = None  # async callable(action: str, detail: dict) -> bool; email approval in prod


EventType = Literal[
    "run.start", "run.end", "plan", "llm", "tool", "handoff", "parallel.start", "parallel.merge",
    "debate", "critic", "memory.recall", "memory.write", "approval.request", "approval.result",
    "retry", "budget.downshift", "compact", "error",
]


@dataclass
class TraceEvent:
    """runtime/ emits these; api/ streams them; evals/ and budget/ consume them."""

    run_id: str
    type: EventType
    agent_id: str
    ts_ms: int
    name: str = ""
    dur_ms: int = 0
    usage: Usage | None = None
    data: dict[str, Any] = field(default_factory=dict)  # screenshots, sql, recall hits, ponytail band, ...


@runtime_checkable
class Agent(Protocol):
    spec: AgentSpec

    def run(self, task: str, ctx: RunContext) -> AsyncIterator[TraceEvent]: ...


@dataclass
class MemoryHit:
    text: str
    source: str  # vault note path or memory id
    score: float


@runtime_checkable
class MemoryStore(Protocol):
    """memory/: Markdown vault (Obsidian) + mem0 extraction + LanceDB vectors."""

    async def add(self, text: str, *, agent_id: str | None = None, source: str = "") -> str: ...

    async def recall(self, query: str, *, agent_id: str | None = None, k: int = 8) -> list[MemoryHit]: ...

    async def write_note(self, path: str, body: str) -> None: ...


@dataclass
class BudgetDecision:
    allowed: bool
    max_context: int  # per-call ceiling after any downshift
    reason: str = ""
    downshift: bool = False  # spend ahead of plan: summarize more, fewer parallel agents and critic rounds


@runtime_checkable
class BudgetGovernor(Protocol):
    """budget/: 1B cap; build-phase pool (500M to Dec 18), then the normal governor."""

    def open_brief(self, run_id: str, *, tokens: int = 0, slices: dict[str, int] | None = None) -> None: ...
    # tokens 0 = default brief budget (5M); slices = per-agent token caps within it

    def check(self, *, run_id: str, agent_id: str, est_tokens: int) -> BudgetDecision: ...

    def record(self, event: TraceEvent) -> None: ...

    def snapshot(self) -> dict[str, Any]: ...
