"""Reversed meanings for the Rider–Waite–Smith deck in ``yuko/data/tarot.py``.

Each line reads the card upside down on its own terms: blocked, overdone, or
turned inward. They are short symbolic notes, not fortune-telling claims.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ReversedMeaning:
    uk: str
    en: str


def _rev(uk: str, en: str) -> ReversedMeaning:
    return ReversedMeaning(uk=uk, en=en)


REVERSED_MEANINGS: dict[str, ReversedMeaning] = {
    "00": _rev("Стрибок навмання або страх узагалі рушити.", "A blind leap, or fear of moving at all."),
    "01": _rev("Воля розпорошена, інструменти лежать без діла.", "Scattered will; the tools lie unused."),
    "02": _rev("Інтуїцію заглушено, а відповідь шукають назовні.", "Intuition muffled, answers sought outside."),
    "03": _rev("Турбота задушує або висихає, ріст стоїть.", "Care that smothers or runs dry; growth stalls."),
    "04": _rev("Порядок стає жорстким контролем.", "Order hardens into rigid control."),
    "05": _rev("Правило без сенсу, звичка замість віри.", "A rule without meaning; habit in place of belief."),
    "06": _rev("Вибір відкладено, союз тріщить.", "A choice put off; the bond strains."),
    "07": _rev("Віжки випали з рук, рух кидає в боки.", "The reins slip; motion swerves."),
    "08": _rev("Сумнів у власній силі або сила через тиск.", "Doubt in one's strength, or force instead of courage."),
    "09": _rev("Пауза стає самотністю, ліхтар не світить.", "The pause turns into isolation; the lantern dims."),
    "10": _rev("Колесо застрягло: старий момент тягнеться.", "The wheel sticks; an old moment drags on."),
    "11": _rev("Рахунок перекошено, наслідок обійшли.", "A skewed account; the consequence is dodged."),
    "12": _rev("Пауза без сенсу: чекання заради чекання.", "A pause with no point; waiting for its own sake."),
    "13": _rev("Опір кінцю: віджиле тримають силою.", "Resistance to the ending; holding on to what is spent."),
    "14": _rev("Міру втрачено, крайнощі не змішуються.", "Measure lost; the extremes will not blend."),
    "15": _rev("Ланцюг непомітний: звичка тягне тихо.", "The chain goes unnoticed; the habit pulls quietly."),
    "16": _rev("Злам відкладено, тріщина росте всередині.", "The break is delayed; the crack grows inside."),
    "17": _rev("Віра пригасла, світло треба запалити знову.", "Faith dimmed; the light needs relighting."),
    "18": _rev("Туман густішає: легко піти за привидом.", "The fog thickens; it is easy to follow a phantom."),
    "19": _rev("Тепло пригашене, радість ховається.", "Warmth turned down; joy kept hidden."),
    "20": _rev("Поклик пропущено, підсумок відкладено.", "The call is missed; the reckoning postponed."),
    "21": _rev("Коло не закрите: бракує останнього кроку.", "The circle stays open; one last step is missing."),
    "wands-01": _rev("Іскра гасне, задум не загорівся.", "The spark fades before the idea catches."),
    "wands-02": _rev("Вагання на порозі, обрій лякає.", "Hesitation at the threshold; the horizon daunts."),
    "wands-03": _rev("Кораблі запізнюються, плоди ще не видно.", "The ships are late; results not yet in sight."),
    "wands-04": _rev("Свято пропущено, дім без відпочинку.", "The celebration is skipped; home without rest."),
    "wands-05": _rev("Тиха гризня замість чесної суперечки.", "Quiet friction instead of an honest quarrel."),
    "wands-06": _rev("Визнання затримується або гірчить.", "Recognition comes late, or tastes bitter."),
    "wands-07": _rev("Оборона виснажує, позиція хитається.", "Defense wears thin; the position wavers."),
    "wands-08": _rev("Новини гальмують, рух збивається.", "News stalls; the motion falters."),
    "wands-09": _rev("Варта виснажена, сил на фініш мало.", "The watch is worn; little strength left for the finish."),
    "wands-10": _rev("Ноша вже ламає спину, час її скинути.", "The load is breaking the back; time to drop it."),
    "wands-11": _rev("Цікавість без діла, звістка без продовження.", "Curiosity with no follow-through; news that goes nowhere."),
    "wands-12": _rev("Ривок без мети, запал швидко згасає.", "A dash with no aim; the heat burns out fast."),
    "wands-13": _rev("Вогонь пригашений, впевненість хитається.", "The fire burns low; confidence wavers."),
    "wands-14": _rev("Наказ різкий, рішення без слухання.", "A harsh command; a decision made without listening."),
    "cups-01": _rev("Почуття закрите або вилилось марно.", "A feeling held shut, or poured out in vain."),
    "cups-02": _rev("Увага роз'єднана, зустріч не склеюється.", "Regard split; the meeting does not hold."),
    "cups-03": _rev("Коло розсипається, радість не спільна.", "The circle scatters; the joy is not shared."),
    "cups-04": _rev("Байдужість глибшає, нічого не хочеться.", "Apathy deepens; nothing feels worth wanting."),
    "cups-05": _rev("Жаль застряг, повних чаш поруч не видно.", "Grief is stuck; the full cups nearby go unseen."),
    "cups-06": _rev("Минуле тримає надто міцно, спогад заважає.", "The past holds too tight; memory gets in the way."),
    "cups-07": _rev("Видінь забагато, вибір розмивається.", "Too many visions; the choice blurs."),
    "cups-08": _rev("Страх піти від того, що вже не наповнює.", "Fear of leaving what no longer fills."),
    "cups-09": _rev("Бажання здійснилось, а задоволення порожнє.", "The wish came true, yet the contentment is hollow."),
    "cups-10": _rev("Тріщина в домашньому колі, лад хитається.", "A crack in the home circle; the harmony wobbles."),
    "cups-11": _rev("Зізнання не сказане, звістка застрягла.", "The confession unspoken; the message stuck."),
    "cups-12": _rev("Красиві слова без дії.", "Pretty words with no action behind them."),
    "cups-13": _rev("Чужі почуття топлять власні.", "Other people's feelings drown one's own."),
    "cups-14": _rev("Стриманість стає холодом.", "Restraint turns cold."),
    "swords-01": _rev("Думка гостра, але сліпа, і ріже не туди.", "A sharp but blind thought that cuts the wrong way."),
    "swords-02": _rev("Уникання затягнулося, пов'язка сповзає.", "Avoidance drags on; the blindfold slips."),
    "swords-03": _rev("Рана гоїться повільно, урок ще не взято.", "The wound heals slowly; the lesson is not yet taken."),
    "swords-04": _rev("Відпочинок стає втечею від справ.", "Rest turns into escape."),
    "swords-05": _rev("Суперечка порожня: виграти в ній нічого.", "An empty quarrel; there is nothing in it to win."),
    "swords-06": _rev("Перехід застряг, старий берег не відпускає.", "The crossing stalls; the old shore will not let go."),
    "swords-07": _rev("Хитрість викрита, нишком уже не вийде.", "The trick is exposed; no more moving quietly."),
    "swords-08": _rev("Пастка здається тіснішою, бо думки ходять по колу.", "The trap feels tighter because the thoughts keep circling."),
    "swords-09": _rev("Нічна тривога більшає, бо її не проговорили.", "Night worry grows because it was never spoken."),
    "swords-10": _rev("Кінець затягнуто, підйом відкладено.", "The ending drags; the climb back is put off."),
    "swords-11": _rev("Підозра без діла, питання без відповіді.", "Suspicion with no work; questions with no answers."),
    "swords-12": _rev("Атака зірвалась, поспіх б'є по своїх.", "The charge breaks; haste hits its own side."),
    "swords-13": _rev("Ясність стає холодною різкістю.", "Clarity turns into cold sharpness."),
    "swords-14": _rev("Судження жорстке, закон без милосердя.", "Harsh judgment; rule without mercy."),
    "pentacles-01": _rev("Нагода вислизає або її не помітили.", "A chance slips away, or goes unnoticed."),
    "pentacles-02": _rev("Баланс збито, справи сиплються з рук.", "Balance dropped; tasks fall out of hand."),
    "pentacles-03": _rev("Розлад у спільній праці, майстерність не видно.", "Discord in shared work; the craft goes unseen."),
    "pentacles-04": _rev("Хватка міцнішає: своє тримають аж до болю.", "The grip tightens until holding on hurts."),
    "pentacles-05": _rev("Скрута самотня: допомоги не просять.", "Hardship borne alone; no one asks for help."),
    "pentacles-06": _rev("Обмін нерівний: хтось дає забагато.", "An uneven exchange; someone gives too much."),
    "pentacles-07": _rev("Нетерпіння рве врожай зарано.", "Impatience pulls the harvest too early."),
    "pentacles-08": _rev("Праця механічна, деталі вислизають.", "Work gone mechanical; the details slip."),
    "pentacles-09": _rev("Достаток є, а радіти ним самотньо.", "There is plenty, but it is lonely to enjoy."),
    "pentacles-10": _rev("Тріщина в спадщині, спір про дім.", "A crack in the legacy; a dispute over home."),
    "pentacles-11": _rev("Навчання відкладене, перший крок буксує.", "Learning put off; the first step stalls."),
    "pentacles-12": _rev("Хода застрягла, надійність стає впертістю.", "The walk stalls; reliability turns stubborn."),
    "pentacles-13": _rev("Турбота розсипається, дім без опори.", "Care falls apart; the home loses its footing."),
    "pentacles-14": _rev("Господарство застигло, ресурс тримають, а не ростять.", "Stewardship freezes; resources are hoarded, not grown."),
}
