"""Events this service sends, written in the same transaction as the change they announce (asa_common/events.py)."""
from asa_common.events import Relay

from app.core import database as coredb
from app.models import EventOutbox

relay = Relay(lambda: coredb.async_session(), EventOutbox)
