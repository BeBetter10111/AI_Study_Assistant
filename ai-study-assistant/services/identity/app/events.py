from asa_common.events import Relay

from app.core import database as coredb
from app.models import EventOutbox

relay = Relay(lambda: coredb.async_session(), EventOutbox)
