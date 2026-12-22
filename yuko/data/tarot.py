"""Public-domain Rider–Waite–Smith deck for the café tarot menu and spreads.

The deck is fixed, so cards live here instead of a live HTTP catalog.
Art is the 1909 Roses & Lilies scans on Wikimedia Commons (public domain),
resized and committed under ``yuko/data/tarot/``. See ``SOURCE.md`` there.
Blurbs are short symbolic meanings, not fortune-telling claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

TAROT_IMAGE_DIR = Path(__file__).resolve().parent / "tarot"


@dataclass(frozen=True, slots=True)
class TarotCard:
    key: str
    title_uk: str
    title_en: str
    blurb_uk: str
    blurb_en: str
    image_file: str
    image_url: str
    source_url: str

    @property
    def image_path(self) -> Path:
        return TAROT_IMAGE_DIR / self.image_file


def _card(
    key: str,
    title_uk: str,
    title_en: str,
    blurb_uk: str,
    blurb_en: str,
    image_file: str,
    image_url: str,
    source_url: str,
) -> TarotCard:
    return TarotCard(
        key=key,
        title_uk=title_uk,
        title_en=title_en,
        blurb_uk=blurb_uk,
        blurb_en=blurb_en,
        image_file=image_file,
        image_url=image_url,
        source_url=source_url,
    )


MAJOR_ARCANA: tuple[TarotCard, ...] = (
    _card('00', 'Блазень', 'The Fool', 'Початок шляху і легкий крок у невідоме.', 'A first step into the unknown.', '00-fool.jpg', 'https://upload.wikimedia.org/wikipedia/commons/6/6e/RWS1909_-_00_Fool.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_00_Fool.jpeg'),
    _card('01', 'Маг', 'The Magician', 'Воля, інструменти під рукою і вміння почати.', 'Will, tools at hand, and the skill to start.', '01-magician.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/b0/RWS1909_-_01_Magician.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_01_Magician.jpeg'),
    _card('02', 'Верховна Жриця', 'The High Priestess', 'Тиха інтуїція і те, що ще не сказане вголос.', 'Quiet intuition and what is not yet spoken.', '02-high-priestess.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/26/RWS1909_-_02_High_Priestess.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_02_High_Priestess.jpeg'),
    _card('03', 'Імператриця', 'The Empress', 'Зріст, турбота і достаток.', 'Growth, care, and plenty.', '03-empress.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/70/RWS1909_-_03_Empress.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_03_Empress.jpeg'),
    _card('04', 'Імператор', 'The Emperor', 'Порядок, межа і відповідальність.', 'Order, a boundary, and responsibility.', '04-emperor.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/b4/RWS1909_-_04_Emperor.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_04_Emperor.jpeg'),
    _card('05', 'Ієрофант', 'The Hierophant', 'Традиція, навчання і спільні правила.', 'Tradition, teaching, and shared rules.', '05-hierophant.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/70/RWS1909_-_05_Hierophant.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_05_Hierophant.jpeg'),
    _card('06', 'Закохані', 'The Lovers', 'Вибір серцем і союз двох шляхів.', 'A choice of the heart and two paths meeting.', '06-lovers.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/87/RWS1909_-_06_Lovers.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_06_Lovers.jpeg'),
    _card('07', 'Колісниця', 'The Chariot', 'Рух уперед, коли тримаєш віжки.', 'Moving forward while keeping the reins.', '07-chariot.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/aa/RWS1909_-_07_Chariot.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_07_Chariot.jpeg'),
    _card('08', 'Сила', 'Strength', 'Лагідна відвага сильніша за грубий тиск.', 'Gentle courage over brute force.', '08-strength.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/29/RWS1909_-_08_Strength.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_08_Strength.jpeg'),
    _card('09', 'Відлюдник', 'The Hermit', 'Пауза, ліхтар і пошук відповіді всередині.', 'A pause, a lantern, and an inward search.', '09-hermit.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/28/RWS1909_-_09_Hermit.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_09_Hermit.jpeg'),
    _card('10', 'Колесо Фортуни', 'Wheel of Fortune', 'Поворот кола: момент змінюється.', 'The wheel turns; the moment changes.', '10-wheel-of-fortune.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/8a/RWS1909_-_10_Wheel_of_Fortune.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_10_Wheel_of_Fortune.jpeg'),
    _card('11', 'Справедливість', 'Justice', 'Рівновага, наслідок і чесний рахунок.', 'Balance, consequence, and a fair account.', '11-justice.jpg', 'https://upload.wikimedia.org/wikipedia/commons/4/4f/RWS1909_-_11_Justice.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_11_Justice.jpeg'),
    _card('12', 'Повішений', 'The Hanged Man', 'Інший кут зору і пауза перед кроком.', 'A new angle and a pause before the next step.', '12-hanged-man.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/ab/RWS1909_-_12_Hanged_Man.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_12_Hanged_Man.jpeg'),
    _card('13', 'Смерть', 'Death', 'Кінець етапу, щоб звільнити місце новому.', 'An ending that makes room for what comes next.', '13-death.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/e9/RWS1909_-_13_Death.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_13_Death.jpeg'),
    _card('14', 'Помірність', 'Temperance', 'Міра, змішування і спокійний ритм.', 'Measure, blending, and a calm pace.', '14-temperance.jpg', 'https://upload.wikimedia.org/wikipedia/commons/9/9e/RWS1909_-_14_Temperance.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_14_Temperance.jpeg'),
    _card('15', 'Диявол', 'The Devil', "Прив'язаність, спокуса і ланцюг, який можна помітити.", 'Attachment, temptation, and a chain one can notice.', '15-devil.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/26/RWS1909_-_15_Devil.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_15_Devil.jpeg'),
    _card('16', 'Вежа', 'The Tower', 'Раптовий злам старої конструкції.', 'A sudden break in an old structure.', '16-tower.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/2a/RWS1909_-_16_Tower.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_16_Tower.jpeg'),
    _card('17', 'Зірка', 'The Star', 'Надія після бурі і тихе світло.', 'Hope after the storm, and a quiet light.', '17-star.jpg', 'https://upload.wikimedia.org/wikipedia/commons/4/44/RWS1909_-_17_Star.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_17_Star.jpeg'),
    _card('18', 'Місяць', 'The Moon', 'Сутінки, сни і те, що видно нечітко.', 'Twilight, dreams, and what is hard to see clearly.', '18-moon.jpg', 'https://upload.wikimedia.org/wikipedia/commons/3/3d/RWS1909_-_18_Moon.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_18_Moon.jpeg'),
    _card('19', 'Сонце', 'The Sun', 'Ясність, тепло і проста радість.', 'Clarity, warmth, and simple joy.', '19-sun.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/e1/RWS1909_-_19_Sun.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_19_Sun.jpeg'),
    _card('20', 'Суд', 'Judgement', 'Поклик прокинутись і підбити підсумок.', 'A call to wake up and take stock.', '20-judgement.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/8b/RWS1909_-_20_Judgement.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_20_Judgement.jpeg'),
    _card('21', 'Світ', 'The World', 'Завершення кола і цілісна картина.', 'A completed circle and the whole picture.', '21-world.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/a4/RWS1909_-_21_World.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_21_World.jpeg'),
)

MINOR_ARCANA: tuple[TarotCard, ...] = (
    _card('wands-01', 'Туз Жезлів', 'Ace of Wands', 'Іскра задуму і перший запал.', 'A spark of intent and first heat.', 'wands-01.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/ee/RWS1909_-_Wands_01.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_01.jpeg'),
    _card('wands-02', 'Двійка Жезлів', 'Two of Wands', 'Погляд удалечінь і вибір напрямку.', 'A look outward and a choice of direction.', 'wands-02.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/06/RWS1909_-_Wands_02.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_02.jpeg'),
    _card('wands-03', 'Трійка Жезлів', 'Three of Wands', 'Перші плоди і ширший обрій.', 'First results and a wider horizon.', 'wands-03.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/50/RWS1909_-_Wands_03.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_03.jpeg'),
    _card('wands-04', 'Четвірка Жезлів', 'Four of Wands', 'Свято після зробленої справи.', 'A pause to celebrate finished work.', 'wands-04.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/b5/RWS1909_-_Wands_04.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_04.jpeg'),
    _card('wands-05', "П'ятірка Жезлів", 'Five of Wands', 'Суперечка, де кожен тягне своє.', 'A scramble where everyone pulls their own way.', 'wands-05.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/79/RWS1909_-_Wands_05.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_05.jpeg'),
    _card('wands-06', 'Шістка Жезлів', 'Six of Wands', 'Визнання і відкритий крок уперед.', 'Recognition and a public step forward.', 'wands-06.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/2c/RWS1909_-_Wands_06.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_06.jpeg'),
    _card('wands-07', 'Сімка Жезлів', 'Seven of Wands', 'Тримати позицію, навіть під тиском.', 'Holding a position, even under pressure.', 'wands-07.jpg', 'https://upload.wikimedia.org/wikipedia/commons/1/18/RWS1909_-_Wands_07.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_07.jpeg'),
    _card('wands-08', 'Вісімка Жезлів', 'Eight of Wands', 'Швидкі новини і стрімкий рух.', 'Swift news and sudden motion.', 'wands-08.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/7e/RWS1909_-_Wands_08.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_08.jpeg'),
    _card('wands-09', "Дев'ятка Жезлів", 'Nine of Wands', 'Остання варта перед фінішем.', 'A last watch before the finish.', 'wands-09.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/55/RWS1909_-_Wands_09.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_09.jpeg'),
    _card('wands-10', 'Десятка Жезлів', 'Ten of Wands', 'Важкий вантаж, який уже час скласти.', 'A heavy load that is due to be set down.', 'wands-10.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/80/RWS1909_-_Wands_10.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_10.jpeg'),
    _card('wands-11', 'Паж Жезлів', 'Page of Wands', 'Цікавість і звістка про нову справу.', 'Curiosity and news of a new venture.', 'wands-11.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/bd/RWS1909_-_Wands_11.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_11.jpeg'),
    _card('wands-12', 'Лицар Жезлів', 'Knight of Wands', 'Гарячий ривок без довгих вагань.', 'A hot dash with little hesitation.', 'wands-12.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/77/RWS1909_-_Wands_12.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_12.jpeg'),
    _card('wands-13', 'Королева Жезлів', 'Queen of Wands', 'Тепла впевненість і свій вогонь.', "Warm confidence and a fire of one's own.", 'wands-13.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/50/RWS1909_-_Wands_13.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_13.jpeg'),
    _card('wands-14', 'Король Жезлів', 'King of Wands', 'Сміливе рішення і ясний наказ.', 'A bold decision and a clear command.', 'wands-14.jpg', 'https://upload.wikimedia.org/wikipedia/commons/6/62/RWS1909_-_Wands_14.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Wands_14.jpeg'),
    _card('cups-01', 'Туз Кубків', 'Ace of Cups', 'Нове почуття або відкрите серце.', 'A new feeling, or an open heart.', 'cups-01.jpg', 'https://upload.wikimedia.org/wikipedia/commons/9/92/RWS1909_-_Cups_01.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_01.jpeg'),
    _card('cups-02', 'Двійка Кубків', 'Two of Cups', 'Зустріч двох і взаємна увага.', 'Two people meeting, with mutual regard.', 'cups-02.jpg', 'https://upload.wikimedia.org/wikipedia/commons/4/47/RWS1909_-_Cups_02.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_02.jpeg'),
    _card('cups-03', 'Трійка Кубків', 'Three of Cups', 'Дружнє коло і спільна радість.', 'A friendly circle and shared joy.', 'cups-03.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/01/RWS1909_-_Cups_03.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_03.jpeg'),
    _card('cups-04', 'Четвірка Кубків', 'Four of Cups', 'Пересит і пауза, щоб знову захотіти.', 'Satiety, and a pause before wanting again.', 'cups-04.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/a6/RWS1909_-_Cups_04.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_04.jpeg'),
    _card('cups-05', "П'ятірка Кубків", 'Five of Cups', 'Жаль за пролитим, поруч іще повні чаші.', 'Grief for what spilled, with full cups still near.', 'cups-05.jpg', 'https://upload.wikimedia.org/wikipedia/commons/1/15/RWS1909_-_Cups_05.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_05.jpeg'),
    _card('cups-06', 'Шістка Кубків', 'Six of Cups', "Спогад, подарунок і тепла пам'ять.", 'A memory, a gift, and warm remembrance.', 'cups-06.jpg', 'https://upload.wikimedia.org/wikipedia/commons/6/68/RWS1909_-_Cups_06.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_06.jpeg'),
    _card('cups-07', 'Сімка Кубків', 'Seven of Cups', 'Багато видінь, з яких треба обрати.', 'Many visions, and a need to choose.', 'cups-07.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/bb/RWS1909_-_Cups_07.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_07.jpeg'),
    _card('cups-08', 'Вісімка Кубків', 'Eight of Cups', 'Піти від того, що вже не наповнює.', 'Leaving what no longer fills.', 'cups-08.jpg', 'https://upload.wikimedia.org/wikipedia/commons/f/f9/RWS1909_-_Cups_08.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_08.jpeg'),
    _card('cups-09', "Дев'ятка Кубків", 'Nine of Cups', 'Задоволення і здійснене бажання.', 'Contentment and a wish come true.', 'cups-09.jpg', 'https://upload.wikimedia.org/wikipedia/commons/d/df/RWS1909_-_Cups_09.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_09.jpeg'),
    _card('cups-10', 'Десятка Кубків', 'Ten of Cups', 'Дім, коло близьких і тихий лад.', 'Home, close people, and quiet harmony.', 'cups-10.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/0b/RWS1909_-_Cups_10.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_10.jpeg'),
    _card('cups-11', 'Паж Кубків', 'Page of Cups', 'Ніжна звістка і перше зізнання.', 'A tender message and a first confession.', 'cups-11.jpg', 'https://upload.wikimedia.org/wikipedia/commons/d/d4/RWS1909_-_Cups_11.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_11.jpeg'),
    _card('cups-12', 'Лицар Кубків', 'Knight of Cups', 'Запрошення серця, сказане красиво.', 'An invitation of the heart, spoken gracefully.', 'cups-12.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/06/RWS1909_-_Cups_12.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_12.jpeg'),
    _card('cups-13', 'Королева Кубків', 'Queen of Cups', 'Глибока емпатія і спокійна турбота.', 'Deep empathy and calm care.', 'cups-13.jpg', 'https://upload.wikimedia.org/wikipedia/commons/9/91/RWS1909_-_Cups_13.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_13.jpeg'),
    _card('cups-14', 'Король Кубків', 'King of Cups', 'Рівне серце і вміння тримати почуття.', 'A steady heart that can hold feeling.', 'cups-14.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/be/RWS1909_-_Cups_14.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Cups_14.jpeg'),
    _card('swords-01', 'Туз Мечів', 'Ace of Swords', 'Ясна думка, що розтинає туман.', 'A clear thought that cuts through fog.', 'swords-01.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/87/RWS1909_-_Swords_01.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_01.jpeg'),
    _card('swords-02', 'Двійка Мечів', 'Two of Swords', 'Патова пауза і закриті очі на вибір.', 'A stalemate, and eyes closed to a choice.', 'swords-02.jpg', 'https://upload.wikimedia.org/wikipedia/commons/d/da/RWS1909_-_Swords_02.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_02.jpeg'),
    _card('swords-03', 'Трійка Мечів', 'Three of Swords', 'Гостра правда, яка все ж лікує.', 'A sharp truth that still can heal.', 'swords-03.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/01/RWS1909_-_Swords_03.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_03.jpeg'),
    _card('swords-04', 'Четвірка Мечів', 'Four of Swords', 'Відпочинок після напруги.', 'Rest after strain.', 'swords-04.jpg', 'https://upload.wikimedia.org/wikipedia/commons/d/d9/RWS1909_-_Swords_04.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_04.jpeg'),
    _card('swords-05', "П'ятірка Мечів", 'Five of Swords', 'Перемога, що лишає гіркий присмак.', 'A win that leaves a bitter taste.', 'swords-05.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/bb/RWS1909_-_Swords_05.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_05.jpeg'),
    _card('swords-06', 'Шістка Мечів', 'Six of Swords', 'Перехід до тихіших вод.', 'A crossing into quieter water.', 'swords-06.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/a6/RWS1909_-_Swords_06.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_06.jpeg'),
    _card('swords-07', 'Сімка Мечів', 'Seven of Swords', 'Хитрість, ризик і дія нишком.', 'Cunning, risk, and a quiet move.', 'swords-07.jpg', 'https://upload.wikimedia.org/wikipedia/commons/2/26/RWS1909_-_Swords_07.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_07.jpeg'),
    _card('swords-08', 'Вісімка Мечів', 'Eight of Swords', 'Відчуття пастки, часто з власних думок.', "A feeling of being trapped, often by one's own thoughts.", 'swords-08.jpg', 'https://upload.wikimedia.org/wikipedia/commons/f/f7/RWS1909_-_Swords_08.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_08.jpeg'),
    _card('swords-09', "Дев'ятка Мечів", 'Nine of Swords', 'Нічна тривога, яка більшає в темряві.', 'Night worry that grows in the dark.', 'swords-09.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/a5/RWS1909_-_Swords_09.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_09.jpeg'),
    _card('swords-10', 'Десятка Мечів', 'Ten of Swords', 'Кінець важкого циклу, дно вже видно.', 'The end of a hard cycle; the bottom is in sight.', 'swords-10.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/eb/RWS1909_-_Swords_10.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_10.jpeg'),
    _card('swords-11', 'Паж Мечів', 'Page of Swords', 'Пильне око і гостре питання.', 'A watchful eye and a sharp question.', 'swords-11.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/0b/RWS1909_-_Swords_11.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_11.jpeg'),
    _card('swords-12', 'Лицар Мечів', 'Knight of Swords', 'Стрімка атака ідеї без гальм.', 'A swift charge of an idea, without brakes.', 'swords-12.jpg', 'https://upload.wikimedia.org/wikipedia/commons/d/d3/RWS1909_-_Swords_12.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_12.jpeg'),
    _card('swords-13', 'Королева Мечів', 'Queen of Swords', 'Ясний розум і чесна межа.', 'A clear mind and an honest boundary.', 'swords-13.jpg', 'https://upload.wikimedia.org/wikipedia/commons/f/fd/RWS1909_-_Swords_13.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_13.jpeg'),
    _card('swords-14', 'Король Мечів', 'King of Swords', 'Тверезе судження і слово закону.', 'Sober judgment and the word of the rule.', 'swords-14.jpg', 'https://upload.wikimedia.org/wikipedia/commons/f/f4/RWS1909_-_Swords_14.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Swords_14.jpeg'),
    _card('pentacles-01', 'Туз Пентаклів', 'Ace of Pentacles', 'Нова можливість у справі чи ресурсі.', 'A new chance in work or resources.', 'pentacles-01.jpg', 'https://upload.wikimedia.org/wikipedia/commons/a/a9/RWS1909_-_Pentacles_01.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_01.jpeg'),
    _card('pentacles-02', 'Двійка Пентаклів', 'Two of Pentacles', 'Жонглювання справами і ритм балансу.', 'Juggling tasks and the rhythm of balance.', 'pentacles-02.jpg', 'https://upload.wikimedia.org/wikipedia/commons/c/c2/RWS1909_-_Pentacles_02.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_02.jpeg'),
    _card('pentacles-03', 'Трійка Пентаклів', 'Three of Pentacles', 'Спільна праця і видима майстерність.', 'Shared work and visible craft.', 'pentacles-03.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/5e/RWS1909_-_Pentacles_03.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_03.jpeg'),
    _card('pentacles-04', 'Четвірка Пентаклів', 'Four of Pentacles', 'Тримати своє, інколи аж надто міцно.', 'Holding what one has, sometimes too tightly.', 'pentacles-04.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/8c/RWS1909_-_Pentacles_04.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_04.jpeg'),
    _card('pentacles-05', "П'ятірка Пентаклів", 'Five of Pentacles', 'Скрута поруч із теплом, яке можна знайти.', 'Hardship, with warmth still findable nearby.', 'pentacles-05.jpg', 'https://upload.wikimedia.org/wikipedia/commons/7/7d/RWS1909_-_Pentacles_05.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_05.jpeg'),
    _card('pentacles-06', 'Шістка Пентаклів', 'Six of Pentacles', 'Давати і брати в міру.', 'Giving and receiving in measure.', 'pentacles-06.jpg', 'https://upload.wikimedia.org/wikipedia/commons/1/1a/RWS1909_-_Pentacles_06.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_06.jpeg'),
    _card('pentacles-07', 'Сімка Пентаклів', 'Seven of Pentacles', 'Терпляче чекати врожаю.', 'Waiting patiently for the harvest.', 'pentacles-07.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/51/RWS1909_-_Pentacles_07.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_07.jpeg'),
    _card('pentacles-08', 'Вісімка Пентаклів', 'Eight of Pentacles', 'Ремесло, увага до деталей, щоденна праця.', 'Craft, detail, and daily work.', 'pentacles-08.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/e6/RWS1909_-_Pentacles_08.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_08.jpeg'),
    _card('pentacles-09', "Дев'ятка Пентаклів", 'Nine of Pentacles', 'Свій сад і самостійний достаток.', "One's own garden and self-sufficient plenty.", 'pentacles-09.jpg', 'https://upload.wikimedia.org/wikipedia/commons/5/5e/RWS1909_-_Pentacles_09.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_09.jpeg'),
    _card('pentacles-10', 'Десятка Пентаклів', 'Ten of Pentacles', 'Спадщина, дім і довгий лад.', 'Legacy, home, and a long order.', 'pentacles-10.jpg', 'https://upload.wikimedia.org/wikipedia/commons/b/bb/RWS1909_-_Pentacles_10.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_10.jpeg'),
    _card('pentacles-11', 'Паж Пентаклів', 'Page of Pentacles', 'Навчання справі і перший практичний крок.', 'Learning a trade and a first practical step.', 'pentacles-11.jpg', 'https://upload.wikimedia.org/wikipedia/commons/8/83/RWS1909_-_Pentacles_11.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_11.jpeg'),
    _card('pentacles-12', 'Лицар Пентаклів', 'Knight of Pentacles', 'Повільна, надійна хода до цілі.', 'A slow, reliable walk toward the goal.', 'pentacles-12.jpg', 'https://upload.wikimedia.org/wikipedia/commons/0/03/RWS1909_-_Pentacles_12.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_12.jpeg'),
    _card('pentacles-13', 'Королева Пентаклів', 'Queen of Pentacles', 'Практична турбота і вміння облаштувати.', 'Practical care and a knack for making a home.', 'pentacles-13.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/e1/RWS1909_-_Pentacles_13.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_13.jpeg'),
    _card('pentacles-14', 'Король Пентаклів', 'King of Pentacles', 'Стійкий господар справи і ресурсів.', 'A steady steward of work and resources.', 'pentacles-14.jpg', 'https://upload.wikimedia.org/wikipedia/commons/e/ed/RWS1909_-_Pentacles_14.jpeg', 'https://commons.wikimedia.org/wiki/File:RWS1909_-_Pentacles_14.jpeg'),
)

FULL_DECK: tuple[TarotCard, ...] = MAJOR_ARCANA + MINOR_ARCANA


class TarotDeck:
    """In-process Rider–Waite–Smith source for catalog browse and spreads."""

    def cards(self) -> tuple[TarotCard, ...]:
        """Full 78-card deck used to deal spreads."""
        return FULL_DECK

    def menu_cards(self) -> tuple[TarotCard, ...]:
        """Major Arcana shown on the café pick grid."""
        return MAJOR_ARCANA
