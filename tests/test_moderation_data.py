from services.moderation_data import is_toxic, normalize


def test_is_toxic_detects_lemma_variants():
    keywords = ["тупий"]
    assert is_toxic("ти тупий", keywords)
    assert is_toxic("яка ти тупа сьогодні", keywords)
    assert not is_toxic("гарний день", keywords)


def test_is_toxic_detects_phrase():
    keywords = ["заткнись"]
    assert is_toxic("просто заткнись вже", keywords)
    assert not is_toxic("привіт, як справи", keywords)


def test_is_toxic_matches_english_keywords():
    keywords = ["idiot"]
    assert is_toxic("you are an idiot", keywords)
    assert not is_toxic("you are wonderful", keywords)


def test_normalize_collapses_letter_spacing_evasion():
    assert normalize("т у п и й") == "тупий"


def test_normalize_does_not_merge_separate_words():
    # "ти тупий" is two real words and must stay separate, not collapse into one.
    assert normalize("ти тупий") == "ти тупий"
