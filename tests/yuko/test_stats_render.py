"""Lock operator /stats Telegram layout: UA table, status marks, retention wrap."""

from __future__ import annotations

import html
import re

import pytest
from aiogram.types import Chat, User

from yuko.domain.metrics import (
    DEFAULT_STATS_HOURS,
    MetricAggregate,
    MetricName,
    StatsSnapshot,
)
from yuko.services.metrics.render import (
    RETENTION_LINE_MAX,
    STATUS_FAIL,
    STATUS_OK,
    STATUS_SLOW,
    StatsRenderer,
    format_duration,
    retention_plain_lines,
    status_mark,
)
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.admin import stats_command


_TAG = re.compile(r"</?([a-z]+)(?:\s[^>]*)?>")
_ALLOWED_TAGS = frozenset({"b", "pre"})


def _agg(
    name: str,
    *,
    count: int,
    errors: int = 0,
    p50: float,
    p95: float,
    peak: float,
) -> MetricAggregate:
    return MetricAggregate(
        name=name,
        count=count,
        errors=errors,
        p50_ms=p50,
        p95_ms=p95,
        max_ms=peak,
    )


def _live_snapshot() -> StatsSnapshot:
    """Numbers from the live Maintenance /stats the owner called poorly formatted."""
    return StatsSnapshot(
        hours=DEFAULT_STATS_HOURS,
        aggregates=(
            _agg(MetricName.HANDLER_TURN, count=133, p50=3961, p95=4727, peak=15726),
            _agg(MetricName.LLM_VIBE, count=75, p50=1094, p95=1174, peak=2776),
            _agg(MetricName.LLM_INTENT, count=70, p50=1249, p95=1358, peak=4470),
            _agg(MetricName.LLM_REPLY, count=73, p50=3269, p95=3535, peak=7273),
            _agg(MetricName.TOOL_ANIME, count=1, p50=5506, p95=5506, peak=5506),
            _agg(MetricName.TOOL_WEB, count=9, p50=526, p95=527, peak=1006),
            _agg(MetricName.TOOL_FRANCHISE, count=5, p50=0.1, p95=0.1, peak=0.1),
            _agg(MetricName.TOOL_ENTITY_LOOKUP, count=5, p50=6197, p95=6197, peak=8501),
            _agg(MetricName.API_JIKAN, count=16, errors=16, p50=2502, p95=2502, peak=2502),
            _agg(MetricName.API_ANILIST, count=6, p50=161, p95=164, peak=198),
            _agg(MetricName.API_STEAM, count=10, p50=204, p95=214, peak=229),
            _agg(MetricName.API_STEAM_NEWS, count=102, p50=325, p95=453, peak=1321),
            _agg(MetricName.API_DDG, count=24, errors=12, p50=283, p95=416, peak=839),
            _agg(MetricName.API_TELEGRAPH, count=2, p50=70, p95=78, peak=79),
            _agg(MetricName.API_GENSHIN, count=6, p50=52, p95=70, peak=76),
            _agg(MetricName.API_STARRAIL, count=7, p50=37, p95=64, peak=80),
            _agg(MetricName.API_WARHAMMER, count=9, p50=94, p95=682, peak=1198),
            _agg(MetricName.API_IMAGE, count=4, p50=1257, p95=1553, peak=2103),
            _agg(MetricName.API_OTHER, count=1, errors=1, p50=5729, p95=5729, peak=5729),
        ),
    )


def _plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _assert_telegram_html(text: str) -> None:
    assert "<pre>" in text and "</pre>" in text
    assert "&lt;pre&gt;" not in text
    assert "&lt;b&gt;" not in text
    leftover = _TAG.sub("", text)
    assert "<" not in leftover and ">" not in leftover
    stack: list[str] = []
    for match in _TAG.finditer(text):
        raw = match.group(0)
        name = match.group(1)
        assert name in _ALLOWED_TAGS
        if raw.startswith("</"):
            assert stack and stack[-1] == name
            stack.pop()
        else:
            stack.append(name)
    assert stack == []
    # Telegram forbids pre/code inside bold, italic, and the reverse pairing.
    assert "<b>" not in "".join(re.findall(r"<pre>.*?</pre>", text, flags=re.S))


_LIVE_UA_PLAIN = """\
Yuko /stats
Вікно: останні 6 год
Хвилинні згортки + свіжий хвіст
🟢 норма  🟡 повільно  🔴 помилки

Обробники
   назва   n пом  p50  p95  макс
🟡 хід   133   · 4.0с 4.7с 15.7с

Модель
   назва      n пом  p50  p95 макс
🟢 вайб      75   · 1.1с 1.2с 2.8с
🟢 намір     70   · 1.2с 1.4с 4.5с
🟡 відповідь 73   · 3.3с 3.5с 7.3с

Зовнішні інструменти
   назва    n пом   p50   p95  макс
🟡 аніме    1   ·  5.5с  5.5с  5.5с
🟢 веб      9   · 526мс 527мс  1.0с
🟢 франшиза 5   · 0.1мс 0.1мс 0.1мс
🟡 пошук    5   ·  6.2с  6.2с  8.5с

Вихідний HTTP
   назва        n пом   p50   p95  макс
🔴 jikan       16  16  2.5с  2.5с  2.5с
🟢 anilist      6   · 161мс 164мс 198мс
🟢 steam       10   · 204мс 214мс 229мс
🟢 steam news 102   · 325мс 453мс  1.3с
🔴 ddg         24  12 283мс 416мс 839мс
🟢 telegraph    2   ·  70мс  78мс  79мс
🟢 genshin      6   ·  52мс  70мс  76мс
🟢 starrail     7   ·  37мс  64мс  80мс
🟢 warhammer    9   ·  94мс 682мс  1.2с
🟢 фото         4   ·  1.3с  1.6с  2.1с
🔴 інше         1   1  5.7с  5.7с  5.7с

Зберігання
сирі → хвилина ~90 с
хвилини зберігаються 48 год
погодинні зберігаються 14 дн
сирих макс. 20 000
лише аварійний запобіжник
"""


def test_live_sample_plain_layout_is_locked() -> None:
    assert _plain(StatsRenderer().render(_live_snapshot())) == _LIVE_UA_PLAIN.rstrip("\n")


def test_ua_layout_is_default_pre_table() -> None:
    text = StatsRenderer().render(_live_snapshot())
    _assert_telegram_html(text)
    assert text.startswith("<b>Yuko /stats</b>")
    assert "Вікно: останні 6 год" in text
    assert "Обробники" in text
    assert "Модель" in text
    assert "Зовнішні інструменти" in text
    assert "Вихідний HTTP" in text
    assert "Handlers" not in text
    assert "External tools" not in text
    assert "n=" not in text
    assert "p50=" not in text
    assert "err=" not in text
    pre_blocks = re.findall(r"<pre>(.*?)</pre>", text, flags=re.S)
    assert pre_blocks
    header = html.unescape(pre_blocks[0]).splitlines()[0]
    assert "назва" in header
    assert "пом" in header
    assert "p50" in header
    assert "макс" in header


def test_english_layout_when_language_is_en() -> None:
    text = StatsRenderer().render(_live_snapshot(), language="en")
    _assert_telegram_html(text)
    assert "Window: last 6 h" in text
    assert "Handlers" in text
    assert "External tools" in text
    assert "Outbound HTTP" in text
    assert "Retention" in text
    assert "Обробники" not in text
    header = html.unescape(re.findall(r"<pre>(.*?)</pre>", text, flags=re.S)[0]).splitlines()[0]
    assert "name" in header
    assert "err" in header
    assert "max" in header


def test_large_latencies_render_as_seconds() -> None:
    assert format_duration(3961, language="uk") == "4.0с"
    assert format_duration(526, language="uk") == "526мс"
    assert format_duration(0.1, language="uk") == "0.1мс"
    assert format_duration(3961, language="en") == "4.0s"
    text = StatsRenderer().render(_live_snapshot())
    plain = _plain(text)
    assert "4.0с" in plain
    assert "15.7с" in plain
    assert "3961ms" not in plain
    assert "3961мс" not in plain


def test_status_marks_flag_errors_and_slow_rows() -> None:
    snapshot = _live_snapshot()
    by_name = {row.name: row for row in snapshot.aggregates}
    assert status_mark(by_name[MetricName.API_JIKAN]) == STATUS_FAIL
    assert status_mark(by_name[MetricName.API_DDG]) == STATUS_FAIL
    assert status_mark(by_name[MetricName.HANDLER_TURN]) == STATUS_SLOW
    assert status_mark(by_name[MetricName.LLM_REPLY]) == STATUS_SLOW
    assert status_mark(by_name[MetricName.TOOL_FRANCHISE]) == STATUS_OK
    assert status_mark(by_name[MetricName.API_STEAM]) == STATUS_OK

    plain = _plain(StatsRenderer().render(snapshot))
    jikan = next(line for line in plain.splitlines() if "jikan" in line)
    steam_row = next(
        line
        for line in plain.splitlines()
        if "steam" in line and "steam news" not in line
    )
    turn = next(line for line in plain.splitlines() if "хід" in line)
    assert jikan.startswith(STATUS_FAIL)
    assert "16" in jikan
    assert steam_row.startswith(STATUS_OK)
    assert turn.startswith(STATUS_SLOW)
    assert STATUS_FAIL in plain
    assert STATUS_SLOW in plain
    assert STATUS_OK in plain


def test_retention_lines_do_not_wrap_mid_phrase() -> None:
    for language, cap in (("uk", "20 000"), ("en", "20,000")):
        lines = retention_plain_lines(language)
        assert all(len(line) <= RETENTION_LINE_MAX for line in lines)
        joined = "\n".join(lines)
        assert cap in joined
        # The live wrap split "Max" from "raw 20,000". Keep the cap phrase on one line.
        cap_line = next(line for line in lines if cap in line)
        assert cap in cap_line
        assert "Max" not in cap_line
        text = StatsRenderer().render(_live_snapshot(), language=language)
        plain_lines = _plain(text).splitlines()
        title = "Зберігання" if language == "uk" else "Retention"
        start = plain_lines.index(title)
        rendered = [line for line in plain_lines[start + 1 :] if line]
        assert rendered == list(lines)
        assert all(len(line) <= RETENTION_LINE_MAX for line in rendered)
        assert not any(line.strip() == "Max" for line in plain_lines)
        assert not any(line.startswith("raw 20") for line in plain_lines)


def test_empty_window_stays_ukrainian_without_a_table() -> None:
    text = StatsRenderer().render(StatsSnapshot(hours=6, aggregates=()))
    leftover = _TAG.sub("", text)
    assert "<" not in leftover and ">" not in leftover
    assert "&lt;" not in text
    assert "Поки немає семплів у вікні." in text
    assert "<pre>" not in text
    assert "Вікно: останні 6 год" in text


def _display_width(text: str) -> int:
    width = 0
    for char in text:
        code = ord(char)
        width += 2 if code >= 0x1F300 else 1
    return width


def test_pre_rows_keep_columns_aligned() -> None:
    text = StatsRenderer().render(_live_snapshot())
    for block in re.findall(r"<pre>(.*?)</pre>", text, flags=re.S):
        rows = html.unescape(block).splitlines()
        widths = {_display_width(row) for row in rows}
        assert len(widths) == 1


class _ReplyMessage:
    def __init__(self, *, user_id: int, chat_id: int, language_code: str) -> None:
        self.from_user = User(
            id=user_id, is_bot=False, first_name="Admin", language_code=language_code
        )
        self.chat = Chat(id=chat_id, type="supergroup", title="Staff")
        self.text = "/stats"
        self.replies: list[str] = []

    async def reply(self, text: str, **_kwargs) -> None:
        self.replies.append(text)


class _Stats:
    def __init__(self, gate: MaintenanceOperatorGate) -> None:
        self._gate = gate
        self.language: str | None = None

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def render(self, *, language: str = "uk") -> str:
        self.language = language
        return StatsRenderer().render(_live_snapshot(), language=language)


@pytest.mark.asyncio
async def test_stats_handler_uses_admin_language(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="mvsyukobot")
    admin = settings.admin_ids[0]
    uk_stats = _Stats(gate)
    en_stats = _Stats(gate)
    uk_message = _ReplyMessage(
        user_id=admin, chat_id=settings.maintenance_chat_id, language_code="uk"
    )
    en_message = _ReplyMessage(
        user_id=admin, chat_id=settings.maintenance_chat_id, language_code="en"
    )

    await stats_command(uk_message, bot, uk_stats)  # type: ignore[arg-type]
    await stats_command(en_message, bot, en_stats)  # type: ignore[arg-type]

    assert uk_stats.language == "uk"
    assert en_stats.language == "en"
    assert "Обробники" in uk_message.replies[0]
    assert "Handlers" in en_message.replies[0]
