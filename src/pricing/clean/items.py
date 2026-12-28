"""Find the product behind a code or a typed name. When in doubt, say so and do not guess."""

import re

import pandas as pd
from rapidfuzz import fuzz


def normalise(name: str) -> str:
    """Lower case, with punctuation as spaces. `+` stays: `Ultimate+` is another model."""
    return re.sub(r"[^a-z0-9+.]+", " ", name.lower()).strip()


def similarity(left: str, right: str) -> float:
    """0 to 100. The best of three views: same words, same letters without spaces, extra words.

    A name that is only part of the other gets at most 95, so an exact name always wins.
    """
    return max(
        fuzz.token_sort_ratio(left, right),
        fuzz.ratio(left.replace(" ", ""), right.replace(" ", "")),
        0.95 * fuzz.token_set_ratio(left, right),
    )


def more_specific(text: str, best: list[str], other: list[str]) -> bool:
    """True if `text` holds a complete name of both, and the one of `best` says more.

    `Dual Drive Go USB` contains both `Dual Drive` and `Dual Drive Go`: it is the second.
    """
    words = set(text.split())
    longest = [
        max((w for n in names if (w := set(normalise(n).split())) <= words), key=len, default=set())
        for names in (best, other)
    ]
    return bool(longest[1]) and longest[0] > longest[1]


def match_name(name: str, options: dict[str, list[str]], limits: dict) -> dict:
    """Best product for a name. `options` lists the known names of each SKU."""
    text = normalise(name)
    scores = sorted(
        ((max(similarity(text, normalise(o)) for o in names), sku)
         for sku, names in options.items()),
        reverse=True,
    )  # fmt: skip
    if not scores or not text:
        return {"sku": None, "best": None, "score": 0.0, "lead": 0.0}
    close = [sku for score, sku in scores if scores[0][0] - score < limits["minimum_lead"]]
    best = next(
        (a for a in close
         if all(more_specific(text, options[a], options[b]) for b in close if b != a)),
        None,
    )  # fmt: skip
    sure = best is not None and scores[0][0] >= limits["minimum_score"]
    best = best or scores[0][1]
    score = next(value for value, sku in scores if sku == best)
    lead = score - max((value for value, sku in scores if sku != best), default=0.0)
    return {"sku": best if sure else None, "best": best, "score": score, "lead": lead}


def rounded(barcode: str) -> str:
    """A barcode as Excel ruins it: 2001103699977 becomes 2.00110E+12."""
    return f"{float(barcode):.5E}"


def match_items(lines: pd.DataFrame, items: pd.DataFrame, limits: dict) -> pd.DataFrame:
    """Add `sku` and `match_method` to till lines: by code first, then by name.

    A rounded barcode fits several products, so it only narrows down which names are possible.
    """
    by_code = dict(zip(items["sku"], items["sku"], strict=True))
    by_code |= dict(zip(items["barcode"], items["sku"], strict=True))
    short = items["barcode"].map(rounded)
    names = {sku: [name] for sku, name in zip(items["sku"], items["name"], strict=True)}
    unnamed = {normalise(n) for n in limits["unnamed"]}

    def match(code: str, name: str) -> dict:
        nothing = {"sku": None, "best": None, "score": 0.0, "lead": 0.0}
        full = code.zfill(limits["code_length"]) if code else ""
        if code in by_code:
            return nothing | {"sku": by_code[code], "match_method": "code"}
        if full in by_code:
            return nothing | {"sku": by_code[full], "match_method": "code, zeros restored"}
        if normalise(name) in unnamed:
            return nothing | {"match_method": "unnamed item"}
        options, method = names, "name"
        if re.fullmatch(r"\d\.\d+E\+\d+", code):
            options = {sku: names[sku] for sku in items.loc[short == code, "sku"]}
            method = "rounded barcode and name"
        elif code:
            return nothing | {"match_method": "unknown code"}
        found = match_name(name, options, limits)
        return found | {"match_method": method if found["sku"] else "uncertain name"}

    pairs = lines[["code", "name"]].drop_duplicates()
    found = pd.DataFrame(
        [match(c, n) for c, n in zip(pairs["code"], pairs["name"], strict=True)], index=pairs.index
    )
    return lines.merge(pairs.join(found), on=["code", "name"], how="left", validate="m:1")


def match_titles(titles: pd.Series, options: dict[str, list[str]], limits: dict) -> pd.DataFrame:
    """The product behind each different title, one row per title, as given by `match_name`."""
    different = titles.unique()
    return pd.DataFrame([match_name(t, options, limits) for t in different], index=different)


def pack_sizes(title: str) -> set[int]:
    """Pack sizes named in a title: `Pack of 3` and `3 Pack` both give 3."""
    found = re.findall(r"pack of (\d+)|(\d+)[ -]pack", title.lower())
    return {int(a or b) for a, b in found}
