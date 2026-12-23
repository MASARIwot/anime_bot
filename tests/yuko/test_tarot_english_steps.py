"""English tarot next-step lines stay grammatical in both templates (#167).

«The spread:» ends with «Next step: {step}.» A question answer ends with
«so the key is to {step}.» Bare negated verb phrases such as
«not keep everything close» break both lines. Ukrainian steps stay as they are.
"""

from __future__ import annotations

from yuko.data.tarot import FULL_DECK
from yuko.data.tarot_reading import SPREAD_CUES
from yuko.domain.tarot import DealtCard, TarotQuestion
from yuko.services.tarot_reader import TarotReader

CARDS = {card.key: card for card in FULL_DECK}
READER = TarotReader(CARDS)

# Four of Pentacles reversed closed the live #158 spread.
FOUR_OF_PENTACLES_REVERSED = (
    DealtCard(key="pentacles-08", reversed=False),
    DealtCard(key="cups-08", reversed=False),
    DealtCard(key="pentacles-04", reversed=True),
)
QUESTION = TarotQuestion(text="what should I do next?", yes_no=False)

# Locked English next-step lines: upright, then reversed. Each line is a
# spoken infinitive that fits «Next step: …» and «so the key is to …».
ENGLISH_STEPS: dict[str, tuple[str, str]] = {
    "00": ("take the first step", "avoid leaping blindly"),
    "01": ("start the work by hand", "gather the tools first"),
    "02": ("listen to the quiet", "avoid forcing the answer"),
    "03": ("let the work grow", "avoid smothering growth with care"),
    "04": ("set a clear boundary", "soften the command"),
    "05": ("lean on what is proven", "stop hiding behind habit"),
    "06": ("choose your path", "stop fleeing the decision"),
    "07": ("keep the reins and go", "slow the dash"),
    "08": ("act softly and firmly", "avoid pressing with force"),
    "09": ("take a pause", "avoid staying shut away"),
    "10": ("accept the turn", "stop clinging to the old turn"),
    "11": ("weigh the consequence", "correct the tilt"),
    "12": ("wait before the step", "avoid hanging without purpose"),
    "13": ("let the old go", "let go of what is spent"),
    "14": ("blend the extremes", "restore a calm pace"),
    "15": ("name the attachment", "stop feeding the chain"),
    "16": ("stop holding what has cracked", "avoid patching what has fallen"),
    "17": ("lean on hope", "light the small hope again"),
    "18": ("avoid rushing the conclusion", "avoid following a phantom"),
    "19": ("step into the light", "stop hiding simple joy"),
    "20": ("wake and decide", "avoid postponing the reckoning"),
    "21": ("gather the whole picture", "bring the work to order"),
    "wands-01": ("light the intent", "avoid fanning an empty heat"),
    "wands-02": ("choose a direction", "stop lingering at the crossroads"),
    "wands-03": ("look farther", "stop waiting on someone else's ship"),
    "wands-04": ("mark what is done", "avoid rushing on without rest"),
    "wands-05": ("stop pulling apart", "turn the scramble into work"),
    "wands-06": ("step forward openly", "stop chasing applause"),
    "wands-07": ("hold the ground", "avoid fighting blindly"),
    "wands-08": ("act quickly", "avoid speeding up the chaos"),
    "wands-09": ("stand through to the finish", "avoid keeping watch from exhaustion"),
    "wands-10": ("set the load down", "avoid taking on another load"),
    "wands-11": ("take in the curious news", "avoid scattering attention"),
    "wands-12": ("avoid dashing without need", "let the heat cool"),
    "wands-13": ("keep one's own fire", "avoid dimming yourself to another's pace"),
    "wands-14": ("make a clear call", "soften the decision"),
    "cups-01": ("open the heart", "stop hiding the tenderness"),
    "cups-02": ("answer in kind", "stop playing at coldness"),
    "cups-03": ("share the joy", "gather close people again"),
    "cups-04": ("want something again", "stop turning from the cup"),
    "cups-05": ("see the full cups nearby", "stop staring only at the loss"),
    "cups-06": ("receive the memory", "stop living only in memory"),
    "cups-07": ("choose one", "avoid drowning in visions"),
    "cups-08": ("leave what no longer fills you", "stop staying with the empty"),
    "cups-09": ("accept the contentment", "avoid confusing plenty with joy"),
    "cups-10": ("keep the close circle", "mend the home quietly"),
    "cups-11": ("answer gently", "avoid swallowing the first word"),
    "cups-12": ("accept the invitation", "avoid trusting the form alone"),
    "cups-13": ("care calmly", "avoid drowning in another's pain"),
    "cups-14": ("hold feeling evenly", "stop hiding the heart behind calm"),
    "swords-01": ("speak clearly", "avoid cutting with a careless word"),
    "swords-02": ("open the eyes to a choice", "stop keeping the eyes shut"),
    "swords-03": ("accept the truth", "avoid reopening the truth"),
    "swords-04": ("rest after strain", "avoid hiding from the world for long"),
    "swords-05": ("avoid celebrating a bitter win", "walk away from a hollow win"),
    "swords-06": ("move onward", "stop staying on the shore"),
    "swords-07": ("avoid moving in secret without need", "step out of the shadow"),
    "swords-08": ("untangle the thoughts", "stop trusting the walls in the mind"),
    "swords-09": ("stop feeding the worry", "light a lamp at night"),
    "swords-10": ("name the bottom and rise", "stop staying at the bottom"),
    "swords-11": ("ask the sharp question", "ask instead of spying"),
    "swords-12": ("avoid driving an idea without brakes", "let the idea cool"),
    "swords-13": ("draw the boundary", "avoid cutting without need"),
    "swords-14": ("state the rule clearly", "avoid judging from above"),
    "pentacles-01": ("take the practical chance", "avoid postponing the first resource"),
    "pentacles-02": ("keep the tasks in rhythm", "drop the extra ball"),
    "pentacles-03": ("do the work together", "return to shared craft"),
    "pentacles-04": ("loosen the extra grip", "stop keeping everything close"),
    "pentacles-05": ("find warmth nearby", "stop standing outside alone"),
    "pentacles-06": ("give and take in measure", "even out the exchange"),
    "pentacles-07": ("wait for the harvest", "avoid digging up the seed"),
    "pentacles-08": ("do the daily work", "return care to the details"),
    "pentacles-09": ("keep one's own plenty", "stop locking the garden"),
    "pentacles-10": ("lean on the house", "mend the house for the long run"),
    "pentacles-11": ("take the practical step", "start with a small task"),
    "pentacles-12": ("walk slowly and surely", "avoid stopping the reliable step"),
    "pentacles-13": ("set the work in order by hand", "gather the household order again"),
    "pentacles-14": ("hold the work and the resource", "stop sitting on the resource"),
}

# Ukrainian steps stay locked so an English rewrite cannot drift them.
UKRAINIAN_STEPS: dict[str, tuple[str, str]] = {
    "00": ("зробити перший крок", "не стрибати навмання"),
    "01": ("почати справу руками", "зібрати інструменти докупи"),
    "02": ("послухати тишу", "не тиснути на відповідь"),
    "03": ("дати справі вирости", "не душити ріст опікою"),
    "04": ("поставити ясну межу", "пом'якшити наказ"),
    "05": ("спертися на перевірене", "не ховатися за звичку"),
    "06": ("обрати свій шлях", "не тікати від рішення"),
    "07": ("тримати віжки і їхати", "сповільнити ривок"),
    "08": ("діяти м'яко і твердо", "не тиснути грубо"),
    "09": ("взяти паузу", "не замикатися надовго"),
    "10": ("прийняти зміну моменту", "не чіплятися за старе коло"),
    "11": ("зважити наслідок", "виправити перекіс"),
    "12": ("почекати перед кроком", "не зависати без діла"),
    "13": ("відпустити старе", "не тримати віджиле"),
    "14": ("змішати крайнощі", "повернути спокійний ритм"),
    "15": ("назвати прив'язаність", "не годувати ланцюг"),
    "16": ("не тримати тріснуте", "не латати те, що вже впало"),
    "17": ("спертися на надію", "запалити мале світло знову"),
    "18": ("не поспішати з висновком", "не йти за привидом"),
    "19": ("вийти на світло", "не ховати просту радість"),
    "20": ("прокинутись і вирішити", "не відкладати підсумок"),
    "21": ("зібрати картину цілком", "довести справу до ладу"),
    "wands-01": ("запалити задум", "не роздмухувати порожній запал"),
    "wands-02": ("обрати напрямок", "не стояти на роздоріжжі"),
    "wands-03": ("дивитися ширше", "не чекати чужого корабля"),
    "wands-04": ("відзначити зроблене", "не бігти далі без відпочинку"),
    "wands-05": ("не тягнути кожен своє", "звести суперечку до діла"),
    "wands-06": ("вийти з визнанням", "не гнатися за оплесками"),
    "wands-07": ("тримати місце", "не воювати наосліп"),
    "wands-08": ("діяти швидко", "не розганяти хаос"),
    "wands-09": ("достояти до фінішу", "не тримати оборону з утоми"),
    "wands-10": ("скласти вантаж", "не брати ще одну ношу"),
    "wands-11": ("прийняти цікаву звістку", "не розпорошувати увагу"),
    "wands-12": ("не зриватися без потреби", "дати запалу охолонути"),
    "wands-13": ("тримати свій вогонь", "не гасити себе чужим темпом"),
    "wands-14": ("ухвалити ясний наказ", "пом'якшити тон рішення"),
    "cups-01": ("відкрити серце", "не ховати ніжність"),
    "cups-02": ("відповісти взаємністю", "не грати в холод"),
    "cups-03": ("розділити радість", "зібрати близьких знову"),
    "cups-04": ("знову захотіти", "не відвертатися від чаші"),
    "cups-05": ("побачити повні чаші поруч", "не дивитися лише на втрату"),
    "cups-06": ("прийняти спогад", "не жити лише спогадом"),
    "cups-07": ("обрати одне", "не тонути у видіннях"),
    "cups-08": ("піти від того, що не наповнює", "не лишатися з порожнім"),
    "cups-09": ("прийняти задоволення", "не плутати ситість із щастям"),
    "cups-10": ("берегти лад близьких", "лагодити дім без шуму"),
    "cups-11": ("відповісти ніжно", "не ковтати перше слово"),
    "cups-12": ("прийняти запрошення", "не вірити лише формі"),
    "cups-13": ("подбати спокійно", "не тонути в чужому болю"),
    "cups-14": ("тримати почуття рівно", "не ховати серце за спокій"),
    "swords-01": ("сказати ясно", "не різати словом навмання"),
    "swords-02": ("відкрити очі на вибір", "не тримати очі закритими"),
    "swords-03": ("прийняти правду", "не ятрити правду знову"),
    "swords-04": ("відпочити після напруги", "не ховатися від світу надовго"),
    "swords-05": ("не святкувати гірке", "відійти від марної перемоги"),
    "swords-06": ("перейти далі", "не лишатися на березі"),
    "swords-07": ("не діяти нишком без потреби", "вийти з тіні"),
    "swords-08": ("розплутати думки", "не вірити стінам у голові"),
    "swords-09": ("не годувати тривогу", "запалити світло вночі"),
    "swords-10": ("визнати дно і вийти", "не лежати на дні"),
    "swords-11": ("поставити гостре питання", "не стежити замість питати"),
    "swords-12": ("не гнати думку без гальм", "дати ідеї охолонути"),
    "swords-13": ("провести межу", "не різати без потреби"),
    "swords-14": ("сказати правило ясно", "не судити з висоти"),
    "pentacles-01": ("взяти можливість у справі", "не відкладати перший ресурс"),
    "pentacles-02": ("тримати справи в ритмі", "скинути зайву кулю"),
    "pentacles-03": ("зробити роботу разом", "повернути спільне ремесло"),
    "pentacles-04": ("відпустити зайве", "не тримати все при собі"),
    "pentacles-05": ("знайти тепло поруч", "не стояти надворі самому"),
    "pentacles-06": ("дати і взяти в міру", "вирівняти обмін"),
    "pentacles-07": ("почекати врожаю", "не викопувати насіння"),
    "pentacles-08": ("зробити щоденну роботу", "повернути увагу до деталей"),
    "pentacles-09": ("берегти свій достаток", "не замикати сад"),
    "pentacles-10": ("спертися на дім", "лагодити дім надовго"),
    "pentacles-11": ("зробити практичний крок", "почати з малого діла"),
    "pentacles-12": ("йти повільно і надійно", "не зупиняти надійний крок"),
    "pentacles-13": ("облаштувати справу руками", "зібрати хатній лад знову"),
    "pentacles-14": ("тримати справу і ресурс", "не сидіти на ресурсі без руху"),
}


def test_english_next_step_lines_are_locked() -> None:
    assert set(ENGLISH_STEPS) == set(SPREAD_CUES)
    for key, cue in SPREAD_CUES.items():
        assert (cue.step_en, cue.step_rev_en) == ENGLISH_STEPS[key], key


def test_ukrainian_next_step_lines_stay_unchanged() -> None:
    assert set(UKRAINIAN_STEPS) == set(SPREAD_CUES)
    for key, cue in SPREAD_CUES.items():
        assert (cue.step_uk, cue.step_rev_uk) == UKRAINIAN_STEPS[key], key


def test_english_steps_are_not_bare_negated_verb_phrases() -> None:
    for key, cue in SPREAD_CUES.items():
        for step in (cue.step_en, cue.step_rev_en):
            assert not step.startswith("not "), (key, step)
            next_step = f"Next step: {step}."
            answer = f"so the key is to {step}."
            assert "Next step: not " not in next_step
            assert "the key is to not " not in answer
            assert step[0].islower(), (key, step)
            assert not step.endswith("."), (key, step)


def test_four_of_pentacles_reversed_english_next_step_is_grammatical() -> None:
    summary = READER.synthesis(FOUR_OF_PENTACLES_REVERSED, language="en")
    answer = READER.answer(FOUR_OF_PENTACLES_REVERSED, QUESTION, language="en")
    assert "Next step: stop keeping everything close." in summary
    assert "Next step: not keep everything close." not in summary
    assert "so the key is to stop keeping everything close." in answer
    assert "so the key is to not keep everything close" not in answer
    uk_summary = READER.synthesis(FOUR_OF_PENTACLES_REVERSED, language="uk")
    assert "Наступний крок: не тримати все при собі." in uk_summary


def test_every_english_step_fits_both_templates() -> None:
    for key, (upright, reversed_step) in ENGLISH_STEPS.items():
        for reversed_, step in ((False, upright), (True, reversed_step)):
            dealt = (
                DealtCard(key="00", reversed=False),
                DealtCard(key="01", reversed=False),
                DealtCard(key=key, reversed=reversed_),
            )
            summary = READER.synthesis(dealt, language="en")
            answer = READER.answer(dealt, QUESTION, language="en")
            assert f"Next step: {step}." in summary, (key, reversed_, summary)
            assert f"so the key is to {step}." in answer, (key, reversed_, answer)
            assert "Next step: not " not in summary
            assert "the key is to not " not in answer
