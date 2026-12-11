"""Agent Factory backend. Module boundaries are listed in docs/ARCHITECTURE.md.

`from agent_factory import Agent, Team, tool` is the developer SDK (see agent_factory/sdk.py and examples/).
"""


def __getattr__(name: str):
    # lazy: importing a submodule (e.g. agent_factory.interfaces) must not pull in the whole stack
    if name in ("Agent", "Team", "tool", "Result"):
        from . import sdk
        return getattr(sdk, name)
    raise AttributeError(name)
