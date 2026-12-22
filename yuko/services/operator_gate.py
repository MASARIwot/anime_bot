"""Operator command gate: ADMIN_IDS only inside MAINTENANCE_CHAT_ID."""

from __future__ import annotations

from yuko.settings import ConfigLoader


class MaintenanceOperatorGate:
    """Allow `/stats` and `/docs` for configured admins in the maintenance chat."""

    def __init__(self, config: ConfigLoader) -> None:
        self._config = config

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        if user_id not in self._config.admin_ids:
            return False
        return int(chat_id) == int(self._config.maintenance_chat_id)
