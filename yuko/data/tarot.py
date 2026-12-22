"""Public-domain Rider–Waite Major Arcana for the café tarot menu.

The deck is fixed, so cards live here instead of a live HTTP catalog.
Art is the 1909 Rider–Waite scans on Wikimedia Commons (public domain).
Blurbs are short symbolic meanings, not fortune-telling claims.
"""

from __future__ import annotations

from dataclasses import dataclass

_FILE = "https://upload.wikimedia.org/wikipedia/commons"
_PAGE = "https://commons.wikimedia.org/wiki/File:"


@dataclass(frozen=True, slots=True)
class TarotCard:
    key: str
    title_uk: str
    title_en: str
    blurb_uk: str
    blurb_en: str
    image_url: str
    source_url: str


def _card(
    key: str,
    title_uk: str,
    title_en: str,
    blurb_uk: str,
    blurb_en: str,
    commons_path: str,
    filename: str,
) -> TarotCard:
    return TarotCard(
        key=key,
        title_uk=title_uk,
        title_en=title_en,
        blurb_uk=blurb_uk,
        blurb_en=blurb_en,
        image_url=f"{_FILE}/{commons_path}",
        source_url=f"{_PAGE}{filename}",
    )


MAJOR_ARCANA: tuple[TarotCard, ...] = (
    _card("00", "Блазень", "The Fool", "Початок шляху і легкий крок у невідоме.", "A first step into the unknown.", "9/90/RWS_Tarot_00_Fool.jpg", "RWS_Tarot_00_Fool.jpg"),
    _card("01", "Маг", "The Magician", "Воля, інструменти під рукою і вміння почати.", "Will, tools at hand, and the skill to start.", "d/de/RWS_Tarot_01_Magician.jpg", "RWS_Tarot_01_Magician.jpg"),
    _card("02", "Верховна Жриця", "The High Priestess", "Тиха інтуїція і те, що ще не сказане вголос.", "Quiet intuition and what is not yet spoken.", "8/88/RWS_Tarot_02_High_Priestess.jpg", "RWS_Tarot_02_High_Priestess.jpg"),
    _card("03", "Імператриця", "The Empress", "Зріст, турбота і достаток.", "Growth, care, and plenty.", "d/d2/RWS_Tarot_03_Empress.jpg", "RWS_Tarot_03_Empress.jpg"),
    _card("04", "Імператор", "The Emperor", "Порядок, межа і відповідальність.", "Order, a boundary, and responsibility.", "c/c3/RWS_Tarot_04_Emperor.jpg", "RWS_Tarot_04_Emperor.jpg"),
    _card("05", "Ієрофант", "The Hierophant", "Традиція, навчання і спільні правила.", "Tradition, teaching, and shared rules.", "8/8d/RWS_Tarot_05_Hierophant.jpg", "RWS_Tarot_05_Hierophant.jpg"),
    _card("06", "Закохані", "The Lovers", "Вибір серцем і союз двох шляхів.", "A choice of the heart and two paths meeting.", "d/db/RWS_Tarot_06_Lovers.jpg", "RWS_Tarot_06_Lovers.jpg"),
    _card("07", "Колісниця", "The Chariot", "Рух уперед, коли тримаєш віжки.", "Moving forward while keeping the reins.", "9/9b/RWS_Tarot_07_Chariot.jpg", "RWS_Tarot_07_Chariot.jpg"),
    _card("08", "Сила", "Strength", "Лагідна відвага сильніша за грубий тиск.", "Gentle courage over brute force.", "f/f5/RWS_Tarot_08_Strength.jpg", "RWS_Tarot_08_Strength.jpg"),
    _card("09", "Відлюдник", "The Hermit", "Пауза, ліхтар і пошук відповіді всередині.", "A pause, a lantern, and an inward search.", "4/4d/RWS_Tarot_09_Hermit.jpg", "RWS_Tarot_09_Hermit.jpg"),
    _card("10", "Колесо Фортуни", "Wheel of Fortune", "Поворот кола: момент змінюється.", "The wheel turns; the moment changes.", "3/3c/RWS_Tarot_10_Wheel_of_Fortune.jpg", "RWS_Tarot_10_Wheel_of_Fortune.jpg"),
    _card("11", "Справедливість", "Justice", "Рівновага, наслідок і чесний рахунок.", "Balance, consequence, and a fair account.", "e/e0/RWS_Tarot_11_Justice.jpg", "RWS_Tarot_11_Justice.jpg"),
    _card("12", "Повішений", "The Hanged Man", "Інший кут зору і пауза перед кроком.", "A new angle and a pause before the next step.", "2/2b/RWS_Tarot_12_Hanged_Man.jpg", "RWS_Tarot_12_Hanged_Man.jpg"),
    _card("13", "Смерть", "Death", "Кінець етапу, щоб звільнити місце новому.", "An ending that makes room for what comes next.", "d/d7/RWS_Tarot_13_Death.jpg", "RWS_Tarot_13_Death.jpg"),
    _card("14", "Помірність", "Temperance", "Міра, змішування і спокійний ритм.", "Measure, blending, and a calm pace.", "f/f8/RWS_Tarot_14_Temperance.jpg", "RWS_Tarot_14_Temperance.jpg"),
    _card("15", "Диявол", "The Devil", "Прив'язаність, спокуса і ланцюг, який можна помітити.", "Attachment, temptation, and a chain one can notice.", "5/55/RWS_Tarot_15_Devil.jpg", "RWS_Tarot_15_Devil.jpg"),
    _card("16", "Вежа", "The Tower", "Раптовий злам старої конструкції.", "A sudden break in an old structure.", "5/53/RWS_Tarot_16_Tower.jpg", "RWS_Tarot_16_Tower.jpg"),
    _card("17", "Зірка", "The Star", "Надія після бурі і тихе світло.", "Hope after the storm, and a quiet light.", "d/db/RWS_Tarot_17_Star.jpg", "RWS_Tarot_17_Star.jpg"),
    _card("18", "Місяць", "The Moon", "Сутінки, сни і те, що видно нечітко.", "Twilight, dreams, and what is hard to see clearly.", "7/7f/RWS_Tarot_18_Moon.jpg", "RWS_Tarot_18_Moon.jpg"),
    _card("19", "Сонце", "The Sun", "Ясність, тепло і проста радість.", "Clarity, warmth, and simple joy.", "1/17/RWS_Tarot_19_Sun.jpg", "RWS_Tarot_19_Sun.jpg"),
    _card("20", "Суд", "Judgement", "Поклик прокинутись і підбити підсумок.", "A call to wake up and take stock.", "d/dd/RWS_Tarot_20_Judgement.jpg", "RWS_Tarot_20_Judgement.jpg"),
    _card("21", "Світ", "The World", "Завершення кола і цілісна картина.", "A completed circle and the whole picture.", "f/ff/RWS_Tarot_21_World.jpg", "RWS_Tarot_21_World.jpg"),
)


class TarotDeck:
    """In-process Major Arcana source for catalog browse."""

    def cards(self) -> tuple[TarotCard, ...]:
        return MAJOR_ARCANA
