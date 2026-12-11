"""Manager (CEO) agent: brief → blueprint, hires/fires by eval score, merges parallel work, critic step, approvals by email."""

from .blueprint import Blueprint, build, plan
from .roles import ROLES
from .sdk import Team, agent
from .team import Manager

__all__ = ["Blueprint", "Manager", "ROLES", "Team", "agent", "build", "plan"]
