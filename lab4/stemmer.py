"""Russian suffix stemmer and the shared normalization for index and search."""

import re
from runpy import run_path
import sys
from functools import lru_cache
from pathlib import Path

tokenize = run_path(str(Path(__file__).resolve().parents[1] / "lab3/main.py"))["tokenize"]

RUSSIAN = re.compile("[а-я]+")
VOWEL = re.compile("[аеиоуыэюя]")
DERIVATIONAL = re.compile("[аеиоуыэюя][^аеиоуыэюя]")


def suffixes(endings):
    return tuple(sorted(endings.split(), key=len, reverse=True))


PERFECTIVE = suffixes("ив ивши ившись ыв ывши ывшись")
PERFECTIVE_AY = suffixes("в вши вшись")
ADJECTIVE = suffixes("ее ие ые ое ими ыми ей ий ый ой ем им ым ом его ого ему ому их ых ую юю ая яя ою ею")
PARTICIPLE = suffixes("ивш ывш ующ")
PARTICIPLE_AY = suffixes("ем нн вш ющ щ")
VERB = suffixes("ила ыла ена ейте уйте ите или ыли ей уй ил ыл им ым ен ило ыло ено ят ует уют ит ыт ены ить ыть ишь ую ю")
VERB_AY = suffixes("ла на ете йте ли й л ем н ло но ет ют ны ть ешь нно")
NOUN = suffixes("а ев ов ие ье е иями ями ами еи ии и й ией ей ой ий иям ям ием ам ом ем о у ах иях ях ы ь ию ю ью ия ья я")


def remove(word, endings, after=""):
    for ending in endings:
        if word.endswith(ending):
            prefix = word[:-len(ending)]
            if not after or (prefix and prefix[-1] in after):
                return prefix
    return word


@lru_cache(maxsize=65536)
def stem(word):
    if not RUSSIAN.fullmatch(word):
        return word
    first_vowel = VOWEL.search(word)
    if first_vowel is None:
        return word
    start = first_vowel.end()
    first_region = DERIVATIONAL.search(word)
    second_region = DERIVATIONAL.search(word, first_region.end()) if first_region else None

    tail = word[start:]
    changed = remove(tail, PERFECTIVE)
    if changed == tail:
        changed = remove(tail, PERFECTIVE_AY, "ая")
    if changed == tail:
        tail = remove(tail, ("ся", "сь"))
        adjective = remove(tail, ADJECTIVE)
        if adjective != tail:
            changed = remove(adjective, PARTICIPLE)
            tail = remove(adjective, PARTICIPLE_AY, "ая") if changed == adjective else changed
        else:
            verb = remove(tail, VERB)
            if verb == tail:
                verb = remove(tail, VERB_AY, "ая")
            tail = remove(tail, NOUN) if verb == tail else verb
    else:
        tail = changed

    tail = remove(tail, ("и",))
    shorter = remove(tail, ("ость", "ост"))
    if second_region and start + len(shorter) >= second_region.end():
        tail = shorter
    if tail.endswith("нн"):
        tail = tail[:-1]
    else:
        tail = remove(tail, ("ейше", "ейш"))
        tail = tail[:-1] if tail.endswith("нн") else remove(tail, ("ь",))
    return word[:start] + tail


def terms(text, stemming=False):
    for kind, token in tokenize(text):
        yield stem(token) if stemming and kind == "word" else token


if __name__ == "__main__":
    for line in sys.stdin:
        print(" ".join(terms(line, stemming=True)))
