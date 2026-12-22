"""Port the turn pipeline calls once Yuko has decided to reply."""

from __future__ import annotations

from typing import Protocol

from yuko.domain.turn import TurnRequest


class TurnAdmission(Protocol):
    """Work that only makes sense for a turn she will answer.

    The presentation layer shows the typing cue and attaches vision media
    here, so ignored lines and opted-out people never see «друкує…» and
    never cost a media download.
    """

    async def open(self, request: TurnRequest) -> TurnRequest: ...


class SilentAdmission:
    """Default when the caller has nothing to start: the request passes through."""

    async def open(self, request: TurnRequest) -> TurnRequest:
        return request
