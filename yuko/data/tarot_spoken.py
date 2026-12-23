"""Spoken one-card notes for daily and single-card captions.

Each note is composed from that card's own meaning and step: a spoken theme,
then one small nudge. Motif leans stay on three-card answers; they are not
pasted into a one-card caption. Copy stays with the deck's current facts.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SpokenCardNote:
    """One side of one card, spoken as a short note to a person."""

    theme_uk: str
    theme_en: str
    nudge_uk: str
    nudge_en: str

    def render(self, *, english: bool) -> str:
        theme = self.theme_en if english else self.theme_uk
        nudge = self.nudge_en if english else self.nudge_uk
        return f"{theme} {nudge}"


def _note(
    theme_uk: str,
    theme_en: str,
    nudge_uk: str,
    nudge_en: str,
) -> SpokenCardNote:
    return SpokenCardNote(
        theme_uk=theme_uk,
        theme_en=theme_en,
        nudge_uk=nudge_uk,
        nudge_en=nudge_en,
    )


# (upright, reversed) for every deck key.
SPOKEN_NOTES: dict[str, tuple[SpokenCardNote, SpokenCardNote]] = {
    "00": (
        _note(
            "Сьогодні можна зробити легкий крок у невідоме: шлях тільки починається.",
            "Today you can take a light step into the unknown: the path is only starting.",
            "Зроби перший крок — легко, без плану на всю дорогу.",
            "Take the first step — lightly, without a plan for the whole road.",
        ),
        _note(
            "Сьогодні легко або стрибнути навмання, або так і не рушити.",
            "Today it is easy either to leap blindly or not to move at all.",
            "Не стрибай навмання — спочатку відчуй, куди ставиш ногу.",
            "Don't leap blindly — feel where your foot lands first.",
        ),
    ),
    "01": (
        _note(
            "Сьогодні воля й інструменти вже під рукою: можна почати.",
            "Today will and tools are already at hand: you can start.",
            "Почни справу руками — не чекай ідеального моменту.",
            "Start the work with your hands — don't wait for a perfect moment.",
        ),
        _note(
            "Сьогодні воля розпорошена, а інструменти лежать без діла.",
            "Today will is scattered, and the tools lie unused.",
            "Збери інструменти докупи — тоді справа знову стане під рукою.",
            "Gather the tools first — then the work is back in your hands.",
        ),
    ),
    "02": (
        _note(
            "Сьогодні відповідь ще тиха: інтуїція є, а вголос іще не сказано.",
            "Today the answer is still quiet: intuition is there, and it is not yet spoken.",
            "Послухай тишу — не поспішай витягувати відповідь назовні.",
            "Listen to the quiet — don't rush to pull the answer outside.",
        ),
        _note(
            "Сьогодні інтуїцію заглушено, і відповідь шукають десь назовні.",
            "Today intuition is muffled, and the answer is sought outside.",
            "Не тисни на відповідь — дай тихому голосу знову стати чутним.",
            "Don't force the answer — let the quiet voice become audible again.",
        ),
    ),
    "03": (
        _note(
            "Сьогодні є місце для зросту, турботи і достатку.",
            "Today there is room for growth, care, and plenty.",
            "Дай справі вирости — не підганяй те, що ще набирає силу.",
            "Let the work grow — don't hurry what is still gathering strength.",
        ),
        _note(
            "Сьогодні турбота або душить, або висихає, і ріст стоїть.",
            "Today care either smothers or runs dry, and growth stalls.",
            "Не души ріст опікою — тепло має лишати місце дихати.",
            "Don't smother growth with care — warmth should still leave room to breathe.",
        ),
    ),
    "04": (
        _note(
            "Сьогодні потрібні порядок, межа і відповідальність.",
            "Today order, a boundary, and responsibility are needed.",
            "Постав ясну межу — спокійніше, коли зрозуміло, де твоє.",
            "Set a clear boundary — it is calmer when it is clear what is yours.",
        ),
        _note(
            "Сьогодні порядок може стати жорстким контролем.",
            "Today order can harden into rigid control.",
            "Пом'якши наказ — межа лишається, а тиск можна відпустити.",
            "Soften the command — the boundary can stay, and the pressure can ease.",
        ),
    ),
    "05": (
        _note(
            "Сьогодні можна спертися на традицію, навчання і спільні правила.",
            "Today you can lean on tradition, teaching, and shared rules.",
            "Спирайся на перевірене — не треба вигадувати все з нуля.",
            "Lean on what is proven — you don't have to invent everything from scratch.",
        ),
        _note(
            "Сьогодні правило може бути без сенсу, а звичка — замість живої віри.",
            "Today a rule can be without meaning, and habit can stand in for living belief.",
            "Не ховайся за звичку — спитай, навіщо це правило ще тримається.",
            "Don't hide behind habit — ask why this rule is still held.",
        ),
    ),
    "06": (
        _note(
            "Сьогодні вибір іде серцем: два шляхи зустрічаються.",
            "Today the choice is of the heart: two paths meet.",
            "Обери свій шлях — не віддавай це рішення чужому голосу.",
            "Choose your path — don't hand that decision to someone else's voice.",
        ),
        _note(
            "Сьогодні вибір відкладено, і союз тріщить.",
            "Today the choice is put off, and the bond strains.",
            "Не тікай від рішення — відкладання саме вже щось вирішує.",
            "Don't flee the decision — putting it off is already a kind of choice.",
        ),
    ),
    "07": (
        _note(
            "Сьогодні можна рухатися вперед, якщо віжки в руках.",
            "Today you can move forward if the reins stay in your hands.",
            "Тримай віжки і їдь — рух є, і напрямок теж твій.",
            "Keep the reins and go — there is motion, and the direction is still yours.",
        ),
        _note(
            "Сьогодні віжки випали з рук, і рух кидає в боки.",
            "Today the reins have slipped, and motion swerves.",
            "Сповільни ривок — спочатку знову візьми віжки.",
            "Slow the dash — take the reins again first.",
        ),
    ),
    "08": (
        _note(
            "Сьогодні лагідна відвага сильніша за грубий тиск.",
            "Today gentle courage is stronger than brute force.",
            "Дій м'яко і твердо — сила тут не в тому, щоб тиснути.",
            "Act softly and firmly — strength here is not about pressing.",
        ),
        _note(
            "Сьогодні є сумнів у власній силі, або сила йде через тиск.",
            "Today there is doubt in your strength, or force instead of courage.",
            "Не тисни грубо — відвага повертається, коли тиск відпускаєш.",
            "Don't press with force — courage returns when the pressure eases.",
        ),
    ),
    "09": (
        _note(
            "Сьогодні пауза доречна: ліхтар світить усередину, не назовні.",
            "Today a pause fits: the lantern looks inward, not outward.",
            "Візьми паузу — відповідь шукається тихо.",
            "Take a pause — the answer is sought quietly.",
        ),
        _note(
            "Сьогодні пауза може стати самотністю, і ліхтар не світить.",
            "Today the pause can turn into isolation, and the lantern dims.",
            "Не замикайся надовго — тиша має знову стати пошуком, не схованкою.",
            "Don't stay shut away — quiet should become a search again, not a hiding place.",
        ),
    ),
    "10": (
        _note(
            "Сьогодні коло повертається: момент змінюється.",
            "Today the wheel turns: the moment is changing.",
            "Прийми зміну моменту — не тримай його таким, яким він уже не є.",
            "Accept the turn — don't hold the moment as it no longer is.",
        ),
        _note(
            "Сьогодні колесо застрягло, і старий момент тягнеться.",
            "Today the wheel sticks, and an old moment drags on.",
            "Не чіпляйся за старе коло — дай моменту зрушити.",
            "Don't cling to the old turn — let the moment move.",
        ),
    ),
    "11": (
        _note(
            "Сьогодні важливі рівновага, наслідок і чесний рахунок.",
            "Today balance, consequence, and a fair account matter.",
            "Зваж наслідок — рішення спокійніше, коли рахунок чесний.",
            "Weigh the consequence — a decision is calmer when the account is fair.",
        ),
        _note(
            "Сьогодні рахунок перекошено, і наслідок обійшли.",
            "Today the account is skewed, and the consequence is dodged.",
            "Виправ перекіс — чесний рахунок повертає рівновагу.",
            "Correct the tilt — a fair account brings the balance back.",
        ),
    ),
    "12": (
        _note(
            "Сьогодні інший кут зору важливіший за поспіх.",
            "Today another angle matters more than hurry.",
            "Почекай перед кроком — пауза тут дає побачити інакше.",
            "Wait before the step — the pause here lets you see differently.",
        ),
        _note(
            "Сьогодні пауза може стати чеканням заради чекання.",
            "Today the pause can become waiting for its own sake.",
            "Не зависай без діла — якщо кут уже видно, можна рухатися.",
            "Don't hang without purpose — if the angle is already clear, you can move.",
        ),
    ),
    "13": (
        _note(
            "Сьогодні етап може закінчитися, щоб звільнити місце новому.",
            "Today a stage can end so there is room for what comes next.",
            "Відпусти старе — кінець тут звільняє місце, а не лише забирає.",
            "Let the old go — the ending here makes space, it does not only take.",
        ),
        _note(
            "Сьогодні є опір кінцю: віджиле тримають силою.",
            "Today there is resistance to the ending: what is spent is held by force.",
            "Не тримай віджиле — місце для нового з'являється, коли старе відпускаєш.",
            "Don't hold what is spent — room for the new appears when the old is released.",
        ),
    ),
    "14": (
        _note(
            "Сьогодні допомагають міра, змішування і спокійний ритм.",
            "Today measure, blending, and a calm pace help.",
            "Змішай крайнощі — не треба обирати лише один полюс.",
            "Blend the extremes — you don't have to pick only one pole.",
        ),
        _note(
            "Сьогодні міру втрачено, і крайнощі не змішуються.",
            "Today measure is lost, and the extremes will not blend.",
            "Поверни спокійний ритм — міра знову збирає те, що розійшлося.",
            "Restore a calm pace — measure gathers again what has pulled apart.",
        ),
    ),
    "15": (
        _note(
            "Сьогодні видно прив'язаність, спокусу і ланцюг, який можна помітити.",
            "Today attachment, temptation, and a chain one can notice are visible.",
            "Назви прив'язаність — помічений ланцюг уже не тримає так тихо.",
            "Name the attachment — a noticed chain no longer holds so quietly.",
        ),
        _note(
            "Сьогодні ланцюг непомітний: звичка тягне тихо.",
            "Today the chain goes unnoticed: the habit pulls quietly.",
            "Не годуй ланцюг — поміть, що саме сьогодні знову тягне.",
            "Don't feed the chain — notice what is pulling again today.",
        ),
    ),
    "16": (
        _note(
            "Сьогодні стара конструкція може раптово зламатися.",
            "Today an old structure can break suddenly.",
            "Не тримай тріснуте — те, що вже тріснуло, не варто підпирати силою.",
            "Don't hold what has cracked — what has already split is not worth bracing by force.",
        ),
        _note(
            "Сьогодні злам відкладено, і тріщина росте всередині.",
            "Today the break is delayed, and the crack grows inside.",
            "Не латай те, що вже впало — краще побачити тріщину, ніж удавати ціле.",
            "Don't patch what has fallen — better to see the crack than to pretend it is whole.",
        ),
    ),
    "17": (
        _note(
            "Сьогодні після бурі є надія і тихе світло.",
            "Today there is hope after the storm, and a quiet light.",
            "Спирайся на надію — світло тихе, але воно є.",
            "Lean on hope — the light is quiet, and it is there.",
        ),
        _note(
            "Сьогодні віра пригасла, і світло треба запалити знову.",
            "Today faith is dimmed, and the light needs relighting.",
            "Запали мале світло знову — навіть маленьке вже розганяє темряву.",
            "Light the small hope again — even a small light already thins the dark.",
        ),
    ),
    "18": (
        _note(
            "Сьогодні сутінки: сни і те, що видно нечітко.",
            "Today is twilight: dreams, and what is hard to see clearly.",
            "Не поспішай з висновком — нечітке ще може прояснитися.",
            "Don't rush the conclusion — what is unclear can still come into focus.",
        ),
        _note(
            "Сьогодні туман густішає, і легко піти за привидом.",
            "Today the fog thickens, and it is easy to follow a phantom.",
            "Не йди за привидом — зачекай, поки картина стане яснішою.",
            "Don't follow a phantom — wait until the picture is clearer.",
        ),
    ),
    "19": (
        _note(
            "Сьогодні є ясність, тепло і проста радість.",
            "Today there is clarity, warmth, and simple joy.",
            "Вийди на світло — просте тепло сьогодні можна прийняти.",
            "Step into the light — simple warmth can be received today.",
        ),
        _note(
            "Сьогодні тепло пригашене, і радість ховається.",
            "Today warmth is turned down, and joy is kept hidden.",
            "Не ховай просту радість — навіть пригашене тепло можна показати.",
            "Don't hide simple joy — even dimmed warmth can be shown.",
        ),
    ),
    "20": (
        _note(
            "Сьогодні є поклик прокинутись і підбити підсумок.",
            "Today there is a call to wake up and take stock.",
            "Прокинься і виріши — підсумок чекає, поки його назвуть.",
            "Wake and decide — the reckoning waits until it is named.",
        ),
        _note(
            "Сьогодні поклик можна пропустити, і підсумок відкласти.",
            "Today the call can be missed, and the reckoning postponed.",
            "Не відкладай підсумок — поклик тихішає, коли його знову не чують.",
            "Don't postpone the reckoning — the call grows quieter when it is unheard again.",
        ),
    ),
    "21": (
        _note(
            "Сьогодні коло може завершитися, і картина стати цілісною.",
            "Today the circle can complete, and the picture become whole.",
            "Збери картину цілком — не лишай останній шматок осторонь.",
            "Gather the whole picture — don't leave the last piece aside.",
        ),
        _note(
            "Сьогодні коло ще не закрите: бракує останнього кроку.",
            "Today the circle stays open: one last step is missing.",
            "Доведи справу до ладу — останній крок і закриває коло.",
            "Bring the work to order — the last step is what closes the circle.",
        ),
    ),
    "wands-01": (
        _note(
            "Сьогодні є іскра задуму і перший запал.",
            "Today there is a spark of intent and first heat.",
            "Запали задум — не чекай, поки іскра сама стане вогнем.",
            "Light the intent — don't wait for the spark to become fire on its own.",
        ),
        _note(
            "Сьогодні іскра може згаснути, і задум так і не загориться.",
            "Today the spark can fade before the idea catches.",
            "Не роздмухуй порожній запал — спочатку перевір, чи є ще жива іскра.",
            "Don't fan an empty heat — first check whether a live spark is still there.",
        ),
    ),
    "wands-02": (
        _note(
            "Сьогодні погляд іде удалечінь: час обрати напрямок.",
            "Today the look goes outward: it is time to choose a direction.",
            "Обери напрямок — дивитися можна, а стояти вічно не треба.",
            "Choose a direction — you can look, and you need not stand forever.",
        ),
        _note(
            "Сьогодні вагання на порозі, і обрій лякає.",
            "Today there is hesitation at the threshold, and the horizon daunts.",
            "Не стій на роздоріжжі — один чесний напрямок кращий за довге вагання.",
            "Don't linger at the crossroads — one honest direction beats a long hesitation.",
        ),
    ),
    "wands-03": (
        _note(
            "Сьогодні видно перші плоди і ширший обрій.",
            "Today first results and a wider horizon are in sight.",
            "Дивися ширше — перший результат ще не вся картина.",
            "Look farther — the first result is not yet the whole picture.",
        ),
        _note(
            "Сьогодні кораблі запізнюються, і плодів ще не видно.",
            "Today the ships are late, and results are not yet in sight.",
            "Не чекай чужого корабля — свій обрій можна дивитися вже зараз.",
            "Don't wait on someone else's ship — you can look at your own horizon now.",
        ),
    ),
    "wands-04": (
        _note(
            "Сьогодні можна відсвяткувати зроблену справу.",
            "Today you can celebrate finished work.",
            "Відзнач зроблене — пауза після праці теж частина шляху.",
            "Mark what is done — a pause after work is also part of the path.",
        ),
        _note(
            "Сьогодні свято можна пропустити, і дім лишиться без відпочинку.",
            "Today the celebration can be skipped, and home left without rest.",
            "Не біжи далі без відпочинку — зроблене варто помітити.",
            "Don't rush on without rest — what is done is worth noticing.",
        ),
    ),
    "wands-05": (
        _note(
            "Сьогодні суперечка: кожен тягне своє.",
            "Today there is a scramble: everyone pulls their own way.",
            "Не тягни кожен своє — спочатку зведи голоси до однієї справи.",
            "Stop pulling apart — first bring the voices to one piece of work.",
        ),
        _note(
            "Сьогодні тиха гризня замість чесної суперечки.",
            "Today there is quiet friction instead of an honest quarrel.",
            "Зведи суперечку до діла — тихе тертя саме не розійдеться.",
            "Turn the scramble into work — quiet friction will not settle on its own.",
        ),
    ),
    "wands-06": (
        _note(
            "Сьогодні є визнання і відкритий крок уперед.",
            "Today there is recognition and a public step forward.",
            "Вийди з визнанням — крок можна зробити відкрито.",
            "Step forward openly — the step can be made in the open.",
        ),
        _note(
            "Сьогодні визнання затримується або гірчить.",
            "Today recognition comes late, or tastes bitter.",
            "Не ганяйся за оплесками — крок має сенс і без них.",
            "Don't chase applause — the step still has meaning without it.",
        ),
    ),
    "wands-07": (
        _note(
            "Сьогодні можна тримати позицію навіть під тиском.",
            "Today you can hold a position, even under pressure.",
            "Тримай місце — позиція тримається, поки ти її не віддаєш.",
            "Hold the ground — the position holds while you do not give it up.",
        ),
        _note(
            "Сьогодні оборона виснажує, і позиція хитається.",
            "Today defense wears thin, and the position wavers.",
            "Не воюй наосліп — тримати місце можна без зайвої війни.",
            "Don't fight blindly — the ground can be held without extra war.",
        ),
    ),
    "wands-08": (
        _note(
            "Сьогодні швидкі новини і стрімкий рух.",
            "Today there is swift news and sudden motion.",
            "Дій швидко — момент не любить довгого зволікання.",
            "Act quickly — the moment does not like a long delay.",
        ),
        _note(
            "Сьогодні новини гальмують, і рух збивається.",
            "Today news stalls, and the motion falters.",
            "Не розганяй хаос — спочатку дай руху знову стати рівним.",
            "Don't speed up the chaos — first let the motion become even again.",
        ),
    ),
    "wands-09": (
        _note(
            "Сьогодні остання варта перед фінішем.",
            "Today is a last watch before the finish.",
            "Достій до фінішу — лишилося небагато, і варто не зійти раніше.",
            "Stand through to the finish — little is left, and it is worth not stepping off early.",
        ),
        _note(
            "Сьогодні варта виснажена, і сил на фініш мало.",
            "Today the watch is worn, and little strength is left for the finish.",
            "Не тримай оборону з утоми — фініш не вартий того, щоб стояти порожнім.",
            "Don't keep watch from exhaustion — the finish is not worth standing empty.",
        ),
    ),
    "wands-10": (
        _note(
            "Сьогодні важкий вантаж уже час скласти.",
            "Today a heavy load is due to be set down.",
            "Склади вантаж — нести все далі вже не обов'язок.",
            "Set the load down — carrying it farther is no longer a duty.",
        ),
        _note(
            "Сьогодні ноша вже ламає спину, і час її скинути.",
            "Today the load is breaking the back, and it is time to drop it.",
            "Не бери ще одну ношу — спочатку скинь ту, що вже тисне.",
            "Don't take on another load — first drop the one that already presses.",
        ),
    ),
    "wands-11": (
        _note(
            "Сьогодні цікавість і звістка про нову справу.",
            "Today there is curiosity and news of a new venture.",
            "Прийми цікаву звістку — можна зацікавитися, не кидаючи все одразу.",
            "Take in the curious news — you can be interested without dropping everything at once.",
        ),
        _note(
            "Сьогодні цікавість без діла, і звістка без продовження.",
            "Today curiosity has no follow-through, and the news goes nowhere.",
            "Не розпорошуй увагу — одна справа краща за багато порожніх звісток.",
            "Don't scatter attention — one piece of work beats many empty headlines.",
        ),
    ),
    "wands-12": (
        _note(
            "Сьогодні гарячий ривок без довгих вагань.",
            "Today there is a hot dash with little hesitation.",
            "Не зривайся без потреби — запал є, і його можна не спалити одразу.",
            "Don't dash without need — the heat is there, and it need not be spent at once.",
        ),
        _note(
            "Сьогодні ривок без мети, і запал швидко згасає.",
            "Today the dash has no aim, and the heat burns out fast.",
            "Дай запалу охолонути — без мети ривок лише виснажує.",
            "Let the heat cool — a dash with no aim only wears you down.",
        ),
    ),
    "wands-13": (
        _note(
            "Сьогодні тепла впевненість і свій вогонь.",
            "Today there is warm confidence and a fire of one's own.",
            "Тримай свій вогонь — чужий темп не мусить його гасити.",
            "Keep your own fire — another pace need not put it out.",
        ),
        _note(
            "Сьогодні вогонь пригашений, і впевненість хитається.",
            "Today the fire burns low, and confidence wavers.",
            "Не гаси себе чужим темпом — свій вогонь можна знову підняти.",
            "Don't dim yourself to another's pace — your own fire can rise again.",
        ),
    ),
    "wands-14": (
        _note(
            "Сьогодні можна ухвалити сміливе рішення і ясний наказ.",
            "Today you can make a bold decision and a clear command.",
            "Ухвали ясний наказ — рішення спокійніше, коли воно назване.",
            "Make a clear call — a decision is calmer once it is named.",
        ),
        _note(
            "Сьогодні наказ може бути різким, а рішення — без слухання.",
            "Today the command can be harsh, and the decision made without listening.",
            "Пом'якши тон рішення — ясність лишається, а різкість можна зняти.",
            "Soften the decision — clarity can stay, and the harshness can go.",
        ),
    ),
    "cups-01": (
        _note(
            "Сьогодні може з'явитися нове почуття або відкрите серце.",
            "Today a new feeling can appear, or an open heart.",
            "Відкрий серце — ніжність сьогодні можна не ховати.",
            "Open the heart — tenderness need not be hidden today.",
        ),
        _note(
            "Сьогодні почуття може бути закрите або вилитися марно.",
            "Today a feeling can stay shut, or be poured out in vain.",
            "Не ховай ніжність — закрите почуття саме не зігріє.",
            "Don't hide the tenderness — a closed feeling will not warm anything on its own.",
        ),
    ),
    "cups-02": (
        _note(
            "Сьогодні зустріч двох і взаємна увага.",
            "Today two people meet, with mutual regard.",
            "Відповідай взаємністю — увага тримається, коли її повертають.",
            "Answer in kind — regard holds when it is returned.",
        ),
        _note(
            "Сьогодні увага роз'єднана, і зустріч не склеюється.",
            "Today regard is split, and the meeting does not hold.",
            "Не грай у холод — зустріч склеюється, коли увагу знову зводять.",
            "Don't play at coldness — the meeting holds when regard is brought back together.",
        ),
    ),
    "cups-03": (
        _note(
            "Сьогодні дружнє коло і спільна радість.",
            "Today there is a friendly circle and shared joy.",
            "Розділи радість — спільне тепло сьогодні можна не тримати лише собі.",
            "Share the joy — shared warmth need not be kept only for yourself today.",
        ),
        _note(
            "Сьогодні коло розсипається, і радість не спільна.",
            "Today the circle scatters, and the joy is not shared.",
            "Збери близьких знову — радість повертається, коли коло знову разом.",
            "Gather close people again — joy returns when the circle is together again.",
        ),
    ),
    "cups-04": (
        _note(
            "Сьогодні пересит і пауза, щоб знову захотіти.",
            "Today there is satiety, and a pause before wanting again.",
            "Знову захоти — пауза тут для того, щоб бажання повернулося.",
            "Want again — the pause here is so that wanting can return.",
        ),
        _note(
            "Сьогодні байдужість глибшає, і нічого не хочеться.",
            "Today apathy deepens, and nothing feels worth wanting.",
            "Не відвертайся від чаші — навіть мале бажання можна знову помітити.",
            "Don't turn from the cup — even a small want can be noticed again.",
        ),
    ),
    "cups-05": (
        _note(
            "Сьогодні жаль за пролитим, а поруч іще повні чаші.",
            "Today there is grief for what spilled, with full cups still near.",
            "Побач повні чаші поруч — жаль є, і не все пролито.",
            "See the full cups nearby — grief is there, and not everything has spilled.",
        ),
        _note(
            "Сьогодні жаль застряг, і повних чаш поруч не видно.",
            "Today grief is stuck, and the full cups nearby go unseen.",
            "Не дивися лише на втрату — поруч іще є те, що лишилося повним.",
            "Don't stare only at the loss — what stayed full is still nearby.",
        ),
    ),
    "cups-06": (
        _note(
            "Сьогодні спогад, подарунок і тепла пам'ять.",
            "Today there is a memory, a gift, and warm remembrance.",
            "Прийми спогад — тепла пам'ять сьогодні може зігріти, не тримаючи в минулому.",
            "Receive the memory — warm remembrance can warm today without holding you in the past.",
        ),
        _note(
            "Сьогодні минуле тримає надто міцно, і спогад заважає.",
            "Today the past holds too tight, and memory gets in the way.",
            "Не живи лише спогадом — тепла пам'ять має лишати місце сьогоднішньому.",
            "Don't live only in memory — warm remembrance should still leave room for today.",
        ),
    ),
    "cups-07": (
        _note(
            "Сьогодні багато видінь, і з них треба обрати.",
            "Today there are many visions, and a need to choose.",
            "Обери одне — видіння розходяться, поки вибір не названо.",
            "Choose one — the visions scatter until the choice is named.",
        ),
        _note(
            "Сьогодні видінь забагато, і вибір розмивається.",
            "Today there are too many visions, and the choice blurs.",
            "Не тони у видіннях — одне ясне «так» краще за багато розмитих картин.",
            "Don't drown in visions — one clear yes beats many blurred pictures.",
        ),
    ),
    "cups-08": (
        _note(
            "Сьогодні можна піти від того, що вже не наповнює.",
            "Today you can leave what no longer fills.",
            "Піди від того, що не наповнює — порожнє не стане повним від того, що лишаєшся.",
            "Leave what no longer fills — the empty will not fill just because you stay.",
        ),
        _note(
            "Сьогодні є страх піти від того, що вже не наповнює.",
            "Today there is fear of leaving what no longer fills.",
            "Не лишайся з порожнім — страх піти не робить порожнє повним.",
            "Don't stay with the empty — fear of leaving does not make the empty full.",
        ),
    ),
    "cups-09": (
        _note(
            "Сьогодні задоволення і здійснене бажання.",
            "Today there is contentment and a wish come true.",
            "Прийми задоволення — здійснене бажання можна просто прийняти.",
            "Accept the contentment — a wish come true can simply be received.",
        ),
        _note(
            "Сьогодні бажання здійснилось, а задоволення порожнє.",
            "Today the wish came true, yet the contentment is hollow.",
            "Не плутай ситість із щастям — здійснене ще не означає, що серце повне.",
            "Don't confuse plenty with joy — a wish come true does not yet mean the heart is full.",
        ),
    ),
    "cups-10": (
        _note(
            "Сьогодні дім, коло близьких і тихий лад.",
            "Today there is home, close people, and quiet harmony.",
            "Бережи лад близьких — тихий дім тримається увагою, не шумом.",
            "Keep the close circle — a quiet home holds by attention, not by noise.",
        ),
        _note(
            "Сьогодні тріщина в домашньому колі, і лад хитається.",
            "Today there is a crack in the home circle, and the harmony wobbles.",
            "Лагодь дім без шуму — тріщину легше закрити тихо.",
            "Mend the home quietly — a crack is easier to close without noise.",
        ),
    ),
    "cups-11": (
        _note(
            "Сьогодні ніжна звістка і перше зізнання.",
            "Today there is a tender message and a first confession.",
            "Відповідай ніжно — перше слово сьогодні можна сказати м'яко.",
            "Answer gently — the first word can be spoken softly today.",
        ),
        _note(
            "Сьогодні зізнання не сказане, і звістка застрягла.",
            "Today the confession is unspoken, and the message is stuck.",
            "Не ковтай перше слово — ніжна звістка чекає, поки її вимовлять.",
            "Don't swallow the first word — the tender message waits until it is spoken.",
        ),
    ),
    "cups-12": (
        _note(
            "Сьогодні запрошення серця, сказане красиво.",
            "Today there is an invitation of the heart, spoken gracefully.",
            "Прийми запрошення — красиво сказане серце сьогодні можна почути.",
            "Accept the invitation — a heart spoken gracefully can be heard today.",
        ),
        _note(
            "Сьогодні красиві слова без дії.",
            "Today there are pretty words with no action behind them.",
            "Не вір лише формі — запрошення тримається вчинком, не самою красою фрази.",
            "Don't trust the form alone — an invitation holds by the deed, not by the pretty phrase.",
        ),
    ),
    "cups-13": (
        _note(
            "Сьогодні глибока емпатія і спокійна турбота.",
            "Today there is deep empathy and calm care.",
            "Подбай спокійно — турбота сьогодні може бути глибокою і рівною.",
            "Care calmly — care today can be deep and even.",
        ),
        _note(
            "Сьогодні чужі почуття можуть топити власні.",
            "Today other people's feelings can drown one's own.",
            "Не тони в чужому болю — спокійна турбота лишає місце і твоєму серцю.",
            "Don't drown in another's pain — calm care still leaves room for your own heart.",
        ),
    ),
    "cups-14": (
        _note(
            "Сьогодні серце може лишатися рівним: почуття є, і ти вмієш їх тримати.",
            "Today the heart can stay steady: feeling is there, and you can hold it.",
            "Тримай почуття рівно — спокій тут допомагає чути, а не глушити.",
            "Hold feeling evenly — calm here helps you hear, not shut it down.",
        ),
        _note(
            "Сьогодні спокій може стати холодним: тримаєш почуття рівно, а тепло вже не доходить.",
            "Today calm can turn cold: you hold feeling evenly, and the warmth no longer reaches.",
            "Не ховай серце за цей спокій — можна лишатися рівною і все ж показати, що тобі не байдуже.",
            "Don't hide the heart behind that calm — you can stay even and still show that you care.",
        ),
    ),
    "swords-01": (
        _note(
            "Сьогодні ясна думка може розітнути туман.",
            "Today a clear thought can cut through fog.",
            "Скажи ясно — туман рідшає, коли думку названо прямо.",
            "Speak clearly — the fog thins when the thought is named straight.",
        ),
        _note(
            "Сьогодні думка гостра, але сліпа, і ріже не туди.",
            "Today the thought is sharp but blind, and cuts the wrong way.",
            "Не ріж словом навмання — гострота без ясності лише ранить.",
            "Don't cut with a careless word — sharpness without clarity only wounds.",
        ),
    ),
    "swords-02": (
        _note(
            "Сьогодні патова пауза, і очі закриті на вибір.",
            "Today there is a stalemate, and eyes closed to a choice.",
            "Відкрий очі на вибір — пауза тримається, поки вибір не видно.",
            "Open the eyes to a choice — the pause holds while the choice stays unseen.",
        ),
        _note(
            "Сьогодні уникання затягнулося, і пов'язка сповзає.",
            "Today avoidance drags on, and the blindfold slips.",
            "Не тримай очі закритими — вибір уже проступає, навіть якщо дивитися важко.",
            "Don't keep the eyes shut — the choice is already showing, even if looking is hard.",
        ),
    ),
    "swords-03": (
        _note(
            "Сьогодні гостра правда, яка все ж може лікувати.",
            "Today there is a sharp truth that still can heal.",
            "Прийми правду — гостре сьогодні може лікувати, якщо його не відштовхувати.",
            "Accept the truth — what is sharp today can heal if it is not pushed away.",
        ),
        _note(
            "Сьогодні рана гоїться повільно, і урок ще не взято.",
            "Today the wound heals slowly, and the lesson is not yet taken.",
            "Не ятри правду знову — рані треба час, а уроку — щоб його взяли.",
            "Don't reopen the truth — the wound needs time, and the lesson needs to be taken.",
        ),
    ),
    "swords-04": (
        _note(
            "Сьогодні відпочинок після напруги.",
            "Today there is rest after strain.",
            "Відпочинь після напруги — пауза сьогодні лікує, а не зупиняє справу назавжди.",
            "Rest after strain — the pause today heals, it does not stop the work forever.",
        ),
        _note(
            "Сьогодні відпочинок може стати втечею від справ.",
            "Today rest can turn into escape.",
            "Не ховайся від світу надовго — відпочинок має повернути сили, не сховати.",
            "Don't hide from the world — rest should restore strength, not hide you.",
        ),
    ),
    "swords-05": (
        _note(
            "Сьогодні перемога може лишити гіркий присмак.",
            "Today a win can leave a bitter taste.",
            "Не святкуй гірке — перемога без тепла сьогодні не гріє.",
            "Don't celebrate a bitter win — a win without warmth does not warm today.",
        ),
        _note(
            "Сьогодні суперечка порожня: виграти в ній нічого.",
            "Today the quarrel is empty: there is nothing in it to win.",
            "Відійди від марної перемоги — порожню суперечку можна просто лишити.",
            "Walk away from a hollow win — an empty quarrel can simply be left.",
        ),
    ),
    "swords-06": (
        _note(
            "Сьогодні перехід до тихіших вод.",
            "Today there is a crossing into quieter water.",
            "Перейди далі — тихіша вода вже попереду.",
            "Cross onward — quieter water is already ahead.",
        ),
        _note(
            "Сьогодні перехід застряг, і старий берег не відпускає.",
            "Today the crossing stalls, and the old shore will not let go.",
            "Не лишайся на березі — тихіша вода чекає, коли перевіз зрушить.",
            "Don't stay on the shore — quieter water waits once the crossing moves.",
        ),
    ),
    "swords-07": (
        _note(
            "Сьогодні хитрість, ризик і дія нишком.",
            "Today there is cunning, risk, and a quiet move.",
            "Не дій нишком без потреби — тихий хід сьогодні легко стає ризиком.",
            "Don't move in secret without need — a quiet move today easily becomes a risk.",
        ),
        _note(
            "Сьогодні хитрість викрита, і нишком уже не вийде.",
            "Today the trick is exposed, and there is no more moving quietly.",
            "Вийди з тіні — викрите вже не сховаєш, а відкритий крок чесніший.",
            "Step out of the shadow — what is exposed will not hide, and an open step is more honest.",
        ),
    ),
    "swords-08": (
        _note(
            "Сьогодні відчуття пастки, часто з власних думок.",
            "Today there is a feeling of being trapped, often by one's own thoughts.",
            "Розплутай думки — пастка рідшає, коли думки перестають ходити колом.",
            "Untangle the thoughts — the trap thins when the thoughts stop circling.",
        ),
        _note(
            "Сьогодні пастка здається тіснішою, бо думки ходять по колу.",
            "Today the trap feels tighter because the thoughts keep circling.",
            "Не вір стінам у голові — тіснота часто з думок, не з самої кімнати.",
            "Don't trust the walls in the mind — the tightness is often from thoughts, not from the room.",
        ),
    ),
    "swords-09": (
        _note(
            "Сьогодні нічна тривога, яка більшає в темряві.",
            "Today there is night worry that grows in the dark.",
            "Не годуй тривогу — у темряві вона росте швидше, ніж у світлі.",
            "Don't feed the worry — in the dark it grows faster than in the light.",
        ),
        _note(
            "Сьогодні нічна тривога більшає, бо її не проговорили.",
            "Today night worry grows because it was never spoken.",
            "Запали світло вночі — проговорена тривога вже не така велика.",
            "Light a lamp at night — worry that is spoken is already smaller.",
        ),
    ),
    "swords-10": (
        _note(
            "Сьогодні кінець важкого циклу: дно вже видно.",
            "Today a hard cycle ends: the bottom is in sight.",
            "Визнай дно і вийди — кінець видно, і з нього можна піднятися.",
            "Name the bottom and rise — the end is in sight, and you can rise from it.",
        ),
        _note(
            "Сьогодні кінець затягнуто, і підйом відкладено.",
            "Today the ending drags, and the climb back is put off.",
            "Не лежи на дні — кінець уже є, і підйом можна почати.",
            "Don't stay at the bottom — the ending is already here, and the climb can start.",
        ),
    ),
    "swords-11": (
        _note(
            "Сьогодні пильне око і гостре питання.",
            "Today there is a watchful eye and a sharp question.",
            "Постав гостре питання — пильність сьогодні краще питає, ніж стежить.",
            "Ask the sharp question — watchfulness today asks better than it spies.",
        ),
        _note(
            "Сьогодні підозра без діла, і питання без відповіді.",
            "Today there is suspicion with no work, and questions with no answers.",
            "Не стеж замість питати — гостре питання дає більше, ніж тиха підозра.",
            "Don't spy instead of asking — a sharp question gives more than quiet suspicion.",
        ),
    ),
    "swords-12": (
        _note(
            "Сьогодні стрімка атака ідеї без гальм.",
            "Today there is a swift charge of an idea, without brakes.",
            "Не жени думку без гальм — ідея сильніша, коли її не розганяють наосліп.",
            "Don't drive an idea without brakes — the idea is stronger when it is not sped blindly.",
        ),
        _note(
            "Сьогодні атака зірвалась, і поспіх б'є по своїх.",
            "Today the charge breaks, and haste hits its own side.",
            "Дай ідеї охолонути — поспіх сьогодні б'є ближче, ніж здається.",
            "Let the idea cool — haste today hits closer than it seems.",
        ),
    ),
    "swords-13": (
        _note(
            "Сьогодні ясний розум і чесна межа.",
            "Today there is a clear mind and an honest boundary.",
            "Проведи межу — ясність сьогодні тримається чесним «досі».",
            "Draw the boundary — clarity today holds by an honest 'this far'.",
        ),
        _note(
            "Сьогодні ясність може стати холодною різкістю.",
            "Today clarity can turn into cold sharpness.",
            "Не ріж без потреби — чесна межа не мусить бути холодною.",
            "Don't cut without need — an honest boundary need not be cold.",
        ),
    ),
    "swords-14": (
        _note(
            "Сьогодні тверезе судження і слово правила.",
            "Today there is sober judgment and the word of the rule.",
            "Скажи правило ясно — тверезе слово сьогодні можна вимовити прямо.",
            "State the rule clearly — a sober word can be spoken straight today.",
        ),
        _note(
            "Сьогодні судження жорстке, і правило без милосердя.",
            "Today judgment is harsh, and the rule is without mercy.",
            "Не суди з висоти — тверезе слово може лишатися ясним і без жорсткості.",
            "Don't judge from above — a sober word can stay clear without harshness.",
        ),
    ),
    "pentacles-01": (
        _note(
            "Сьогодні нова можливість у справі чи ресурсі.",
            "Today there is a new chance in work or resources.",
            "Візьми можливість у справі — нагода сьогодні під рукою.",
            "Take the practical chance — the chance is at hand today.",
        ),
        _note(
            "Сьогодні нагода вислизає або її не помітили.",
            "Today a chance slips away, or goes unnoticed.",
            "Не відкладай перший ресурс — помічена нагода ще може лишитися.",
            "Don't postpone the first resource — a noticed chance can still stay.",
        ),
    ),
    "pentacles-02": (
        _note(
            "Сьогодні жонглювання справами і ритм балансу.",
            "Today there is juggling of tasks and the rhythm of balance.",
            "Тримай справи в ритмі — баланс сьогодні в рівному темпі, не в поспіху.",
            "Keep the tasks in rhythm — balance today is an even pace, not a rush.",
        ),
        _note(
            "Сьогодні баланс збито, і справи сиплються з рук.",
            "Today balance is dropped, and tasks fall out of hand.",
            "Скинь зайву кулю — ритм повертається, коли зайве вже не тримаєш.",
            "Drop the extra ball — rhythm returns when the extra is no longer held.",
        ),
    ),
    "pentacles-03": (
        _note(
            "Сьогодні спільна праця і видима майстерність.",
            "Today there is shared work and visible craft.",
            "Зроби роботу разом — майстерність сьогодні видно в спільній справі.",
            "Do the work together — craft today shows in the shared work.",
        ),
        _note(
            "Сьогодні розлад у спільній праці, і майстерність не видно.",
            "Today there is discord in shared work, and the craft goes unseen.",
            "Поверни спільне ремесло — розлад рідшає, коли знову працюють разом.",
            "Return to shared craft — discord thins when the work is done together again.",
        ),
    ),
    "pentacles-04": (
        _note(
            "Сьогодні можна тримати своє, інколи аж надто міцно.",
            "Today you can hold what you have, sometimes too tightly.",
            "Відпусти зайве — своє можна берегти, не стискаючи до болю.",
            "Loosen the extra grip — what is yours can be kept without squeezing until it hurts.",
        ),
        _note(
            "Сьогодні хватка міцнішає: своє тримають аж до болю.",
            "Today the grip tightens until holding on hurts.",
            "Не тримай усе при собі — міцна хватка сьогодні вже тисне.",
            "Don't keep everything close — the tight grip already presses today.",
        ),
    ),
    "pentacles-05": (
        _note(
            "Сьогодні скрута, а тепло ще можна знайти поруч.",
            "Today there is hardship, with warmth still findable nearby.",
            "Знайди тепло поруч — скрута є, і допомога не обов'язково далеко.",
            "Find warmth nearby — hardship is there, and help need not be far.",
        ),
        _note(
            "Сьогодні скрута самотня: допомоги не просять.",
            "Today hardship is borne alone, and no one asks for help.",
            "Не стій надворі сам — тепло поруч, якщо його попросити.",
            "Don't stand outside alone — warmth is nearby if it is asked for.",
        ),
    ),
    "pentacles-06": (
        _note(
            "Сьогодні давати і брати в міру.",
            "Today there is giving and receiving in measure.",
            "Дай і візьми в міру — обмін сьогодні тримається рівністю.",
            "Give and take in measure — the exchange today holds by evenness.",
        ),
        _note(
            "Сьогодні обмін нерівний: хтось дає забагато.",
            "Today the exchange is uneven: someone gives too much.",
            "Вирівняй обмін — міра повертається, коли дають і беруть чесно.",
            "Even out the exchange — measure returns when giving and taking are fair.",
        ),
    ),
    "pentacles-07": (
        _note(
            "Сьогодні терпляче чекати врожаю.",
            "Today is for waiting patiently for the harvest.",
            "Почекай урожаю — насіння сьогодні ще росте, навіть якщо плоду не видно.",
            "Wait for the harvest — the seed is still growing today, even if the fruit is unseen.",
        ),
        _note(
            "Сьогодні нетерпіння може вирвати врожай зарано.",
            "Today impatience can pull the harvest too early.",
            "Не викопуй насіння — перевірка раніше часу лише зупиняє ріст.",
            "Don't dig up the seed — checking too soon only stops the growth.",
        ),
    ),
    "pentacles-08": (
        _note(
            "Сьогодні ремесло, увага до деталей і щоденна праця.",
            "Today there is craft, detail, and daily work.",
            "Зроби щоденну роботу — деталі сьогодні складаються в ремесло.",
            "Do the daily work — the details today add up to craft.",
        ),
        _note(
            "Сьогодні праця механічна, і деталі вислизають.",
            "Today work has gone mechanical, and the details slip.",
            "Поверни увагу до деталей — ремесло живе, коли деталі знову помічають.",
            "Return care to the details — craft lives when the details are noticed again.",
        ),
    ),
    "pentacles-09": (
        _note(
            "Сьогодні свій сад і самостійний достаток.",
            "Today there is one's own garden and self-sufficient plenty.",
            "Бережи свій достаток — сад сьогодні можна тримати своїм і живим.",
            "Keep your own plenty — the garden today can stay yours and alive.",
        ),
        _note(
            "Сьогодні достаток є, а радіти ним самотньо.",
            "Today there is plenty, but it is lonely to enjoy.",
            "Не замикай сад — достаток тепліший, коли його не тримають лише за муром.",
            "Don't lock the garden — plenty is warmer when it is not kept only behind a wall.",
        ),
    ),
    "pentacles-10": (
        _note(
            "Сьогодні спадщина, дім і довгий лад.",
            "Today there is legacy, home, and a long order.",
            "Спирайся на дім — довгий лад сьогодні можна тримати без поспіху.",
            "Lean on the house — the long order today can be held without hurry.",
        ),
        _note(
            "Сьогодні тріщина в спадщині і спір про дім.",
            "Today there is a crack in the legacy, and a dispute over home.",
            "Лагодь дім надовго — тріщину в спадщині краще закривати не на один день.",
            "Mend the house for the long run — a crack in the legacy is better closed for more than a day.",
        ),
    ),
    "pentacles-11": (
        _note(
            "Сьогодні навчання справі і перший практичний крок.",
            "Today there is learning a trade and a first practical step.",
            "Зроби практичний крок — навчання сьогодні починається з малого діла.",
            "Take the practical step — learning today starts with a small task.",
        ),
        _note(
            "Сьогодні навчання відкладене, і перший крок буксує.",
            "Today learning is put off, and the first step stalls.",
            "Почни з малого діла — перший крок зрушує, коли він маленький і справжній.",
            "Start with a small task — the first step moves when it is small and real.",
        ),
    ),
    "pentacles-12": (
        _note(
            "Сьогодні повільна, надійна хода до цілі.",
            "Today there is a slow, reliable walk toward the goal.",
            "Іди повільно і надійно — хода сьогодні сильна саме своєю рівністю.",
            "Walk slowly and surely — the walk today is strong because it is even.",
        ),
        _note(
            "Сьогодні хода застрягла, і надійність стає впертістю.",
            "Today the walk stalls, and reliability turns stubborn.",
            "Не зупиняй надійний крок — повільність має лишатися ходою, не стоянням.",
            "Don't stop the reliable step — slowness should stay a walk, not a standstill.",
        ),
    ),
    "pentacles-13": (
        _note(
            "Сьогодні практична турбота і вміння облаштувати.",
            "Today there is practical care and a knack for making a home.",
            "Облаштуй справу руками — турбота сьогодні видно в тому, що зроблено руками.",
            "Set the work in order by hand — care today shows in what the hands have done.",
        ),
        _note(
            "Сьогодні турбота розсипається, і дім без опори.",
            "Today care falls apart, and the home loses its footing.",
            "Збери хатній лад знову — опора повертається, коли дім знову зібрано.",
            "Gather the household order again — footing returns when the home is gathered again.",
        ),
    ),
    "pentacles-14": (
        _note(
            "Сьогодні стійке господарювання справою і ресурсами.",
            "Today there is steady stewardship of work and resources.",
            "Тримай справу і ресурс — стійкість сьогодні в тому, щоб вести, а не лише тримати.",
            "Hold the work and the resource — steadiness today is in tending, not only in holding.",
        ),
        _note(
            "Сьогодні господарство застигло: ресурс тримають, а не ростять.",
            "Today stewardship freezes: resources are hoarded, not grown.",
            "Не сиди на ресурсі без руху — ресурс живе, коли його ростять, а не лише бережуть.",
            "Don't sit on the resource — a resource lives when it is grown, not only kept.",
        ),
    ),
}


def spoken_note(key: str, reversed_: bool) -> SpokenCardNote | None:
    """The spoken note for this card on this side, if the deck has one."""
    sides = SPOKEN_NOTES.get(key)
    if sides is None:
        return None
    return sides[1] if reversed_ else sides[0]
