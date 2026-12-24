"""The app's web addresses, one file for each function."""
from . import account, assistant, drive, fares, importing, language, maps, reminders, spending, trips

ROUTERS = [part.router for part in [account, assistant, drive, fares, importing, language, maps, reminders, spending, trips]]
