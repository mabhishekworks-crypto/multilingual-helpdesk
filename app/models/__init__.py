"""Importing this package registers every table on Base.metadata."""
from app.models.queue import Queue, RoutingRule
from app.models.setting import AppSetting
from app.models.ticket import AgentCorrection, Message, Ticket, TicketEvent
from app.models.user import User

__all__ = ["AgentCorrection", "AppSetting", "Message", "Queue", "RoutingRule",
           "Ticket", "TicketEvent", "User"]
