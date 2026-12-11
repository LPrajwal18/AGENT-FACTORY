"""Manager (CEO) agent: brief → blueprint, hires/fires by eval score, merges parallel work, critic step, approvals by email."""

from .blueprint import Blueprint, build, plan
from .roles import ROLES
from .team import Manager
from .templates import TEMPLATES, template, templates

__all__ = ["Blueprint", "Manager", "ROLES", "TEMPLATES", "build", "plan", "template", "templates"]
