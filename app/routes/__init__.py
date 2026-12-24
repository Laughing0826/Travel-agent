"""The app's web addresses, one file for each function."""
from . import account, fares, importing, language, reminders, spending, trips

ROUTERS = [part.router for part in [account, fares, importing, language, reminders, spending, trips]]
