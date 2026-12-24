"""The app's web addresses, one file for each function."""
from . import account, fares, language, reminders

ROUTERS = [part.router for part in [account, fares, language, reminders]]
