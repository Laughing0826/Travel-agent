"""The app's web addresses, one file for each function."""
from . import account, language, reminders

ROUTERS = [part.router for part in [account, language, reminders]]
