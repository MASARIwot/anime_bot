"""Static café extras, pairings, and mood picks. Not edited through admin commands."""

from __future__ import annotations

SECTION_LABELS = {
    "uk": {
        "coffee": "Кава",
        "tea": "Чай",
        "cold": "Холодні напої",
        "extras": "Додатки",
        "moods": "За настроєм",
    },
    "en": {
        "coffee": "Coffee",
        "tea": "Tea",
        "cold": "Cold drinks",
        "extras": "Extras",
        "moods": "By mood",
    },
}

KNOWN_SECTIONS = ("coffee", "tea", "cold")

EXTRAS = {
    "Decaf": "+5 / +10",
    "Latte art (b&w)": "+20",
    "Latte art (color)": "+40",
    "Plant-based milk": "+25 / +30 / +35",
    "Syrups": "+10",
    "Honey": "+15",
    "Mint": "+5",
    "Lemon": "+10",
}

ANIME_PAIRINGS = {
    "attack on titan": ("Espresso Tonic", "sharp, intense, no time to breathe"),
    "your lie in april": ("Iced Wakocha Latte", "bittersweet and quietly beautiful"),
    "spirited away": ("Hojicha Latte", "warm, nostalgic, like a memory"),
    "demon slayer": ("Cappuorange", "bold with a surprising twist"),
    "one piece": ("Filter", "long journey, keeps you going"),
    "chainsaw man": ("Doppio", "no-nonsense, straight to the face"),
    "fruits basket": ("Matcha Latte", "gentle, healing, wholesome"),
    "neon genesis": ("Iced Anchan", "mysterious, deep purple, a little unsettling"),
    "my neighbor totoro": ("Genmaicha", "cozy, earthy, childhood in a cup"),
    "jujutsu kaisen": ("Espresso Tonic", "high energy, unexpected combo"),
    "violet evergarden": ("Gyokuro", "refined, delicate, emotional depth"),
    "cowboy bebop": ("V60", "smooth, cool, and takes its time"),
}

MOOD_PICKS = {
    "strong": ("Doppio", "straight double shot, no games"),
    "sweet": ("Iced Strawberry Matcha Latte", "creamy, fruity, pretty in pink"),
    "cozy": ("Hojicha Latte", "roasted, warm, like a blanket in a cup"),
    "refreshing": ("Matcha Tonic", "bright green, zingy, actually wakes you up"),
    "chill": ("Iced Anchan", "butterfly pea tea — turns purple, zero caffeine"),
    "special": ("Kinko's Drink", "the house secret, just try it"),
    "focus": ("V60", "clean, slow-brewed, made with intention"),
    "fancy": ("Matcha (ceremonial)", "160 UAH of pure ritual"),
}

MOOD_LABELS = {
    "uk": {
        "strong": "Міцне",
        "sweet": "Солодке",
        "cozy": "Затишне",
        "refreshing": "Свіже",
        "chill": "Спокійне",
        "special": "Особливе",
        "focus": "Для фокусу",
        "fancy": "Урочисте",
    },
    "en": {
        "strong": "Strong",
        "sweet": "Sweet",
        "cozy": "Cozy",
        "refreshing": "Fresh",
        "chill": "Chill",
        "special": "Special",
        "focus": "Focus",
        "fancy": "Fancy",
    },
}
