"""Messages exchanged with browser clients."""

import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.domain.resolutions import RESOLUTION_MS


class InvalidClientMessage(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SubscribeCommand(BaseModel):
    type: Literal["subscribe"]
    exchange: str
    market_id: int = Field(ge=0)
    resolution: str


class UnsubscribeCommand(BaseModel):
    type: Literal["unsubscribe"] = "unsubscribe"


ClientCommand = SubscribeCommand | UnsubscribeCommand


def parse_client_message(raw: str) -> ClientCommand:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidClientMessage("Message is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise InvalidClientMessage("Message must be a JSON object")
    kind = payload.get("type")
    if kind == "unsubscribe":
        return UnsubscribeCommand()
    if kind != "subscribe":
        raise InvalidClientMessage("Unsupported message type")
    try:
        command = SubscribeCommand.model_validate(payload)
    except ValidationError as exc:
        raise InvalidClientMessage("Invalid subscribe message") from exc
    if command.exchange != "lighter":
        raise InvalidClientMessage(f"Unknown exchange '{command.exchange}'")
    if command.resolution not in RESOLUTION_MS:
        raise InvalidClientMessage(f"Unsupported resolution '{command.resolution}'")
    return command
