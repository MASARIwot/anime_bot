from services import db
from services.coffee_data import (
    ANIME_PAIRINGS,
    DEFAULT_MENU,
    EXTRAS,
    MOOD_PICKS,
    SECTION_LABELS,
)

__all__ = [
    "SECTION_LABELS",
    "DEFAULT_MENU",
    "EXTRAS",
    "ANIME_PAIRINGS",
    "MOOD_PICKS",
    "load_menu",
    "add_menu_item",
    "remove_menu_item",
    "update_menu_price",
    "format_menu",
    "menu_as_context",
    "pairings_as_context",
]


async def load_menu() -> dict:
    menu: dict[str, dict[str, dict[str, str]]] = {
        section: {} for section in SECTION_LABELS
    }
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT section, name, price, desc FROM menu_items"
        ) as cur:
            rows = await cur.fetchall()
    for section, name, price, desc in rows:
        menu.setdefault(section, {})[name] = {"price": price, "desc": desc}
    return menu


async def add_menu_item(section: str, name: str, price: str, desc: str) -> None:
    async with db.get_db() as conn:
        await conn.execute(
            "INSERT OR REPLACE INTO menu_items (section, name, price, desc) VALUES (?, ?, ?, ?)",
            (section, name, price, desc),
        )
        await conn.commit()


async def remove_menu_item(section: str, name: str) -> bool:
    async with db.get_db() as conn:
        cur = await conn.execute(
            "DELETE FROM menu_items WHERE section = ? AND name = ?", (section, name)
        )
        await conn.commit()
        return cur.rowcount > 0


async def update_menu_price(name: str, new_price: str) -> bool:
    """Update price for the first menu item matching `name` across all sections."""
    async with db.get_db() as conn:
        cur = await conn.execute(
            "UPDATE menu_items SET price = ? WHERE name = ?", (new_price, name)
        )
        await conn.commit()
        return cur.rowcount > 0


async def format_menu() -> str:
    menu = await load_menu()
    lines = ["*Menu*\n"]
    for section, items in menu.items():
        if not items:
            continue
        lines.append(f"*{SECTION_LABELS[section]}*")
        for name, info in items.items():
            lines.append(f"  *{name}* — {info['price']} UAH\n  _{info['desc']}_")
        lines.append("")
    lines.append("*Extras*")
    for name, price in EXTRAS.items():
        lines.append(f"  {name} — {price}")
    return "\n".join(lines)


async def menu_as_context() -> str:
    menu = await load_menu()
    items = []
    for section, drinks in menu.items():
        for name, info in drinks.items():
            items.append(
                f"{name} ({SECTION_LABELS[section]}): {info['desc']} — {info['price']} UAH"
            )
    return "\n".join(items)


def pairings_as_context() -> str:
    """Curated anime/mood → drink pairings, so recommendations stay consistent
    instead of being invented fresh by the model each time."""
    lines = ["Anime pairings:"]
    for anime, (drink, note) in ANIME_PAIRINGS.items():
        lines.append(f"- {anime.title()}: {drink} — {note}")
    lines.append("\nMood picks:")
    for mood, (drink, note) in MOOD_PICKS.items():
        lines.append(f"- {mood}: {drink} — {note}")
    return "\n".join(lines)
