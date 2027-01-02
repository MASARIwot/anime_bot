# Yuko capabilities (code on `main`)

Living list of what Yuko can do today. Prefer this file over `/help` when they disagree. Module boundaries live in `docs/architecture.md`. The Ukrainian page is `docs/capabilities.uk.md`; update both files in the same change that adds, removes, or changes user-visible behavior.

Open this page in any Telegram chat with `/capabilities`. Yuko publishes it through the same Telegraph path as `/docs` and replies with the first page URL. If the page is longer than Telegraph's 64 KiB cap, the rest continues on linked pages. After a restart, the same first page and linked pages are reused, and the reply still points at the first page. The page is Ukrainian unless the person chose English: `/capabilities en` or a saved `/language en` opens this English page, and `/capabilities uk` opens the Ukrainian one. Telegram's app language alone does not switch it. `/docs` publishes the architecture page the same way.

## Who she is

Yuko is a multi-chat anime café Telegram bot. She speaks Ukrainian and English. Live traffic is mostly Ukrainian; slash commands in groups and in the direct chat default to Ukrainian unless the user saved English. Telegram's app language alone does not switch those commands. She picks the reply language from the caption or text you wrote. A photo, video, animation, or sticker with no caption is unclear: a saved `/language uk` or `/language en` wins, otherwise she answers in Ukrainian. Telegram's app language alone does not switch that reply. A Latin team or title name such as Melodic Voice does not by itself switch the reply to English: she follows the conversation or saved language, and otherwise answers in Ukrainian. A clearly English request or caption still gets English.

She answers every private message. In groups she answers when someone names her, @mentions her, replies to her, or asks a directed café question (recommend a drink, search, news, poll, named catalog menu, tarot spread, or a follow-up deal after a recent spread). A directed keyword counts only as a whole word: «порадь», search, news, poll. Words that only contain those letters stay quiet: newspaper, research, pollen. Ordinary unnamed chatter stays quiet.

After she answers someone in a group, that person can keep talking with her for about 2 minutes without her name: short follow-ups such as «а чому?» or «а щось коротше?» still reach her, up to 3 in a row. Naming her, @mentioning her, or replying to her starts a fresh window. Other people's short lines in that window are not hers.

She stays out of a line meant for someone else: one that calls another member by name («Оль, ти така гарна», «які новини, Петре?»), @mentions another member, or replies to another member's message. A line that speaks to everyone («обіймаю вас усіх», «всім привіт») is not a follow-up either. Her name, @handle, or a reply to her still wins, and named catalog menus, tarot spreads, and polls still open on their own phrase.

A flirt inside that conversation gets a short canned line, no model call. A compliment («ти така гарна») gets a warm flirt back. A bold come-on («хочу тебе поцілувати», «підеш на побачення?») gets a tease. An explicit line keeps the café-rules refusal («Під юбку не можна~ …»). She avoids the lines that chat heard recently. The same tease again, or another flirt within 3 minutes of her last flirt answer in that chat, stays quiet. A flirt by name, @mention, or reply to her goes to her normal reply, which can flirt back too.

She does not comment on swearing. Rarely, a line spoken to the room with an obvious Ukrainian slip (missing apostrophe such as «пять», or «-тся» for «-ться») gets one short Ukrainian hint: «Тихенька правка: краще «п'ять»~». At most one hint per chat every 6 hours and one per person a day. Russian lines, quotes, forwards, and lines meant for her or for someone else never get one.

Her name counts only as a whole word: «Юко», «Юка», «Юкочко» / «Юкочка» (and their case forms), «Yuko», or her @handle. «Юко, привіт» and «Юко-тян» call her. Words that only contain the letters do not: «падлюка», «гадюка», «злюка», «Йоко Оно», `@yuko_bot_fan`.

«Юко друкує…» (or the private draft) appears only once she has decided to answer. An ignored line, and anything from someone who used `/dontreadme`, gets no typing cue.

A private reply over Telegram's 4096-character limit arrives as several messages, with any buttons on the last one. In a group, a reply that long is cut to one message ending in «…». A photo caption over 1024 characters is cut at a word, never inside formatting; in a private chat the rest follows as text.

Group tone is short café chat, PG-17. Private chats can be freer when the user steers that way. She may attach a sticker when the mood fits. A short reply that has to be cut keeps whole sentences when it can; if a cut is unavoidable, it ends at a word with «…».

If a reply model call fails or hits its deadline, she sends «Хвилинку, думки розбіглися. Напиши ще раз?» with an owner-bound **Ще раз** button. Only the person whose turn failed can tap it; the tap reruns that same turn, including the photo or clip from the stored Telegram file. In a group, an unnamed keyword ask that fails stays silent.

## Talk and media

- Casual chat about the café, anime, games, and the room.
- Photos, short videos, animations, and stickers. A captionless one is unclear for language: saved `/language` wins, otherwise Ukrainian. She can look at the picture or a few video frames. She downloads the media only for a turn she answers. A photo posted without calling her is not downloaded, but a later «Юко, що на фото?», «Юко, що на цьому фото?», or «на фото ти» in the same chat still fetches and reads it. A reply to that photo, including «Юко це ти» on the picture, still looks at it. «Юко це ти» with no photo or video on the current turn stays ordinary chat and does not reload an older cached photo or clip. If she has not seen a picture on this turn, she does not invent what it shows and does not claim that a photo failed to load.
- A hello or a thanks gets a quiet reaction (🤗 / 🙏).
- An ordinary new member gets one short Ukrainian Yuko hello and a hint to say her name.
- She does not chat with other bots.
- In a forum topic, her reply, poster, sticker, and menu land in that topic, and so do the poster and follow-up from a button or menu tap.

## Café menu

`/menu` opens the café board: coffee, tea, cold drinks, extras, and mood picks. She can recommend a drink in conversation and pair some anime titles with a drink.

`ADMIN_IDS` can add, remove, and reprice items with `/menu_add`, `/menu_remove`, `/menu_price`, and `/menu_show_admin`. Those staff commands stay on the admin command menu: in each admin's private chat, and for that admin in Maintenance. The public slash menu lists only commands anyone can use.

## Catalog menus

A named set opens a pick grid, then a photo (when the catalog has one) and a short blurb, with **Далі** / **Меню**. In groups this works without her name.

Live sets today:

- Primarchs — «меню примархів» / Primarch menu
- Genshin characters — «меню genshin» / «меню персонажів геншин»
- Tarot Major Arcana — «Зроби меню карток таро» / «меню таро». Opens a card pick grid from the Rider–Waite deck.

«меню з персонажами» or «А ну дай меню з персонажами» without a franchise asks which named roster to open.

## Tarot spreads

`/taro` is the public slash path in any chat. It always deals three cards (Минуле / Зараз / Далі). Phrase asks such as «Розклади карти таро», «Юко розкидай таро», «кинь таро», «зроби мені таро», «таро на сьогодні», and «tarot spread» deal from the same full 78-card 1909 Rider–Waite–Smith deck, with the same photos, flip menu, and «Разом:». In groups the phrase ask works without her name. A phrase deals only when a deal or request word sits next to «таро» / «tarot», with at most a few short fillers between them («розкинь таро», «дай мені одну карту таро», «кинь мені, будь ласка, таро», «таро на тиждень»), or when a deal verb sits right before a card noun («розкинь карти», «витягни мені одну карту», «draw a card»). A one-letter slip of a long deal verb still deals («рлзкинь таро»). A tarot ask deals even when it replies to a lore message. A request word in another clause or further away does not count, so «таро це фігня, давай краще кави» does not deal; with her name it is ordinary chat. Ordinary chat that only shares a stem stays quiet: «Скинь розклад автобусів і карту маршруту», «Я витягнув картоплю з печі», «ворожі юніти на карті», «I was reading about credit cards», «потягнув картинку з інету». Questions about tarot («що таке таро», «історія таро») and pictures («розкидай картинки») are not deals. A negated ask is not a deal either: «Юко, не розкидай таро», «не треба розкидати таро», «не хочу таро», «не розкидай карти», "don't draw tarot"; with her name it is ordinary chat, also right after a spread. The reply model is told never to write a spread or invent drawn cards; it points to `/taro` instead. Dealing never calls a model; the caption, «Разом:», and the answer line are built from the deck. The phrase default is also three cards; «одна карта» deals one.

**Карта дня.** «Юко, карта дня», «витягни карту дня», «card of the day», or `/taro day` deals one card, the same for that person all day (Kyiv time), in any chat and whatever the wording. It changes at Kyiv midnight. The caption names the slot «Карта дня» and then speaks a short note: the card's own meaning for today, then one small nudge from that card's own step. King of Cups reversed reads «Сьогодні спокій може стати холодним: тримаєш почуття рівно, а тепло вже не доходить. Не ховай серце за цей спокій — можна лишатися рівною і все ж показати, що тобі не байдуже.» There is no «Ця карта:» label and no motif lean from another topic. A negated ask such as «не тягни карту дня», «не треба карту дня», «карту дня не тягни», or "don't draw the card of the day" deals nothing and gets a normal reply.

**Questions.** When the ask carries a question, the reading ends with one short answer to it, read from all three cards: the last card's lean, then what lies behind, now and ahead, then the last card's step. The lean never contradicts the step: a "go" lean is never paired with a "hold back" step, or the other way round. «Юко розкинь таро що очікувати наступного тижня в Україні» with Вісімка Мечів (перевернута) → Вісімка Пентаклів → Місяць (перевернута) ends with «**Відповідь** на «що очікувати наступного тижня в Україні»: ясності поки не буде. Карти показують позаду ще тіснішу пастку, зараз — щоденне ремесло, далі — густіший туман, тож головне — не йти за привидом.» and then «Це настрій карт, а не прогноз подій.» With a question, the step sits in the answer line and «Разом:» leaves it out, so it appears once. English next-step lines are spoken infinitives, so Four of Pentacles reversed ends «The spread:» with «Next step: stop keeping everything close.» and a question answer with «so the key is to stop keeping everything close.» A yes/no question («чи здам я іспит?», «розклад таро: я здам іспит?») keeps its verdict («так», «радше ні», or «можливо, але не одразу») from the drawn cards' meanings and from the question itself. «Чи він провалиться» and «чи він матиме успіх» do not get the same «так» from the same cards. «Чи запуститься програма» is not read as a loss. A later «Аналіз Юко» or follow-up keeps that verdict and does not say the cards give no reliable yes or no. A question about a place or a group with no «я» / «ти» in it («в Україні», «у світі», «для нас») is read impersonally: the slot lines say «Зараз карти показують…» / «Далі карти малюють…» instead of «ти маєш…», nothing addresses «ти», and the reading ends with «Це настрій карт, а не прогноз подій.» A personal question («що чекає мене на роботі») keeps the personal lines. A reply ask answers the replied-to question. A reply to one of Yuko's own messages answers the question in the ask itself and never quotes her earlier reply; with no question in the ask there is no answer line. The answer stays on every page while you flip. A plain deal («кинь таро») has no answer line.

**Group repeat.** In a group, if the same person asks again within two minutes, she sends one short line («Я щойно розклала тобі карти — гортай той розклад вище.»; for the card of the day, «Твоя карта дня вже вище — сьогодні вона та сама.») instead of another photo. A re-deal verb deals a new spread even inside those two minutes: «а тепер розкидай по вірогідностям що буде далі» or «розкинь таро ще раз» right after a spread; only the very same ask again («Юко розкидай» twice) gets the short line. Other people in the group still get their own spread. Private chats always deal.

**Follow-ups.** Every spread is kept in the chat history with all its cards: the slot, the card, whether it lies reversed, its meaning, «Разом:», and the answer. A reply to the spread photo sees that whole spread too, on any page and after any flip, not only the first card. She reads the kept spread, not the card picture on screen, and in a group the answer has room for all three cards and the question instead of the usual two short sentences. A follow-up such as «Юко що думаєш?» or «а що означає друга карта?» reads every card with its position and side and answers the original question. Her answer is checked before it is sent: if it leaves out a dealt card or names a card outside the spread, she tries once more with the missing cards named, and if that still misses, she sends a short recap of every card with its position and side plus the answer to the question instead. She never re-deals, changes, drops, or adds cards.

**Another deal and probabilities.** Within 30 minutes of a three-card spread in the same chat or topic, a bare deal verb with no «таро» deals a new spread: «а тепер розкидай по вірогідностям що буде далі», «розкинь ще», «погадай ще раз», «витягни одну», "deal again". In a group that line is heard without her name and without a reply to the spread photo. Only exact imperative forms count, followed by nothing, a question, or a short word such as «ще», «по», «на», «мені»; «не розкидай», «розкидай картинки», «розклад автобусів», or «він розкидає речі» do not deal. With no spread in the last 30 minutes, such a line is ordinary chat. If that new deal only asks «що буде далі» (or another question with no person, place, or group of its own) and the previous spread was about a place or a group, the new reading keeps that subject: after «… в Україні» the answer is on «що буде далі в Україні», the slot lines stay «Зараз карти показують…» / «Далі карти малюють…», and nothing addresses «ти». A follow-up that names a person («що чекає мене далі») or a new place keeps its own subject. When a deal ask wants probabilities («по вірогідностям», «аналіз вірогідностей», «шанси», "odds"), the reading ends with «Відсотків і шансів карти не дають: це настрій карт, а не прогноз подій.» instead of the usual mood line, on every page. She never gives odds, chances, or percentages for a war or another real-world outcome (front lines, a ceasefire, elections), and never reads them from cards. A chat reply that does gets replaced before sending by «Відсотків на війну й інші реальні події я не рахую — цього не знають ні карти, ні я.» plus the latest spread's recap (every card with position and side, and its answer) when one was dealt in the last 30 minutes, otherwise plus «Можу розкласти таро на настрій: «Юко, розкинь таро».». Ordinary percentages such as an anime score or the MVS-Index demo price are untouched. A «Аналіз Юко» reading with a percentage in it is not sent.

**«Аналіз Юко».** A three-card spread (phrase ask or `/taro`) has one more button under the pager, «Аналіз Юко» («Yuko's analysis» in English), on every page. Pressing it asks the reply model once for a short reading of that spread (about 4–6 sentences): each card once, in its position and side, the three as one story, and the question answered without certainty, fear, or medical, legal, or money advice. It adds to the caption and never repeats it: a sentence that restates the card chain, the «Разом:» contrast, or the next step already on the spread is cut before sending, while the first sentence that reads each card always stays. It arrives as a new text reply to the spread; the photo caption stays as it is. Anyone in the chat can press it. A second press or a double tap does not ask the model again; it shows «Аналіз уже вище». If the reading leaves out a dealt card, names a card outside the spread, times out, or fails, nothing is sent, she shows «Не вийшло, спробуй ще раз», and the button keeps working. The analysis is kept in chat history for later follow-ups. A button on an old message or a spread older than seven days shows «Ця дія вже недійсна.» The button is not on «Карта дня», a one-card deal, or the short group-repeat line, and it is missing when no reply model is configured. Dealing a spread never calls a model.

Every new ask deals a new spread, including bare `/taro` and repeating the same phrase. The deal is keyed to the asking message and reads the replied-to message as its question when the ask is a reply to someone else; a reply to Yuko reads only the ask. Flipping pages never redeals: the buttons always show the cards that spread dealt. A three-card spread is one photo message. Each page is one dealt card: the photo, the title, the one-line meaning and an italic line that reads that card in its slot («Минуле тримає…», «Зараз ти маєш…», «Далі ти зустрінеш…») all come from that card, so flipping changes all of them together. The «Разом:» synthesis stays under every page, including while you flip. **Попередня** / **Наступна** and the position buttons edit that same message. Those buttons work only on that spread. «Разом:» is built from the dealt cards: it names them in order («Маг → Туз Кубків → Королева Пентаклів.»), picks its sentence by how their themes and sides relate (one theme throughout, an old theme still holding, a shift that stays, a theme that returns, or a pull in different directions), says when one, two or all three cards lie reversed, and ends with the next step. The same theme on a different side reads as a change («Турбота тримає минуле, а зараз хитається»), never as «ще тримає». It does not repeat each card line. The same cards always give the same summary. The photo of a reversed card is not rotated yet; the title marks it «перевернута», and the meaning line is that card's own reversed meaning (Вісімка Мечів перевернута: «Пастка здається тіснішою, бо думки ходять по колу.»), not the upright one. «Одна карта» stays one photo with the same spoken note as the card of the day (the card's own meaning and step) and no three-card pager. Group copy stays brief.

## Lookups

Ask in plain language. A photo or poster ask attaches catalog or anime art when a hit exists. After she chose a character, a follow-up such as «Давай арт» attaches that character’s official catalog art. After she offered or claimed that art, «Так скинь сюди» attaches the same official catalog art. A miss stays an honest miss: she does not keep «Ось офіційний арт», and she does not say she cannot attach art. Group chats still refuse nude photos; only official non-nude catalog art is attached. Catalog lookup uses a whole name or a whole word of that name. A possessive such as Yukong's still names that character. Her own name is ordinary chat: «Аналіз юко» and «Аналіз Юко» stay with Yuko, and they do not open a Star Rail, Genshin, or Warhammer card just because those letters sit inside a longer character name. Those lines also stay ordinary chat: she does not fetch Steam news for them, she does not answer with the live-results refusal, and she does not answer with the MVS-Index digest. A real character ask such as Yukong, Юйкун, or Юкун still resolves.

- **Anime** — title facts, currently airing via `/news`, and posters. Lookup asks Mikai first, so a Ukrainian title such as «Фрірен» returns the Ukrainian name, description, and Ukrainian dub or subtitle releases. In Ukrainian the reply and the poster caption lead with the Ukrainian title. A Ukrainian poster caption also names the poster author and team, with the label «Постер». Melvoice (Melodic Voice) is the primary team: its releases are listed first, with episode progress when Mikai has it. Ask «що озвучив Melodic Voice» for the titles whose Melvoice episodes were first added most recently, plus unfinished dubs, each with progress in the reply language, the first-added date, and a Mikai link. Ukrainian progress uses озвучення or субтитри and the matching серія form, and the title count uses тайтл, тайтли, or тайтлів. «Останні релізи Melvoice» lists the studio's latest public release posts, one title each, newest post first. Each title links to Mikai when the catalog match is clear, and the next line shows the episode, the post date, a Telegram watch link, and a PeerTube link when that post has one. A post that does not match Mikai still appears. If the public posts cannot be read, the list falls back to Mikai's first-added dates. «Що там нового в аніме» and «новини аніме» list what is airing, then a short block of those same latest Melvoice posts. `/news` shows that block too, with a blank line between items. If the Melvoice posts cannot be read, the airing news still goes out. A short follow-up keeps that question: «А в українській озвучці?» lists one newest Ukrainian dub episode per title, and naming Melodic Voice or Melvoice then lists that team's latest public release posts. Older chat context does not replace those lookups. «Дай посилання», including after the previous answer, returns the Mikai title link. `/news` shows a score only when Mikai has one. AniList is the fallback. A clear title ask such as «Юко знайди Фрірен Аніме» uses that catalog card. If both catalogs miss, she searches the web.
- **Genshin Impact** — characters and art from Project Amber. Ukrainian names such as Фуріна resolve.
- **Honkai: Star Rail** — playable roster and art from Project Yatta. Юйкун / Yukong still resolve.
- **Warhammer 40k** — datasheets from Wahapedia. Ordinary single-unit photo asks stay honest: those pages have no unit portraits. Primarch portraits come from the Primarch menu.
- **Steam games** — store name, public price, platforms, short description, header image. Ukrainian titles such as Відьмак 3 resolve.
- **Unclear names** — «розкажи про X» tries franchise catalog, then Steam, then anime, then the web.
- **Web search** — `/search`, «погугли», a general find such as «знайди інформацію про каву», a generic anime find such as «знайди хороше аніме» or «знайди аніме українською», anime news or where to watch, similar-title asks, current-info asks, and a lore or canon check such as «Ну перевіряй» or «Юко, ну перевіряй». `/search` puts one short Yuko sentence on top, drawn only from the returned snippets; if that line cannot be grounded, the source list still shows. Phrase search stays on the returned sources. A lore check uses the replied lore, the Genshin catalog topic, or the web, not Steam store search.
- **MVS-Index** — «яка ціна Netflix», «який зараз індекс», «дайджест акцій», «щоденний дайджест», «покажіть дайджест», «що в дайджесті дня», or a known ticker such as NFLX, `nflx`, or `$NFLX`. She reads stored closes, the index, or the daily digest from the public API and shows `as_of`, the session date, currency, and whether the read is stale. A mixed ticker list can have no single currency. The wording stays demo, not a buy signal. If the service is silent, she briefly says the data is unavailable. Ordinary chat, including «Аналіз юко», «Аналіз Юко», acronyms such as DLC or `$DLC`, lowercase `dis`, a domain such as `nflx.com`, and news or Steam digests such as «дайджест новин», does not fetch that digest.

## News

- `/news` — anime currently airing, pick a title for more. A score appears only when the catalog has one.
- Steam news — «новини Steam», «що нового в іграх», or news for a named Steam game. Official headlines only. A brief unnamed ask such as «коротко, що нового в іграх» or «що нового, коротко, в іграх» still opens that board. Dotted titles such as S.T.A.L.K.E.R. stay one named ask, including a short continuation such as S.T.A.L.K.E.R. 2 or S.T.A.L.K.E.R. Clear Sky, even when later wording follows. A sequel number keeps a following subtitle, including a one-word or lowercase subtitle, even when that subtitle starts with a title word such as the or new. The named lookup stops at that continuation. A Steam cue or locative after the named title stays out of the game name. A later ordinary sentence or one-word follow-up stays separate. A whole-word Steam cue later in the same message still keeps a named miss on that path. A casual «що нового?» or «Юко, коротко: що нового?» stays ordinary chat and does not open that board, even if a later clause mentions games. Ordinary chat such as «Аналіз юко» does not open that board.

## Polls and button menus

«зроби опитування» drafts a question and 2–6 options, then **Надіслати** / **Виправити** / **Скасувати**. «меню з кнопочками» uses the same draft. Named catalog menus and tarot spreads stay on their own paths. The native poll goes out after confirm, unless the ask already gave the exact question and options.

## Memory, settings, privacy

Facts are chat-scoped. Confirmation, Save, `/memory`, and the grouped facts in `/settings` show the fact in ordinary language. A Ukrainian screen uses a Ukrainian label or only the fact text. An English screen uses a readable English label or only the fact text. Internal keys such as `possible_favorite_anime` stay hidden, including for facts already saved. A sensitive fact, an uncertain fact, or a correction waits for that person's Save / Skip. In a group the prompt stays private: a message only that person sees, or the direct chat. The fact itself is not posted in the group. When a group turn queues Save / Skip, she answers with «Гаразд.» or "Alright.", with no poster, caption, sticker, or currently-airing picker buttons, and she does not say the fact is already saved. That short reply is used even when the same message also asked something else, including what is airing now. An ordinary currently-airing ask with no pending confirmation still shows the picker. An ordinary fact that saves without confirmation can still be acknowledged. Direct-chat replies stay as they are. Save, Skip, Forget, Delete, and page taps in the direct chat work for that person; another member cannot use them. Those taps keep the language of the screen, including the toast. Ukrainian is the default. A saved `/language uk` or `/language en` still wins. Telegram's app language alone does not switch the screen. If neither private path works, she may post one short deep-link notice per person per day; later prompts that day stay queued for the direct chat (`/start` from that notice, or `/memory` there, which also shows waiting Save / Skip prompts).

- `/memory` — facts remembered in this chat, shown in ordinary language
- `/settings` — reading, language, delete stored data. Reading and delete taps keep the screen language, including the toast. Ukrainian is the default. A saved `/language uk` or `/language en` still wins. Telegram's app language alone does not switch the screen. Українська and English still set that language.
- `/privacy` — what she stores
- `/language uk` or `/language en` — reply language when the message is unclear, including a photo, video, animation, or sticker with no caption, or a Latin team or title name
- `/dontreadme` / `/readmeplease` — stop or resume reading that person's messages

`/memory`, `/settings`, and `/tasks` are personal. In a group they stay private to that person: a message only they see, or the direct chat. If both private paths fail, `/memory` points to the direct chat with a listing notice, not the confirmation line.

She also keeps chat-scoped summaries of important talks, including an open group talk that involves her, and uses those later.

`/privacy` and delete-my-data cover work-list items: private items of that person are removed, and they are cleared as assignee on shared items.

## Work list

`/todo` is the shared work list. It is separate from watch tasks (`/tasks`). In a group the list is visible to everyone in that chat and shows who is doing what. Anyone in the chat can read it. Anyone in the chat can take an item. Other changes stay with the creator and the assignee. A private title is not posted on the shared list.

`/todo add Замовити молоко` adds an item. The creator is the assignee until someone reassigns it. `/todo` lists open, doing, and blocked items with status and assignee, plus **Take · n** and **Done · n** on the first 50 open items. Take assigns the tapper. Done uses the same close path as `/todo 3 done`, including the warning when other items still wait. A second tap, or a tap on an item that is already closed, is refused. `/todo 3 doing`, `/todo 3 progress …`, `/todo 3 block …`, `/todo 3 assign @olha` (or a reply to that person), `/todo 3 depends 2`, `/todo 3 due tomorrow`, `/todo 3 due 27.12`, `/todo 3 due 27.12 18:00`, `/todo 3 due none`, `/todo 3 done`, and `/todo 3 cancel` update one item. `/todo done` shows recently closed items.

A due date is optional. Times are Europe/Kyiv. A date without a clock time is due that Kyiv day; a date with a time is due at that Kyiv moment. A `DD.MM` date with no year uses the next such day, so `05.01` in late December means 5 January of the next year. The list line and `/todo 3` show the date. An open, doing, or blocked item past due is marked overdue. Only the creator and the assignee can set or clear the date. Closing or cancelling keeps the stored date. An unclear date gets a short hint.

When an open, doing, or blocked item reaches its due moment, Yuko posts one short reminder in the same chat and topic, naming the item and mentioning the assignee. A date without a clock time reminds at 09:00 Kyiv that day. If the item is already past due when she first sees it, she still sends that one line. She does not send the same reminder twice after a restart. Changing the due moment lets the new moment remind once. Clearing the date, closing, or cancelling the item drops the reminder. There is no private reminder, snooze, or ladder of earlier pings.

A named phrase does the same: «Юко, додай справу: замовити молоко», «Юко, список справ», «Юко, справа 3 готова», «Юко, справа 3 до завтра», «Юко, справа 3 без дати». Slash `/todo` works without her name. One item may wait on one other item in the same list. A loop is refused. Closing an item that others still wait on warns.

In a group, a named plan with several steps and people becomes separate shared items. Each item keeps one assignee and a status. A later line such as «Юко, Оля закінчила переклад» updates the matching open item. «Юко, список задач», «Юко, покажи прогрес», and «Юко, покажи список і прогрес» render every open step with its assignee and status. After that plan, `/todo` and `/todo@bot` show the same open items. A chat recap is not the list.

In a private chat the same command keeps that person's own list.

## Watch tasks

Ask her to watch, follow, or periodically check a subject. She clarifies an unclear name, then weekly or monthly. `/tasks` lists the person's watches with pause, resume, and cancel.

## Commands

| Command | What it does |
|---|---|
| `/start` | Intro |
| `/help` | A few phrase examples, then the commands |
| `/menu` | Café menu |
| `/news` | Anime currently airing |
| `/search <query>` | Web search with sources, plus one grounded Yuko sentence when the snippets support it |
| `/idea <text>` | Feedback to the café team |
| `/privacy` | What she stores |
| `/language uk` / `/language en` | Saved reply language when the message is unclear, including captionless media or a Latin team or title name |
| `/dontreadme` / `/readmeplease` | Reading opt-out / opt-in |
| `/memory` | Facts in this chat |
| `/settings` | Reading, language, delete data; taps keep the screen language |
| `/tasks` | Watch tasks |
| `/todo` | Shared work list: add, assign, status, blocker, dependency, due date, one due reminder, Take and Done buttons, close; a group plan becomes separate items |
| `/report` | Report a message (reply) |
| `/moderate` | Send a member's message to Support (reply) |
| `/docs` | Architecture on Telegraph (any chat); the same first and linked pages are reused after a restart |
| `/capabilities` | Capabilities on Telegraph (any chat); Ukrainian by default, `/capabilities en` for English; the same first and linked pages are reused after a restart |
| `/taro` | Three-card tarot spread (any chat), with an opt-in «Аналіз Юко» button; `/taro day` is the card of the day |
| `/stats` | Operator metrics table (last 6h, 🟢 / 🟡 / 🔴). `ADMIN_IDS` in `MAINTENANCE_CHAT_ID` only. Shown on that admin's Maintenance command menu |
| `/menu_add` `/menu_remove` `/menu_price` `/menu_show_admin` | Café menu edits. `ADMIN_IDS` only. Shown on the staff command menu, not the public one |

## Moderation and staff

Public auto-moderation stays rare: spam, abuse, and bots.

- Hard blocklist hit → one short café nudge, 30-minute cooldown per user.
- `/report` (reply) → Support case: dismiss, warn, add keyword, delete. Yuko says she got it only after the case reaches Support. If it does not, she says so and suggests trying again or messaging an admin.
- `/moderate` (reply to a member) → Support **Block** / **No**, plus **Delete** when rights allow. Yuko says she sent it to Support only after the case reaches Support. If it does not, she says so and suggests trying again or messaging an admin.
- Flood in a group → automatic Support alert with **Block** / **No**.
- Ordinary café chat does not auto-forward to Support.
- Membership and bot joins go to the alarm chat.

## Keeping this doc alive

When a change alters what a person can ask, tap, or receive, update the matching section here and in `docs/capabilities.uk.md` in the same PR. List live behavior on `main`. The source file can keep growing; Telegraph publish splits a long page.
