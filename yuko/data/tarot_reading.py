"""Short spread cues for a deterministic Past / Now / Next synthesis.

These fragments are reading notes, not the café card glosses. The summary
builder uses them to name a tension and a next step without repeating each
card line.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Pace(StrEnum):
    """What a step or a lean asks for: act now, keep tending, or hold back."""

    GO = "go"
    STEADY = "steady"
    HOLD = "hold"


def paces_clash(left: Pace, right: Pace) -> bool:
    """A go next to a hold reads as a contradiction; steady sits with either."""
    return {left, right} == {Pace.GO, Pace.HOLD}


@dataclass(frozen=True, slots=True)
class SpreadCue:
    """One card's contribution to a spread reading."""

    motif: str
    hold_uk: str
    hold_en: str
    step_uk: str
    step_en: str
    hold_rev_uk: str
    hold_rev_en: str
    step_rev_uk: str
    step_rev_en: str


def _cue(
    motif: str,
    hold_uk: str,
    hold_en: str,
    step_uk: str,
    step_en: str,
    hold_rev_uk: str,
    hold_rev_en: str,
    step_rev_uk: str,
    step_rev_en: str,
) -> SpreadCue:
    return SpreadCue(
        motif=motif,
        hold_uk=hold_uk,
        hold_en=hold_en,
        step_uk=step_uk,
        step_en=step_en,
        hold_rev_uk=hold_rev_uk,
        hold_rev_en=hold_rev_en,
        step_rev_uk=step_rev_uk,
        step_rev_en=step_rev_en,
    )


# motif keys stay English so tension rules stay language-agnostic.
SPREAD_CUES: dict[str, SpreadCue] = {
    "00": _cue("start", "відкритий початок", "an open start", "зробити перший крок", "take the first step", "згаяний старт", "a stalled start", "не стрибати навмання", "avoid leaping blindly"),
    "01": _cue("start", "зібрані інструменти", "tools already in hand", "почати справу руками", "start the work by hand", "розпорошену волю", "scattered will", "зібрати інструменти докупи", "gather the tools first"),
    "02": _cue("pause", "тихе несказане", "what is still unspoken", "послухати тишу", "listen to the quiet", "закриту інтуїцію", "closed intuition", "не тиснути на відповідь", "avoid forcing the answer"),
    "03": _cue("care", "ріст і тепло", "growth and warmth", "дати справі вирости", "let the work grow", "застій турботи", "stalled care", "не душити ріст опікою", "avoid smothering growth with care"),
    "04": _cue("order", "межу і порядок", "a boundary and order", "поставити ясну межу", "set a clear boundary", "жорсткий контроль", "rigid control", "пом'якшити наказ", "soften the command"),
    "05": _cue("order", "спільні правила", "shared rules", "спертися на перевірене", "lean on what is proven", "порожню форму", "empty form", "не ховатися за звичку", "stop hiding behind habit"),
    "06": _cue("choice", "вибір серцем", "a choice of the heart", "обрати свій шлях", "choose your path", "відкладений вибір", "a postponed choice", "не тікати від рішення", "stop fleeing the decision"),
    "07": _cue("motion", "рух уперед", "forward motion", "тримати віжки і їхати", "keep the reins and go", "зірваний темп", "a broken pace", "сповільнити ривок", "slow the dash"),
    "08": _cue("care", "лагідну відвагу", "gentle courage", "діяти м'яко і твердо", "act softly and firmly", "сумнів у силі", "doubt in one's strength", "не тиснути грубо", "avoid pressing with force"),
    "09": _cue("pause", "внутрішній пошук", "an inward search", "взяти паузу", "take a pause", "самотність без відповіді", "solitude without an answer", "не замикатися надовго", "avoid staying shut away"),
    "10": _cue("change", "поворот кола", "a turn of the wheel", "прийняти зміну моменту", "accept the turn", "застряглий момент", "a stuck moment", "не чіплятися за старе коло", "stop clinging to the old turn"),
    "11": _cue("order", "чесний рахунок", "a fair account", "зважити наслідок", "weigh the consequence", "перекошений рахунок", "a skewed account", "виправити перекіс", "correct the tilt"),
    "12": _cue("pause", "інший кут зору", "another angle", "почекати перед кроком", "wait before the step", "завислу паузу", "a hung pause", "не зависати без діла", "avoid hanging without purpose"),
    "13": _cue("change", "кінець етапу", "the end of a stage", "відпустити старе", "let the old go", "опір завершенню", "resistance to ending", "не тримати віджиле", "let go of what is spent"),
    "14": _cue("care", "міру і ритм", "measure and pace", "змішати крайнощі", "blend the extremes", "втрачену міру", "lost measure", "повернути спокійний ритм", "restore a calm pace"),
    "15": _cue("bind", "помітний ланцюг", "a visible chain", "назвати прив'язаність", "name the attachment", "непомічену звичку", "an unnoticed habit", "не годувати ланцюг", "stop feeding the chain"),
    "16": _cue("change", "злам старої конструкції", "a break in the old frame", "не тримати тріснуте", "stop holding what has cracked", "відкладений злам", "a delayed break", "не латати те, що вже впало", "avoid patching what has fallen"),
    "17": _cue("hope", "тихе світло", "a quiet light", "спертися на надію", "lean on hope", "згаслу віру", "dimmed faith", "запалити мале світло знову", "light the small hope again"),
    "18": _cue("fog", "нечітку картину", "an unclear picture", "не поспішати з висновком", "avoid rushing the conclusion", "густіший туман", "thicker fog", "не йти за привидом", "avoid following a phantom"),
    "19": _cue("hope", "ясність і тепло", "clarity and warmth", "вийти на світло", "step into the light", "пригашене тепло", "dimmed warmth", "не ховати просту радість", "stop hiding simple joy"),
    "20": _cue("change", "поклик підсумку", "a call to take stock", "прокинутись і вирішити", "wake and decide", "пропущений поклик", "a missed call", "не відкладати підсумок", "avoid postponing the reckoning"),
    "21": _cue("hope", "завершене коло", "a finished circle", "зібрати картину цілком", "gather the whole picture", "незакрите коло", "an open circle", "довести справу до ладу", "bring the work to order"),
    "wands-01": _cue("start", "іскру задуму", "a spark of intent", "запалити задум", "light the intent", "згаслу іскру", "a spent spark", "не роздмухувати порожній запал", "avoid fanning an empty heat"),
    "wands-02": _cue("choice", "погляд удалечінь", "a look outward", "обрати напрямок", "choose a direction", "вагання на порозі", "hesitation at the threshold", "не стояти на роздоріжжі", "stop lingering at the crossroads"),
    "wands-03": _cue("motion", "перші плоди", "first results", "дивитися ширше", "look farther", "затриманий обрій", "a delayed horizon", "не чекати чужого корабля", "stop waiting on someone else's ship"),
    "wands-04": _cue("hope", "свято після справи", "a pause to celebrate", "відзначити зроблене", "mark what is done", "пропущене свято", "a missed celebration", "не бігти далі без відпочинку", "avoid rushing on without rest"),
    "wands-05": _cue("conflict", "суперечку голосів", "a scramble of voices", "не тягнути кожен своє", "stop pulling apart", "тиху гризню", "quiet friction", "звести суперечку до діла", "turn the scramble into work"),
    "wands-06": _cue("motion", "відкритий крок", "a public step", "вийти з визнанням", "step forward openly", "зіпсоване визнання", "spoiled recognition", "не гнатися за оплесками", "stop chasing applause"),
    "wands-07": _cue("order", "утриману позицію", "a held position", "тримати місце", "hold the ground", "втому від оборони", "defense fatigue", "не воювати наосліп", "avoid fighting blindly"),
    "wands-08": _cue("motion", "стрімкі новини", "swift news", "діяти швидко", "act quickly", "загальмований рух", "stalled motion", "не розганяти хаос", "avoid speeding up the chaos"),
    "wands-09": _cue("burden", "останню варту", "a last watch", "достояти до фінішу", "stand through to the finish", "виснажену варту", "a worn watch", "не тримати оборону з утоми", "avoid keeping watch from exhaustion"),
    "wands-10": _cue("burden", "важку ношу", "a heavy load", "скласти вантаж", "set the load down", "ношу, яку вже не тягнуть", "a load no longer carried well", "не брати ще одну ношу", "avoid taking on another load"),
    "wands-11": _cue("start", "звістку про нове", "news of something new", "прийняти цікаву звістку", "take in the curious news", "порожню цікавість", "idle curiosity", "не розпорошувати увагу", "avoid scattering attention"),
    "wands-12": _cue("motion", "гарячий ривок", "a hot dash", "не зриватися без потреби", "avoid dashing without need", "згаслий ривок", "a spent dash", "дати запалу охолонути", "let the heat cool"),
    "wands-13": _cue("hope", "свій вогонь", "a fire of one's own", "тримати свій вогонь", "keep one's own fire", "пригашений вогонь", "a dimmed fire", "не гасити себе чужим темпом", "avoid dimming yourself to another's pace"),
    "wands-14": _cue("order", "сміливе рішення", "a bold decision", "ухвалити ясний наказ", "make a clear call", "різкий наказ", "a harsh command", "пом'якшити тон рішення", "soften the decision"),
    "cups-01": _cue("care", "відкрите серце", "an open heart", "відкрити серце", "open the heart", "закрите почуття", "a closed feeling", "не ховати ніжність", "stop hiding the tenderness"),
    "cups-02": _cue("care", "зустріч двох", "two people meeting", "відповісти взаємністю", "answer in kind", "роз'єднану увагу", "split regard", "не грати в холод", "stop playing at coldness"),
    "cups-03": _cue("hope", "спільну радість", "shared joy", "розділити радість", "share the joy", "розсипане коло", "a scattered circle", "зібрати близьких знову", "gather close people again"),
    "cups-04": _cue("pause", "пересит і паузу", "satiety and a pause", "знову захотіти", "want something again", "байдужість", "indifference", "не відвертатися від чаші", "stop turning from the cup"),
    "cups-05": _cue("burden", "жаль за пролитим", "grief for what spilled", "побачити повні чаші поруч", "see the full cups nearby", "застряглий жаль", "stuck grief", "не дивитися лише на втрату", "stop staring only at the loss"),
    "cups-06": _cue("care", "теплий спогад", "a warm memory", "прийняти спогад", "receive the memory", "чіпляння за минуле", "clinging to the past", "не жити лише спогадом", "stop living only in memory"),
    "cups-07": _cue("choice", "багато видінь", "many visions", "обрати одне", "choose one", "розмитий вибір", "a blurred choice", "не тонути у видіннях", "avoid drowning in visions"),
    "cups-08": _cue("change", "відхід від порожнього", "leaving what is empty", "піти від того, що не наповнює", "leave what no longer fills you", "страх піти", "fear of leaving", "не лишатися з порожнім", "stop staying with the empty"),
    "cups-09": _cue("hope", "здійснене бажання", "a wish come true", "прийняти задоволення", "accept the contentment", "порожнє задоволення", "hollow contentment", "не плутати ситість із щастям", "avoid confusing plenty with joy"),
    "cups-10": _cue("care", "тихий дім", "a quiet home", "берегти лад близьких", "keep the close circle", "тріщину в колі", "a crack in the circle", "лагодити дім без шуму", "mend the home quietly"),
    "cups-11": _cue("care", "ніжну звістку", "a tender message", "відповісти ніжно", "answer gently", "несказане зізнання", "an unspoken word", "не ковтати перше слово", "avoid swallowing the first word"),
    "cups-12": _cue("care", "запрошення серця", "an invitation of the heart", "прийняти запрошення", "accept the invitation", "красиву, але порожню мову", "pretty but empty speech", "не вірити лише формі", "avoid trusting the form alone"),
    "cups-13": _cue("care", "спокійну турботу", "calm care", "подбати спокійно", "care calmly", "розчинення в чужому", "losing oneself in another", "не тонути в чужому болю", "avoid drowning in another's pain"),
    "cups-14": _cue("order", "рівне серце", "a steady heart", "тримати почуття рівно", "hold feeling evenly", "холодну стриманість", "cold restraint", "не ховати серце за спокій", "stop hiding the heart behind calm"),
    "swords-01": _cue("clarity", "ясну думку", "a clear thought", "сказати ясно", "speak clearly", "гостру, але сліпу думку", "a sharp but blind thought", "не різати словом навмання", "avoid cutting with a careless word"),
    "swords-02": _cue("pause", "патову паузу", "a stalemate", "відкрити очі на вибір", "open the eyes to a choice", "затягнуте уникання", "drawn-out avoidance", "не тримати очі закритими", "stop keeping the eyes shut"),
    "swords-03": _cue("conflict", "гостру правду", "a sharp truth", "прийняти правду", "accept the truth", "рану без висновку", "a wound without a lesson", "не ятрити правду знову", "avoid reopening the truth"),
    "swords-04": _cue("pause", "відпочинок", "needed rest", "відпочити після напруги", "rest after strain", "втечу в сон", "escape into sleep", "не ховатися від світу надовго", "avoid hiding from the world for long"),
    "swords-05": _cue("conflict", "гірку перемогу", "a bitter win", "не святкувати гірке", "avoid celebrating a bitter win", "порожню суперечку", "an empty quarrel", "відійти від марної перемоги", "walk away from a hollow win"),
    "swords-06": _cue("change", "перехід у тихі води", "a crossing to quieter water", "перейти далі", "move onward", "застряглий перевіз", "a stuck crossing", "не лишатися на березі", "stop staying on the shore"),
    "swords-07": _cue("fog", "тихий ризик", "a quiet risk", "не діяти нишком без потреби", "avoid moving in secret without need", "викриту хитрість", "exposed cunning", "вийти з тіні", "step out of the shadow"),
    "swords-08": _cue("fog", "власну пастку", "a self-made trap", "розплутати думки", "untangle the thoughts", "ще тіснішу пастку", "a tighter trap", "не вірити стінам у голові", "stop trusting the walls in the mind"),
    "swords-09": _cue("fog", "нічну тривогу", "night worry", "не годувати тривогу", "stop feeding the worry", "тривогу, що більшає", "worry that grows", "запалити світло вночі", "light a lamp at night"),
    "swords-10": _cue("change", "дно циклу", "the bottom of a cycle", "визнати дно і вийти", "name the bottom and rise", "затягнутий кінець", "a drawn-out ending", "не лежати на дні", "stop staying at the bottom"),
    "swords-11": _cue("clarity", "пильне питання", "a watchful question", "поставити гостре питання", "ask the sharp question", "підозру без діла", "suspicion without work", "не стежити замість питати", "ask instead of spying"),
    "swords-12": _cue("motion", "стрімку ідею", "a charging idea", "не гнати думку без гальм", "avoid driving an idea without brakes", "зірвану атаку", "a broken charge", "дати ідеї охолонути", "let the idea cool"),
    "swords-13": _cue("order", "чесну межу", "an honest boundary", "провести межу", "draw the boundary", "холодну різкість", "cold sharpness", "не різати без потреби", "avoid cutting without need"),
    "swords-14": _cue("order", "тверезе слово", "a sober word", "сказати правило ясно", "state the rule clearly", "жорсткий вирок", "a harsh verdict", "не судити з висоти", "avoid judging from above"),
    "pentacles-01": _cue("start", "нову можливість", "a new chance", "взяти можливість у справі", "take the practical chance", "втрачену нагоду", "a missed chance", "не відкладати перший ресурс", "avoid postponing the first resource"),
    "pentacles-02": _cue("motion", "ритм балансу", "the rhythm of balance", "тримати справи в ритмі", "keep the tasks in rhythm", "збитий баланс", "a dropped balance", "скинути зайву кулю", "drop the extra ball"),
    "pentacles-03": _cue("care", "спільну працю", "shared craft", "зробити роботу разом", "do the work together", "розлад у праці", "discord in the work", "повернути спільне ремесло", "return to shared craft"),
    "pentacles-04": _cue("bind", "міцну хватку", "a tight hold", "відпустити зайве", "loosen the extra grip", "ще міцнішу хватку", "an even tighter hold", "не тримати все при собі", "stop keeping everything close"),
    "pentacles-05": _cue("burden", "скруту поруч", "hardship nearby", "знайти тепло поруч", "find warmth nearby", "самотню скруту", "lonely hardship", "не стояти надворі самому", "stop standing outside alone"),
    "pentacles-06": _cue("care", "міру давати і брати", "giving and taking in measure", "дати і взяти в міру", "give and take in measure", "нерівний обмін", "an uneven exchange", "вирівняти обмін", "even out the exchange"),
    "pentacles-07": _cue("pause", "очікування врожаю", "waiting for the harvest", "почекати врожаю", "wait for the harvest", "нетерпляче чекання", "impatient waiting", "не викопувати насіння", "avoid digging up the seed"),
    "pentacles-08": _cue("order", "щоденне ремесло", "daily craft", "зробити щоденну роботу", "do the daily work", "механічну працю", "mechanical work", "повернути увагу до деталей", "return care to the details"),
    "pentacles-09": _cue("plenty", "свій сад", "one's own garden", "берегти свій достаток", "keep one's own plenty", "самотній достаток", "lonely plenty", "не замикати сад", "stop locking the garden"),
    "pentacles-10": _cue("plenty", "довгий лад", "a long order", "спертися на дім", "lean on the house", "тріщину в спадщині", "a crack in the legacy", "лагодити дім надовго", "mend the house for the long run"),
    "pentacles-11": _cue("start", "перший практичний крок", "a first practical step", "зробити практичний крок", "take the practical step", "відкладене навчання", "postponed learning", "почати з малого діла", "start with a small task"),
    "pentacles-12": _cue("motion", "повільну ходу", "a slow walk", "йти повільно і надійно", "walk slowly and surely", "застряглу ходу", "a stuck walk", "не зупиняти надійний крок", "avoid stopping the reliable step"),
    "pentacles-13": _cue("care", "практичну турботу", "practical care", "облаштувати справу руками", "set the work in order by hand", "турботу, що розсипається", "care that falls apart", "зібрати хатній лад знову", "gather the household order again"),
    "pentacles-14": _cue("plenty", "стійке господарство", "steady stewardship", "тримати справу і ресурс", "hold the work and the resource", "застигле господарство", "stalled stewardship", "не сидіти на ресурсі без руху", "stop sitting on the resource"),
}


MOTIF_UK = {
    "start": "початок",
    "pause": "пауза",
    "care": "турбота",
    "order": "лад",
    "choice": "вибір",
    "motion": "рух",
    "change": "зміна",
    "hope": "світло",
    "fog": "туман",
    "conflict": "тертя",
    "burden": "ноша",
    "bind": "хватка",
    "plenty": "достаток",
    "clarity": "ясність",
}

MOTIF_EN = {
    "start": "a start",
    "pause": "a pause",
    "care": "care",
    "order": "order",
    "choice": "a choice",
    "motion": "motion",
    "change": "change",
    "hope": "light",
    "fog": "fog",
    "conflict": "friction",
    "burden": "a load",
    "bind": "a grip",
    "plenty": "plenty",
    "clarity": "clarity",
}

# How the outcome card leans, upright then reversed. Used for the one-line
# answer when the ask is a question; lower-case so it follows a colon.
ANSWER_TONE_UK: dict[str, tuple[str, str]] = {
    "start": ("добрий час почати", "старт поки буксує"),
    "pause": ("варто перечекати", "чекання затягнеться"),
    "care": ("тепло і підтримка поруч", "підтримки бракуватиме"),
    "order": ("усе стане на свої місця", "порядок триматиме надто жорстко"),
    "choice": ("усе вирішить вибір", "рішення відкладатимуть"),
    "motion": ("справа рушить", "рух гальмуватиме"),
    "change": ("чекай змін", "зміни буксуватимуть"),
    "hope": ("радше на краще", "світло буде, але не одразу"),
    "fog": ("ясності поки мало", "ясності поки не буде"),
    "conflict": ("без тертя не обійдеться", "напруга йтиме тихо"),
    "burden": ("буде важкувато", "навантаження зросте"),
    "bind": ("старе ще триматиме", "старе триматиме ще міцніше"),
    "plenty": ("достаток поруч", "ресурс буде, але без радості"),
    "clarity": ("стане ясніше", "ясність прийде гостро"),
}

ANSWER_TONE_EN: dict[str, tuple[str, str]] = {
    "start": ("a good time to begin", "the start keeps stalling"),
    "pause": ("better to wait it out", "the wait will drag"),
    "care": ("warmth and support are near", "support will run short"),
    "order": ("things fall into place", "order will grip too tight"),
    "choice": ("the choice decides it", "the decision keeps being put off"),
    "motion": ("things start moving", "motion will drag"),
    "change": ("expect change", "change will stall"),
    "hope": ("leaning toward better", "the light comes, but not at once"),
    "fog": ("little clarity yet", "no clarity yet"),
    "conflict": ("not without friction", "tension runs quietly"),
    "burden": ("heavy going", "the load will grow"),
    "bind": ("the old still holds on", "the old holds even tighter"),
    "plenty": ("plenty is near", "resources, but little joy"),
    "clarity": ("things get clearer", "clarity arrives sharply"),
}

# The pace each ANSWER_TONE lean implies, upright then reversed.
ANSWER_TONE_PACE: dict[str, tuple[Pace, Pace]] = {
    "start": (Pace.GO, Pace.HOLD),
    "pause": (Pace.HOLD, Pace.HOLD),
    "care": (Pace.STEADY, Pace.STEADY),
    "order": (Pace.STEADY, Pace.STEADY),
    "choice": (Pace.GO, Pace.HOLD),
    "motion": (Pace.GO, Pace.HOLD),
    "change": (Pace.STEADY, Pace.HOLD),
    "hope": (Pace.STEADY, Pace.HOLD),
    "fog": (Pace.HOLD, Pace.HOLD),
    "conflict": (Pace.STEADY, Pace.STEADY),
    "burden": (Pace.STEADY, Pace.STEADY),
    "bind": (Pace.STEADY, Pace.HOLD),
    "plenty": (Pace.STEADY, Pace.STEADY),
    "clarity": (Pace.STEADY, Pace.STEADY),
}

# The lean an answer takes when the motif's own tone would contradict the step.
PACE_LEAN_UK: dict[Pace, str] = {
    Pace.GO: "час діяти",
    Pace.HOLD: "краще не поспішати",
}
PACE_LEAN_EN: dict[Pace, str] = {
    Pace.GO: "time to act",
    Pace.HOLD: "better not to rush",
}

# Steps that ask to act now or to hold back, keyed by (card, reversed).
# Every other step tends what is there and is ``Pace.STEADY``.
_STEP_PACES: dict[tuple[str, bool], Pace] = {
    ("00", False): Pace.GO,
    ("00", True): Pace.HOLD,
    ("01", False): Pace.GO,
    ("02", False): Pace.HOLD,
    ("02", True): Pace.HOLD,
    ("03", True): Pace.HOLD,
    ("06", False): Pace.GO,
    ("06", True): Pace.GO,
    ("07", False): Pace.GO,
    ("07", True): Pace.HOLD,
    ("08", True): Pace.HOLD,
    ("09", False): Pace.HOLD,
    ("12", False): Pace.HOLD,
    ("14", True): Pace.HOLD,
    ("18", False): Pace.HOLD,
    ("18", True): Pace.HOLD,
    ("19", False): Pace.GO,
    ("20", False): Pace.GO,
    ("20", True): Pace.GO,
    ("wands-01", False): Pace.GO,
    ("wands-01", True): Pace.HOLD,
    ("wands-02", False): Pace.GO,
    ("wands-02", True): Pace.GO,
    ("wands-03", True): Pace.GO,
    ("wands-04", True): Pace.HOLD,
    ("wands-06", False): Pace.GO,
    ("wands-06", True): Pace.HOLD,
    ("wands-07", True): Pace.HOLD,
    ("wands-08", False): Pace.GO,
    ("wands-08", True): Pace.HOLD,
    ("wands-09", True): Pace.HOLD,
    ("wands-10", False): Pace.HOLD,
    ("wands-10", True): Pace.HOLD,
    ("wands-12", False): Pace.HOLD,
    ("wands-12", True): Pace.HOLD,
    ("wands-14", False): Pace.GO,
    ("cups-07", False): Pace.GO,
    ("cups-08", False): Pace.GO,
    ("cups-08", True): Pace.GO,
    ("swords-01", False): Pace.GO,
    ("swords-01", True): Pace.HOLD,
    ("swords-04", False): Pace.HOLD,
    ("swords-06", False): Pace.GO,
    ("swords-06", True): Pace.GO,
    ("swords-07", False): Pace.HOLD,
    ("swords-07", True): Pace.GO,
    ("swords-10", False): Pace.GO,
    ("swords-10", True): Pace.GO,
    ("swords-11", False): Pace.GO,
    ("swords-12", False): Pace.HOLD,
    ("swords-12", True): Pace.HOLD,
    ("swords-13", True): Pace.HOLD,
    ("pentacles-01", False): Pace.GO,
    ("pentacles-01", True): Pace.GO,
    ("pentacles-07", False): Pace.HOLD,
    ("pentacles-07", True): Pace.HOLD,
    ("pentacles-11", False): Pace.GO,
    ("pentacles-11", True): Pace.GO,
    ("pentacles-12", True): Pace.GO,
    ("pentacles-14", True): Pace.GO,
}


def step_pace(key: str, reversed_: bool) -> Pace:
    """The pace of this card's step on this side."""
    return _STEP_PACES.get((key, reversed_), Pace.STEADY)


# How a motif leans on a favorable yes/no outcome, upright then reversed.
# +1 supports a good result, -1 supports a bad one, 0 is mixed or not a verdict.
MOTIF_YES_NO: dict[str, tuple[int, int]] = {
    "start": (1, -1),
    "pause": (0, 0),
    "care": (1, -1),
    "order": (1, 0),
    "choice": (0, 0),
    "motion": (1, -1),
    "change": (0, 0),
    "hope": (1, 0),
    "fog": (-1, -1),
    "conflict": (-1, 0),
    "burden": (-1, -1),
    "bind": (-1, -1),
    "plenty": (1, 0),
    "clarity": (1, 0),
}


def motif_yes_no(motif: str, reversed_: bool) -> int:
    """This motif's lean on a favorable outcome, on this side."""
    pair = MOTIF_YES_NO.get(motif, (0, 0))
    return pair[1] if reversed_ else pair[0]
