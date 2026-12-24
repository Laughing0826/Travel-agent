"""The app's web addresses, one file for each function."""
from . import account, fares, language, reminders, trips

ROUTERS = [part.router for part in [account, fares, language, reminders, trips]]
