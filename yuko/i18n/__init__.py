"""Localized strings for Ukrainian and English."""

from yuko.i18n import en, uk


def catalog(language: str):
    return en if language == "en" else uk
