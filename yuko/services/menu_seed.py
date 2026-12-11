"""Seed the shared café menu when the table is empty."""

from __future__ import annotations

from yuko.repositories.menu import MenuRepository

DEFAULT_MENU: dict[str, dict[str, tuple[str, str]]] = {
    "coffee": {
        "Espresso": ("50", "Classic single shot"),
        "Doppio": ("70", "Double espresso"),
        "Cortado": ("60", "Espresso with a touch of milk"),
        "Macchiato": ("60", "Espresso marked with foam"),
        "Americano": ("65 / 85", "180ml / 250ml"),
        "Cappuccino": ("80 / 95", "180ml / 350ml"),
        "Latte": ("85 / 95", "250ml / 350ml"),
        "Raf": ("100", "Cream-based espresso, 250ml"),
        "Flat White": ("100", "Strong and velvety, 250ml"),
        "Cappuorange": ("115", "Cappuccino with orange, 350ml"),
        "Filter": ("75", "Brewed filter coffee, 250ml"),
        "V60": ("90", "Pour-over, 250ml"),
        "Cacao": ("60 / 75", "250ml / 350ml"),
        "Hot Milk": ("35/45/55", "180ml / 250ml / 350ml"),
        "Hot Chocolate": ("90", "Rich hot chocolate, 120ml"),
        "Kinko's Drink": ("140", "House signature, 250ml — ask Yuko what's in it"),
        "Ginko's Drink": ("140", "House signature, 250ml — mysterious"),
    },
    "tea": {
        "Matcha (ceremonial)": ("160", "Premium ceremonial grade"),
        "Sencha": ("70 / 140", "300ml / teapot"),
        "Sencha Yabukita": ("90 / 180", "300ml / teapot"),
        "Hojicha": ("90 / 180", "Roasted green tea, 300ml / teapot"),
        "Genmaicha": ("70 / 140", "Green tea + roasted rice, 300ml / teapot"),
        "Kukicha": ("70 / 140", "Twig tea, light and sweet, 300ml / teapot"),
        "Wakocha": ("100 / 200", "Japanese black tea, 300ml / teapot"),
        "Gyokuro": ("100 / 200", "Shaded premium green tea, 300ml / teapot"),
        "Kabusecha": ("90 / 180", "Semi-shaded tea, 300ml / teapot"),
        "Japanese Oolong": ("90 / 180", "300ml / teapot"),
        "Tea Selection": ("40 / 80", "Assorted teas, 300ml / teapot"),
        "Matcha Latte": ("120", "250ml"),
        "Hojicha Latte": ("110", "250ml"),
        "Wakocha Latte": ("110", "250ml"),
    },
    "cold": {
        "Espresso Tonic": ("115", "Espresso + tonic, 250ml"),
        "Matcha Tonic": ("140", "Matcha + tonic, 250ml"),
        "Iced Americano": ("90", "250ml"),
        "Iced Latte": ("105", "350ml"),
        "Iced Cappuorange": ("140", "350ml"),
        "Iced Filter": ("85", "250ml"),
        "Iced Anchan": ("85", "Butterfly pea tea, turns purple, 350ml"),
        "Iced Matcha Latte": ("130", "350ml"),
        "Iced Strawberry Matcha Latte": ("140", "350ml"),
        "Iced Hojicha Latte": ("130", "350ml"),
        "Iced Wakocha Latte": ("130", "350ml"),
        "Mojito Lemonade": ("110", "350ml"),
        "Mango Passion Fruit Lemonade": ("110", "350ml"),
        "Strawberry Lemonade": ("110", "350ml"),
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
