import json
from pathlib import Path

MENU_FILE = Path("data/menu.json")

SECTION_LABELS = {
    "coffee": "☕ Coffee",
    "tea":    "🍵 Tea",
    "cold":   "🧊 Cold Drinks",
}

DEFAULT_MENU = {
    "coffee": {
        "Espresso":        {"price": "50",        "desc": "Classic single shot"},
        "Doppio":          {"price": "70",        "desc": "Double espresso"},
        "Cortado":         {"price": "60",        "desc": "Espresso with a touch of milk"},
        "Macchiato":       {"price": "60",        "desc": "Espresso marked with foam"},
        "Americano":       {"price": "65 / 85",   "desc": "180ml / 250ml"},
        "Cappuccino":      {"price": "80 / 95",   "desc": "180ml / 350ml"},
        "Latte":           {"price": "85 / 95",   "desc": "250ml / 350ml"},
        "Raf":             {"price": "100",       "desc": "Cream-based espresso, 250ml"},
        "Flat White":      {"price": "100",       "desc": "Strong and velvety, 250ml"},
        "Cappuorange":     {"price": "115",       "desc": "Cappuccino with orange, 350ml"},
        "Filter":          {"price": "75",        "desc": "Brewed filter coffee, 250ml"},
        "V60":             {"price": "90",        "desc": "Pour-over, 250ml"},
        "Cacao":           {"price": "60 / 75",   "desc": "250ml / 350ml"},
        "Hot Milk":        {"price": "35/45/55",  "desc": "180ml / 250ml / 350ml"},
        "Hot Chocolate":   {"price": "90",        "desc": "Rich hot chocolate, 120ml"},
        "Kinko's Drink":   {"price": "140",       "desc": "House signature, 250ml — ask Yuko what's in it 👀"},
        "Ginko's Drink":   {"price": "140",       "desc": "House signature, 250ml — mysterious"},
    },
    "tea": {
        "Matcha (ceremonial)": {"price": "160",       "desc": "Premium ceremonial grade"},
        "Sencha":              {"price": "70 / 140",  "desc": "300ml / teapot"},
        "Sencha Yabukita":     {"price": "90 / 180",  "desc": "300ml / teapot"},
        "Hojicha":             {"price": "90 / 180",  "desc": "Roasted green tea, 300ml / teapot"},
        "Genmaicha":           {"price": "70 / 140",  "desc": "Green tea + roasted rice, 300ml / teapot"},
        "Kukicha":             {"price": "70 / 140",  "desc": "Twig tea, light and sweet, 300ml / teapot"},
        "Wakocha":             {"price": "100 / 200", "desc": "Japanese black tea, 300ml / teapot"},
        "Gyokuro":             {"price": "100 / 200", "desc": "Shaded premium green tea, 300ml / teapot"},
        "Kabusecha":           {"price": "90 / 180",  "desc": "Semi-shaded tea, 300ml / teapot"},
        "Japanese Oolong":     {"price": "90 / 180",  "desc": "300ml / teapot"},
        "Tea Selection":       {"price": "40 / 80",   "desc": "Assorted teas, 300ml / teapot"},
        "Matcha Latte":        {"price": "120",       "desc": "250ml"},
        "Hojicha Latte":       {"price": "110",       "desc": "250ml"},
        "Wakocha Latte":       {"price": "110",       "desc": "250ml"},
    },
    "cold": {
        "Espresso Tonic":               {"price": "115", "desc": "Espresso + tonic, 250ml"},
        "Matcha Tonic":                 {"price": "140", "desc": "Matcha + tonic, 250ml"},
        "Iced Americano":               {"price": "90",  "desc": "250ml"},
        "Iced Latte":                   {"price": "105", "desc": "350ml"},
        "Iced Cappuorange":             {"price": "140", "desc": "350ml"},
        "Iced Filter":                  {"price": "85",  "desc": "250ml"},
        "Iced Anchan":                  {"price": "85",  "desc": "Butterfly pea tea, turns purple, 350ml"},
        "Iced Matcha Latte":            {"price": "130", "desc": "350ml"},
        "Iced Strawberry Matcha Latte": {"price": "140", "desc": "350ml"},
        "Iced Hojicha Latte":           {"price": "130", "desc": "350ml"},
        "Iced Wakocha Latte":           {"price": "130", "desc": "350ml"},
        "Mojito Lemonade":              {"price": "110", "desc": "350ml"},
        "Mango Passion Fruit Lemonade": {"price": "110", "desc": "350ml"},
        "Strawberry Lemonade":          {"price": "110", "desc": "350ml"},
    }
}

EXTRAS = {
    "Decaf":             "+5 / +10",
    "Latte art (b&w)":   "+20",
    "Latte art (color)": "+40",
    "Plant-based milk":  "+25 / +30 / +35",
    "Syrups":            "+10",
    "Honey":             "+15",
    "Mint":              "+5",
    "Lemon":             "+10",
}

ANIME_PAIRINGS = {
    "attack on titan":     ("Espresso Tonic",               "sharp, intense, no time to breathe"),
    "your lie in april":   ("Iced Wakocha Latte",           "bittersweet and quietly beautiful"),
    "spirited away":       ("Hojicha Latte",                "warm, nostalgic, like a memory"),
    "demon slayer":        ("Cappuorange",                  "bold with a surprising twist"),
    "one piece":           ("Filter",                       "long journey, keeps you going"),
    "chainsaw man":        ("Doppio",                       "no-nonsense, straight to the face"),
    "fruits basket":       ("Matcha Latte",                 "gentle, healing, wholesome"),
    "neon genesis":        ("Iced Anchan",                  "mysterious, deep purple, a little unsettling"),
    "my neighbor totoro":  ("Genmaicha",                    "cozy, earthy, childhood in a cup"),
    "jujutsu kaisen":      ("Espresso Tonic",               "high energy, unexpected combo"),
    "violet evergarden":   ("Gyokuro",                      "refined, delicate, emotional depth"),
    "cowboy bebop":        ("V60",                          "smooth, cool, and takes its time"),
}

MOOD_PICKS = {
    "strong":     ("Doppio",                        "straight double shot, no games"),
    "sweet":      ("Iced Strawberry Matcha Latte",  "creamy, fruity, pretty in pink"),
    "cozy":       ("Hojicha Latte",                 "roasted, warm, like a blanket in a cup"),
    "refreshing": ("Matcha Tonic",                  "bright green, zingy, actually wakes you up"),
    "chill":      ("Iced Anchan",                   "butterfly pea tea — turns purple, zero caffeine"),
    "special":    ("Kinko's Drink",                 "the house secret, just try it"),
    "focus":      ("V60",                           "clean, slow-brewed, made with intention"),
    "fancy":      ("Matcha (ceremonial)",            "160 UAH of pure ritual"),
}


def load_menu() -> dict:
    if MENU_FILE.exists():
        return json.loads(MENU_FILE.read_text(encoding="utf-8"))
    save_menu(DEFAULT_MENU)
    return DEFAULT_MENU


def save_menu(menu: dict):
    MENU_FILE.parent.mkdir(exist_ok=True)
    MENU_FILE.write_text(json.dumps(menu, ensure_ascii=False, indent=2), encoding="utf-8")


MENU = load_menu()


def format_menu() -> str:
    lines = ["*Menu*\n"]
    for section, items in MENU.items():
        lines.append(f"*{SECTION_LABELS[section]}*")
        for name, info in items.items():
            lines.append(f"  *{name}* — {info['price']} UAH\n  _{info['desc']}_")
        lines.append("")
    lines.append("*Extras*")
    for name, price in EXTRAS.items():
        lines.append(f"  {name} — {price}")
    return "\n".join(lines)


def menu_as_context() -> str:
    items = []
    for section, drinks in MENU.items():
        for name, info in drinks.items():
            items.append(f"{name} ({SECTION_LABELS[section]}): {info['desc']} — {info['price']} UAH")
    return "\n".join(items)
