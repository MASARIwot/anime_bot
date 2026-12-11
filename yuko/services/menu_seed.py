"""Seed the shared café menu when the table is empty."""

from __future__ import annotations

from yuko.repositories.menu import MenuRepository

DEFAULT_MENU: dict[str, dict[str, tuple[str, str]]] = {
    "coffee": {
        "Espresso": ("50", "Classic single shot"),
        "Doppio": ("70", "Double espresso"),
        "Cortado": ("60", "Espresso with a touch of milk"),
        "Latte": ("85 / 95", "250ml / 350ml"),
        "Cappuccino": ("80 / 95", "180ml / 350ml"),
        "Flat White": ("100", "Strong and velvety, 250ml"),
        "V60": ("90", "Pour-over, 250ml"),
        "Filter": ("75", "Brewed filter coffee, 250ml"),
    },
    "tea": {
        "Matcha (ceremonial)": ("160", "Premium ceremonial grade"),
        "Matcha Latte": ("120", "250ml"),
        "Hojicha": ("90 / 180", "Roasted green tea, 300ml / teapot"),
        "Sencha": ("70 / 140", "300ml / teapot"),
    },
    "cold": {
        "Iced Latte": ("105", "350ml"),
        "Iced Matcha Latte": ("130", "350ml"),
        "Espresso Tonic": ("115", "Espresso + tonic, 250ml"),
    },
}


async def seed_menu_if_empty(menu: MenuRepository) -> int:
    if await menu.list_all():
        return 0
    count = 0
    for section, items in DEFAULT_MENU.items():
        for name, (price, description) in items.items():
            await menu.upsert(section=section, name=name, price=price, description=description)
            count += 1
    return count
