from __future__ import annotations

import pytest

from yuko.integrations.web_search import DuckDuckGoSearch, normalize_query


class _ForbiddenInstantSession:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, params=None, **_kwargs):
        return _StatusResponse(403, "<html>blocked</html>")


class _HtmlOkSession:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def post(self, url, data=None, **_kwargs):
        html = (
            '<a class="result__a" href="https://example.test/ddr5">DDR5 Mezha</a>'
            '<a class="result__snippet">Server DDR5 dropped in price</a>'
        )
        return _StatusResponse(200, html)


class _StatusResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise Exception(f"{self.status}, message='Forbidden', url='https://api.duckduckgo.com/'")

    async def json(self, content_type=None):
        return {}

    async def text(self) -> str:
        return self._body


def test_normalize_query_strips_search_command_words() -> None:
    assert normalize_query("погугли Mezha DDR5 news") == "mezha ddr5 news"
    assert normalize_query("google please find Mushishi") == "please mushishi"
    assert normalize_query("Погугли") == ""


@pytest.mark.asyncio
async def test_results_falls_back_to_html_when_instant_forbidden(monkeypatch) -> None:
    sessions = iter([_ForbiddenInstantSession, _HtmlOkSession])

    def fake_session(*args, **kwargs):
        return next(sessions)(*args, **kwargs)

    monkeypatch.setattr("yuko.integrations.web_search.aiohttp.ClientSession", fake_session)
    found = await DuckDuckGoSearch().results("Mezha DDR5", limit=3)
    assert len(found) == 1
    assert found[0]["title"] == "DDR5 Mezha"
    assert found[0]["url"] == "https://example.test/ddr5"
    assert "DDR5" in found[0]["snippet"]
