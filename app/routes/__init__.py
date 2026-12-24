"""The app's web addresses, one file for each function."""
from . import language

ROUTERS = [part.router for part in [language]]
