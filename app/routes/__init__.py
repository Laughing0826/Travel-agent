"""The app's web addresses, one file for each function."""
from . import language, reminders

ROUTERS = [part.router for part in [language, reminders]]
