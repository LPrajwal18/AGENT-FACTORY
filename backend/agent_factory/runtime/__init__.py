"""Runs agents: the plan/tool/observe loop, retries, context compaction, traces and replay.

Parallel waves, merges and re-plans are the Manager's (manager/team.py); it gets agents from `hirer(...)`.
"""

from .agent import LLMAgent, hirer
from .trace import ReplayProvider, TraceStore, record, replay

__all__ = ["LLMAgent", "ReplayProvider", "TraceStore", "hirer", "record", "replay"]
