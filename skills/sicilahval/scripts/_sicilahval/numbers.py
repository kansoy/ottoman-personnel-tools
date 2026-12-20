"""Bounded literal-number checks; no currency conversion or date completion.

The Turkish cardinal routine follows the existing personnel_evidence helpers.
Ambiguous punctuation retains both decimal and grouping readings for review.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

TR = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6,
      "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10, "yirmi": 20, "otuz": 30,
      "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80, "doksan": 90}
EN = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
      "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
      "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
      "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
      "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}


def fold_with_map(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    mapping: list[int] = []
    for index, char in enumerate(text):
        piece = "".join(c for c in unicodedata.normalize("NFKD", char.lower().replace("ı", "i"))
                        if not unicodedata.combining(c))
        for folded_char in piece:
            chars.append(folded_char)
            mapping.append(index)
    return "".join(chars), mapping


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower().replace("ı", "i"))
                   if not unicodedata.combining(c))


def _cardinal(text: str, words: dict, hundred: str, thousand: str, million: str) -> Decimal | None:
    folded = fold(text)
    if words is EN:
        # English permits a conjunction after a scale, not between arbitrary
        # numbers: "one hundred and fifty" is 150; "one and two" is not 3.
        folded = re.sub(r"\b(hundred|thousand|million)[\s-]+and[\s-]+", r"\1 ", folded)
    raw = re.sub(r"[\s'’\-]", "", folded)
    half = Decimal(0)
    if raw.endswith("bucuk"):
        raw = raw[:-5]
        half = Decimal("0.5")
    tokens = re.findall("|".join(sorted(set(words) | {hundred, thousand, million}, key=len, reverse=True)), raw)
    if not raw or "".join(tokens) != raw:
        return None
    total = group = 0
    for token in tokens:
        if token in words:
            group += words[token]
        elif token == hundred:
            group = max(group, 1) * 100
        elif token == thousand:
            total += max(group, 1) * 1000
            group = 0
        else:
            total = (total + max(group, 1)) * 1000000
            group = 0
    return Decimal(total + group) + half


def literal_values(text: str) -> set[Decimal]:
    """Read complete amount literals; an empty set means mechanically unchecked."""
    raw = fold(text).strip()
    raw = re.sub(r"\s*(?:kurus|gurus|lira|para|piasters?|pounds?)\s*$", "", raw).strip()
    values: set[Decimal] = set()
    if re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", raw):
        values.add(Decimal(raw.replace(",", ".")))
    if re.fullmatch(r"[+-]?\d{1,3}(?:[.,\s]\d{3})+", raw):
        values.add(Decimal(re.sub(r"[.,\s]", "", raw)))
    for words, hundred, thousand, million in ((TR, "yuz", "bin", "milyon"), (EN, "hundred", "thousand", "million")):
        value = _cardinal(raw, words, hundred, thousand, million)
        if value is not None:
            values.add(value)
    return values


def number_spans(text: str) -> list[tuple[int, int, set[Decimal]]]:
    """Return literal candidates and their positions in folded text."""
    matches = []
    raw = fold(text)
    for match in re.finditer(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?(?!\w)", raw):
        matches.append((match.start(), match.end(), literal_values(match.group())))
    # Transcriptions can omit the space in "Zilhicce1299". Recognize only
    # complete four-digit years after named months, not arbitrary word suffixes
    # or a shortened part of a longer digit token. Keep source offsets intact.
    months = ("muharrem", "safer", "rebiulevvel", "rebiulahir", "cemaziyelevvel",
              "cemaziyelahir", "receb", "recep", "saban", "ramazan", "sevval",
              "zilkade", "zilhicce", "kanunusani", "subat", "mart", "nisan",
              "mayis", "haziran", "temmuz", "agustos", "eylul", "tesrinievvel",
              "tesrinisani", "kanunuevvel")
    pattern = r"(?<!\w)(?:" + "|".join(months) + r")(?P<year>\d{4})(?!\w)"
    for match in re.finditer(pattern, raw):
        matches.append((match.start("year"), match.end("year"), literal_values(match.group("year"))))
    for words, scales in ((TR, ("yuz", "bin", "milyon", "bucuk")), (EN, ("hundred", "thousand", "million"))):
        tokens = "|".join(sorted(set(words) | set(scales), key=len, reverse=True))
        if words is EN:
            # Keep the conjunction in the same numerical run when it follows
            # a scale and another number follows it. Do not absorb prose such
            # as "one hundred and subsequently ...".
            with_and = r"(?:hundred|thousand|million)[\s-]+and(?=[\s-]+(?:" + tokens + r")(?!\w))"
            tokens = with_and + "|" + tokens
        for match in re.finditer(r"(?<!\w)(?:" + tokens + r")(?:[\s-]*(?:" + tokens + r"))*(?!\w)", raw):
            matches.append((match.start(), match.end(), literal_values(match.group())))
    return matches


def written_number_spans_original(text: str) -> list[tuple[int, int, set[Decimal]]]:
    """Return written cardinal spans mapped back to original string offsets."""
    folded, mapping = fold_with_map(text)
    if not folded:
        return []
    matches: list[tuple[int, int, set[Decimal]]] = []
    for words, scales in ((TR, ("yuz", "bin", "milyon", "bucuk")), (EN, ("hundred", "thousand", "million"))):
        tokens = "|".join(sorted(set(words) | set(scales), key=len, reverse=True))
        if words is EN:
            with_and = r"(?:hundred|thousand|million)[\s-]+and(?=[\s-]+(?:" + tokens + r")(?!\w))"
            tokens = with_and + "|" + tokens
        for match in re.finditer(r"(?<!\w)(?:" + tokens + r")(?:[\s-]*(?:" + tokens + r"))*(?!\w)", folded):
            values = literal_values(match.group())
            if not values:
                continue
            orig_start = mapping[match.start()]
            orig_end = mapping[match.end() - 1] + 1
            while orig_end < len(text) and unicodedata.combining(text[orig_end]):
                orig_end += 1
            matches.append((orig_start, orig_end, values))
    return matches


def number_runs(text: str) -> set[Decimal]:
    return set().union(*(values for _, _, values in number_spans(text)))


_TR_MONTH_SUFFIX = (
    r"(?:(?:s|n|y)?(?:i|u)?(?:n(?:in|de|da|e|a|den|dan|deki|daki))?"
    r"|(?:i|u)?(?:nde|nda|ne|na|nden|ndan|ndeki|ndaki)"
    r"|de|da|te|ta|den|dan|ten|tan|deki|daki|e|a|i|u)?"
)

_HIJRI_MONTH_PATTERNS: tuple[tuple[int, str], ...] = (
    (1, r"muharrem"),
    (2, r"safer"),
    (3, r"rebiu['’\- ]?l[\- ]?evvel|rebiulevvel|rabi['’\- ]?al[\- ]?awwal"),
    (4, r"rebiu['’\- ]?l[\- ]?ahire?|rebiulahire?|rebiu['’\- ]?s[\- ]?sani|rebiussani|rabi['’\- ]?al[\- ]?thani"),
    (5, r"cemaziy[eu]['’\- ]?l[\- ]?evvel|cemaziyelevvel|cemaziyulevvel|jumada['’\- ]?al[\- ]?awwal"),
    (6, r"cemaziy[eu]['’\- ]?l[\- ]?ahire?|cemaziyelahire?|cemaziyulahire?|jumada['’\- ]?al[\- ]?thani"),
    (7, r"rece[bp]|rajab"),
    (8, r"saban|shaban"),
    (9, r"ramazan|ramadan"),
    (10, r"sevval|shawwal"),
    (11, r"zi['’\- ]?l[\- ]?kade|zilkade|dhu['’\- ]?al[\- ]?qadah"),
    (12, r"zi['’\- ]?l[\- ]?hicce|zilhicce|dhu['’\- ]?al[\- ]?hijjah"),
)

_SOLAR_MONTH_PATTERNS_TR: tuple[tuple[int, str], ...] = (
    (1, r"kanun[\- ]?[iu][\- ]?sani|kanunusani|kanunisani|ocak"),
    (2, r"subat"),
    (3, r"mart"),
    (4, r"nisan"),
    (5, r"mayis"),
    (6, r"haziran"),
    (7, r"temmuz"),
    (8, r"agustos"),
    (9, r"eylul"),
    (10, r"tesrin[\- ]?i[\- ]?evvel|tesrinievvel|ekim"),
    (11, r"tesrin[\- ]?i[\- ]?sani|tesrinisani|kasim"),
    (12, r"kanun[\- ]?[iu][\- ]?evvel|kanunuevvel|kanunievvel|aralik"),
)

_SOLAR_MONTH_PATTERNS_EN: tuple[tuple[int, str], ...] = (
    (1, r"january"),
    (2, r"february"),
    (3, r"march"),
    (4, r"april"),
    (5, r"may"),
    (6, r"june"),
    (7, r"july"),
    (8, r"august"),
    (9, r"september"),
    (10, r"october"),
    (11, r"november"),
    (12, r"december"),
)


def month_values(text: str) -> tuple[set[int], set[int]]:
    """Return (hijri_months, solar_months) recognized from explicit month names.

    Solar (Rumi/Gregorian/Julian) months use civil numbering (Jan/Kanunusani=1 ..
    Dec/Kanunuevvel=12), matching Ottoman archival extraction conventions.
    """
    raw = fold(text)
    hijri: set[int] = set()
    solar: set[int] = set()
    for month, stem in _HIJRI_MONTH_PATTERNS:
        if re.search(r"(?<![a-z])(?:" + stem + r")" + _TR_MONTH_SUFFIX + r"(?![a-z])", raw):
            hijri.add(month)
    for month, stem in _SOLAR_MONTH_PATTERNS_TR:
        if re.search(r"(?<![a-z])(?:" + stem + r")" + _TR_MONTH_SUFFIX + r"(?![a-z])", raw):
            solar.add(month)
    for month, word in _SOLAR_MONTH_PATTERNS_EN:
        if re.search(r"(?<![a-z])" + word + r"(?![a-z])", raw):
            solar.add(month)
    return hijri, solar


def day_values(text: str) -> set[int]:
    """Read bounded day expressions, including inflected Turkish forms.

    These are literal candidates, not a calendar parser. An empty set means the
    spelling remains unchecked; it must not be rejected because a year parsed.
    """
    raw = fold(text)
    year_spans = [(begin, end) for begin, end, _ in number_spans(raw)
                  if re.match(r"\s*(?:senesi|senesinde|sene|yili|yilinda|year)\b", raw[end:])]
    matches = [(m.start(), m.end(), int(m.group(1))) for m in re.finditer(
        r"(?<!\d)([0-3]?\d)(?:st|nd|rd|th)?(?!\d)", raw) if 1 <= int(m.group(1)) <= 31]
    # Inflected forms belong to the complete compound: "yirmi besine" is
    # 25 and "on sekizinden" is 18. Do not accept only the bare tens prefix.
    forms = {
        1: ("birinde", "birine", "birinden", "birinci", "birincisinde"),
        2: ("ikisinde", "ikisine", "ikisinden", "ikinci", "ikincisinde"),
        3: ("ucunde", "ucune", "ucunden", "ucuncu", "ucuncusunde"),
        4: ("dordunde", "dordune", "dordunden", "dorduncu", "dorduncusunde"),
        5: ("besinde", "besine", "besinden", "besinci", "besincisinde"),
        6: ("altisinda", "altisina", "altisindan", "altinci", "altincisinda"),
        7: ("yedisinde", "yedisine", "yedisinden", "yedinci", "yedincisinde"),
        8: ("sekizinde", "sekizine", "sekizinden", "sekizinci", "sekizincisinde"),
        9: ("dokuzunda", "dokuzuna", "dokuzundan", "dokuzuncu", "dokuzuncusunda"),
        10: ("onunda", "onuna", "onundan", "onuncu", "onuncusunda"),
        20: ("yirmisinde", "yirmisine", "yirmisinden", "yirminci", "yirmincisinde"),
        30: ("otuzunda", "otuzuna", "otuzundan", "otuzuncu", "otuzuncusunda"),
    }
    for value in range(1, 32):
        tens, unit = divmod(value, 10)
        if value in forms:
            candidates = forms[value]
        else:
            prefix = {1: "on", 2: "yirmi", 3: "otuz"}[tens]
            candidates = tuple(prefix + " " + form for form in forms[unit])
        for candidate in candidates:
            pattern = r"(?<!\w)" + r"[\s,.;:-]*".join(map(re.escape, candidate.split())) + r"(?!\w)"
            matches.extend((m.start(), m.end(), value) for m in re.finditer(pattern, raw))
    matches.extend((m.start(), m.end(), 1) for m in re.finditer(r"(?<!\w)gurre(?:si(?:nde|nden|nin|ne)?|sinde)?(?!\w)", raw))
    english = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth",
               7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth", 11: "eleventh", 12: "twelfth",
               13: "thirteenth", 14: "fourteenth", 15: "fifteenth", 16: "sixteenth", 17: "seventeenth",
               18: "eighteenth", 19: "nineteenth", 20: "twentieth", 30: "thirtieth"}
    for value in range(1, 32):
        phrase = english.get(value) or ("twenty" if value < 30 else "thirty") + " " + english[value % 10]
        pattern = r"(?<!\w)" + r"[\s,-]+".join(map(re.escape, phrase.split())) + r"(?!\w)"
        matches.extend((m.start(), m.end(), value) for m in re.finditer(pattern, raw))
    selected = []
    for begin, end, value in sorted(matches, key=lambda item: (-(item[1] - item[0]), item[0])):
        if any(begin < stop and end > start for start, stop in year_spans):
            continue
        if not any(begin < stop and end > start for start, stop, _ in selected):
            selected.append((begin, end, value))
    result = {value for _, _, value in selected}
    for begin, end, values in number_spans(raw):
        if not any(begin < stop and end > start for start, stop in year_spans) and not any(begin < stop and end > start for start, stop, _ in selected):
            result.update(int(value) for value in values if value == int(value) and 1 <= value <= 31)
    return result
