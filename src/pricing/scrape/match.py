"""Decide which listings in different stores are the same product model.

A listing name is split into parts that must agree (brand, model code, version words, sizes and
capacities) and ordinary words, which only need to be similar. Colours are ignored, so colour
variants become one model.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import pandas as pd
from rapidfuzz import fuzz

from pricing.config import load_config

# Where the model name usually ends; words after it are mostly marketing.
NOUNS = {
    "mice": r"mouse",
    "mouse_pads": r"(?:mouse ?pad|mouse ?mat|desk ?mat)s?",
    "headsets": r"(?:headset|headphone)s?",
    "keyboards": r"keyboards?",
    "controllers": r"(?:controller|gamepad|joystick)s?",
}
ROMAN = {"ii": "2", "iii": "3", "iv": "4"}


@dataclass(frozen=True)
class ModelKey:
    """The parts of a listing name that identify the model."""

    category: str
    brand: str
    strict: frozenset[str]  # codes, numbers and version words: must be equal
    words: frozenset[str]  # other words: must be similar
    specs: dict[str, str] = field(default_factory=dict, hash=False)  # must not contradict


@cache
def _lists() -> dict[str, Any]:
    config = load_config("matching")
    aliases = {_plain(k): _plain(v) for k, v in config["brand_aliases"].items()}
    aliases.update({_plain(b): _plain(b) for b in config["brands"]})
    return {
        "brands": sorted(aliases.items(), key=lambda pair: -len(pair[0])),
        "noise": set(config["noise"]),
        "colours": set(config["colours"]),
        "versions": set(config["versions"]),
        "excluded_words": [_plain(w) for w in config["excluded_words"]],
        "excluded_conditions": [_plain(w) for w in config["excluded_conditions"]],
        "part_numbers": list(config["part_numbers"].items()),
        "min_score": config["min_name_score"],
    }


def _plain(text: str) -> str:
    """Lower case letters and digits separated by single spaces."""
    text = unicodedata.normalize("NFKD", text.replace("×", "x")).lower()
    text = text.replace("+", " plus ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _head(name: str) -> str:
    """The name before its first dash, comma or bracket; colour and details come after."""
    return re.split(r"\s[–—-]\s|,|\(", name)[0]


def is_excluded(name: str) -> bool:
    """True for accessories, bundles and items that are not new."""
    # The condition can be written anywhere. Accessories are judged by the main name only,
    # because long descriptions mention cables and adapters that come in the box.
    full, head = f" {_plain(name)} ", f" {_plain(_head(name))} "
    lists = _lists()
    return any(f" {word} " in full for word in lists["excluded_conditions"]) or any(
        f" {word} " in head for word in lists["excluded_words"]
    )


def not_new_reason(name: str, category: str = "", condition: str = "new") -> str | None:
    """Why a listing is not a new product, judged by its title, category and store badge."""
    text = f" {_plain(f'{name} {category} {condition}')} "
    found = next((w for w in _lists()["excluded_conditions"] if f" {w} " in text), None)
    return f"not new: {found}" if found else None


def _read_specs(name: str, category: str) -> dict[str, str]:
    """Sizes, capacities and pack counts found anywhere in the full name."""
    text = unicodedata.normalize("NFKD", name.replace("×", "x")).lower()
    text = re.sub(r"[-_/]", " ", text)
    specs = {}
    if category in ("ram", "usb_drives"):
        kit = re.search(r"(\d+) ?x ?(\d+) ?gb", text)
        kit_reversed = re.search(r"(\d+) ?gb ?x ?(\d+)", text)
        sizes = [int(n) for n in re.findall(r"(\d+) ?gb", text)]
        sizes += [1024 * int(n) for n in re.findall(r"(\d+) ?tb", text)]
        if kit:
            sizes.append(int(kit[1]) * int(kit[2]))
            specs["modules"] = kit[1]
        elif kit_reversed:
            sizes.append(int(kit_reversed[1]) * int(kit_reversed[2]))
            specs["modules"] = kit_reversed[2]
        if category == "usb_drives" and not sizes:  # SDCZ73-064G or SDDDC4-1T00
            sizes = [int(n) for n in re.findall(r"\b0*(\d+)g\b", text)]
            sizes += [1024 * int(n) for n in re.findall(r"\b(\d)t00\b", text)]
        if sizes:
            specs["capacity"] = str(max(sizes))
    if category == "ram":
        if ddr := re.search(r"ddr ?(\d)", text):
            specs["ddr"] = ddr[1]
        if speed := re.search(r"(\d{4}) ?(?:mhz|mt|mts)?\b", text):
            specs["speed"] = speed[1]
        if latency := re.search(r"\bc(?:l ?)?(\d\d)\b", text):
            specs["latency"] = latency[1]
        laptop = re.search(r"so ?dimm|laptop|notebook", text)
        specs["form"] = "laptop" if laptop else "desktop"
    if category == "mouse_pads":
        if size := re.search(r"(\d{3,4}) ?(?:mm)? ?x ?(\d{3,4})", text):
            specs["size"] = "x".join(sorted(size.groups()))
        # Largest first: "Extra Large XXL Extended" is an XXL pad.
        sizes = {"3xl": "3xl|xxxl", "xxl": "xxl", "xl": "xl|extra large|extended"}
        sizes |= {"large": "large|l", "medium": "medium|m", "small": "small|s"}
        found = (size for size, words in sizes.items() if re.search(rf"\b({words})\b", text))
        if size_word := next(found, None):
            specs["size_word"] = size_word
    if category == "fans":
        pack = re.search(r"\b(?:x ?(\d)\b|(\d) ?(?:pack|in ?1|fans?\b)|pack of (\d))", text)
        if re.search(r"triple|trio", text):
            specs["pack"] = "3"
        elif pack:
            specs["pack"] = next(g for g in pack.groups() if g)
        else:
            specs["pack"] = "1"
        specs["reverse"] = str("reverse" in text)
        if size := re.search(r"\b(\d{2}0) ?(?:mm)?\b", text):
            specs["size"] = size[1]
    if category == "keyboards":
        layouts = {"full": r"full size", "tkl": r"tkl|tenkeyless", "compact": r"compact"}
        head = _plain(_head(name))
        for layout, words in layouts.items():
            if re.search(rf"\b({words})\b", head):
                specs["layout"] = layout
    if category in ("mice", "controllers") and re.search(r"\bdock\b|charging station", text):
        specs["dock"] = "True"
    # Outside the main name, "RGB" usually describes lighting modes. Pads name it after a dash.
    where = text if category in ("mouse_pads", "ram") else _plain(_head(name))
    if re.search(r"\bnon ?a?rgb\b", where):
        specs["rgb"] = "False"
    elif re.search(r"rgb\b", where):
        specs["rgb"] = "True"
    elif category == "ram":
        specs["rgb"] = "False"
    if category in ("mice", "keyboards", "headsets", "controllers"):
        has_wireless = re.search(r"wireless|tri ?mode|dual ?mode|2\.4", text)
        if has_wireless or "wired" in text:
            specs["link"] = "wireless" if has_wireless else "wired"
    return specs


def read_name(name: str, category: str) -> ModelKey | None:
    """Split a listing name into its parts. None if the brand or model is unclear."""
    lists = _lists()
    if is_excluded(name):
        return None
    head = _plain(_head(name))
    for code, series in lists["part_numbers"]:
        head = re.sub(rf"\b{code}\b", series, head)
    brand = next((b for a, b in lists["brands"] if re.match(rf"{a}\b", head)), None)
    if brand is None:
        return None
    while found := next((a for a, _ in lists["brands"] if re.match(rf"{a}\b", head)), None):
        head = head[len(found) :].strip()
    if (noun := NOUNS.get(category)) and (match := re.search(rf"\b{noun}\b", head)):
        after = head[match.end() :].split()
        # Versions sometimes follow the noun: "gaming mouse v2".
        kept = [w for w in after if w in lists["versions"] or re.fullmatch(r"v\d", w)]
        head = " ".join([head[: match.start()], *kept])

    head = re.sub(r"\bv (\d)\b", r"v\1", head)
    head = re.sub(r"\bultra (light(weight)?|slim|thin)\b", " ", head)
    head = re.sub(r"\b(\d) 0\b", r"\1", head)  # "2.0" is the same as "2"
    if category in ("ram", "usb_drives"):  # already read as specs
        head = re.sub(r"\b\d+ ?x ?\d+ ?(gb)?\b|\b\d+ ?[gt]b( ?x ?\d+)?\b|\bx ?\d\b", " ", head)
        head = re.sub(r"\b\d{4} ?(mhz|mts|mt s|mt)?\b|\bc(l ?)?\d\d\b|\bddr ?\d\b", " ", head)
        head = re.sub(r"\b3 ?[0-2] ?(gen ?\d)?\b|\b0*\d+g\b|\b\dt00\b", " ", head)  # USB 3.x
    if category == "fans":
        head = re.sub(r"\b\d{2}0 ?(mm)?\b|\bpack of \d\b", " ", head)
        head = re.sub(r"\b\d ?(pack|in ?1|fans?)\b|\bx\d\b", " ", head)
        head = re.sub(r"\b(single|triple|trio|pack|reverse)\b", " ", head)
    if category == "mouse_pads":
        head = re.sub(r"\b\d{3,4} ?x ?\d{3,4}( ?x ?\d+)? ?(mm)?\b", " ", head)
        head = re.sub(r"\b(3xl|xxxl|xxl|xl|l|m|s|extended|large|medium|small)\b", " ", head)
    head = re.sub(r"\btype [ac]\b|\b\d ?khz\b", " ", head)
    # "2nd Gen", "Gen 2" and "Gen II" are the same generation.
    head = re.sub(r"\b(\d)(?:st|nd|rd|th) gen\b", r"gen\1", head)
    head = re.sub(r"\bgen (\d|ii|iii)\b", lambda m: f"gen{ROMAN.get(m[1], m[1])}", head)
    head = re.sub(r"\b\d+ ?(mm|hz|dpi|g|mah)\b|\b7 1\b|\b2 4 ?g(hz)?\b|\b\d\d keys?\b", " ", head)

    if category != "controllers":  # the G7 Pro 8K is a different controller from the G7 Pro
        head = re.sub(r"\b\dk\b", " ", head)

    strict, words = set(), set()
    for word in head.split():
        word = ROMAN.get(word, word)
        # Some stores write "x68max" or "l80pro" as one word.
        joined = re.fullmatch(r"([a-z]+\d+)(pro|max|plus|ultra|se|air|mini|he)", word)
        for part in joined.groups() if joined else (word,):
            if part in lists["colours"] or part in lists["noise"]:
                continue
            if re.fullmatch(r"(?=.*\d)[a-z0-9]{10,}", part):
                continue  # manufacturer part numbers are shown by only some stores
            is_strict = len(part) == 1 or part in lists["versions"] or re.search(r"\d", part)
            (strict if is_strict else words).add(part)
    if not strict and not words and category != "ram":
        return None
    return ModelKey(
        category, brand, frozenset(strict), frozenset(words), _read_specs(name, category)
    )


def guess_category(name: str) -> str | None:
    """Category of a product from its name alone, for sitemap links."""
    text = _plain(name)
    patterns = [("mouse_pads", NOUNS["mouse_pads"])]
    patterns += [(c, NOUNS[c]) for c in ("keyboards", "headsets", "controllers", "mice")]
    patterns += [("ram", r"ddr ?[345]"), ("usb_drives", r"flash drive|dual drive|usb drive")]
    patterns += [("fans", r"case fans?|uni fan|\d\d0 ?mm.*fans?|fans?.*\d\d0 ?mm|argb fans?")]
    return next((c for c, pattern in patterns if re.search(rf"\b(?:{pattern})\b", text)), None)


def same_specs(a: ModelKey, b: ModelKey) -> bool:
    """False if a size, capacity or connection contradicts."""
    if any(a.specs[k] != b.specs[k] for k in a.specs.keys() & b.specs.keys()):
        return False
    # Never guess a capacity: it decides the price.
    needed = ("capacity", "speed") if a.category == "ram" else ("capacity",)
    if a.category in ("ram", "usb_drives"):
        return all(k in a.specs and k in b.specs for k in needed)
    # Size and lighting decide a pad's price too, unless a model code already settles it.
    sizes = {"size", "size_word", "rgb"}
    if a.category == "mouse_pads" and not has_model_code(a):
        return (sizes & a.specs.keys()) == (sizes & b.specs.keys())
    return True


def has_model_code(key: ModelKey) -> bool:
    """True for a code such as m711. Version marks such as v2 are too common to count."""
    return any(re.search(r"[a-z]\d|\d[a-z]", s) and not re.fullmatch(r"v\d", s) for s in key.strict)


def match_score(a: ModelKey, b: ModelKey, link_may_be_missing: bool = False) -> float:
    """0 if they are different models, otherwise 1 to 100 for how alike the names are.

    `link_may_be_missing` accepts a name that does not say "wireless". Use it only to choose
    pages to visit, because the page itself then gives the full name.
    """
    if (a.category, a.brand, a.strict) != (b.category, b.brand, b.strict):
        return 0
    if not same_specs(a, b):
        return 0
    # "Model D" and "Model D Wireless" are sold side by side at different prices.
    links = {a.specs.get("link"), b.specs.get("link")}
    if links == {None, "wireless"} and not has_model_code(a) and not link_may_be_missing:
        return 0
    # Details stated by one side only make a pair slightly less certain.
    unsure = len(a.specs.keys() ^ b.specs.keys())
    if a.words == b.words:
        return 100 - unsure
    # Different words are acceptable only if a real model code, such as m711, agrees.
    subset = a.words <= b.words or b.words <= a.words
    if not (has_model_code(a) and subset):
        return 0
    full_a, full_b = (" ".join(sorted(k.strict | k.words)) for k in (a, b))
    score = fuzz.token_sort_ratio(full_a, full_b)
    return score - unsure if score >= _lists()["min_score"] else 0


def same_store_score(a: ModelKey, b: ModelKey) -> float:
    """Like match_score, for two listings of one store: they must state the same details.

    A store that lists both "H120" and "H120-RGB" is selling two products.
    """
    same = a.words == b.words and a.specs == b.specs
    return match_score(a, b) if same else 0


def group_models(listings: pd.DataFrame) -> pd.Series:
    """Give listings of the same model the same number. Missing when a name is unclear.

    A listing joins a group only if it matches every member, so a chain of small differences
    can never connect two different models. A listing that fits two groups equally well, such as
    an "F75" when a store sells both F75 Wired and F75 Wireless, stays on its own.
    """
    groups: list[list[tuple[str, ModelKey]]] = []
    by_brand: dict[tuple[str, str], list[int]] = {}
    numbers: dict[Any, int] = {}
    readable = []
    for row in listings.itertuples():
        if not_new_reason(row.name, row.category, row.condition):
            continue
        key = read_name(row.name, row.category)
        if key is not None:
            readable.append((row, key))
    # The most detailed names go first, so vague ones can be compared with every version.
    readable.sort(key=lambda pair: -len(pair[1].specs))
    for row, key in readable:
        candidates = by_brand.setdefault((key.category, key.brand), [])
        scores = {
            n: min(
                same_store_score(key, member) if store == row.store else match_score(key, member)
                for store, member in groups[n]
            )
            for n in candidates
        }
        best = max(scores, key=scores.get, default=None)
        top = scores.get(best, 0)
        # Each unstated detail costs 1 point, so near-equal scores mean the name is too vague.
        close = sum(score > 0 and score > top - 3 for score in scores.values())
        if top == 0 or (top < 100 and close > 1):
            best = len(groups)
            groups.append([])
            candidates.append(best)
        groups[best].append((row.store, key))
        numbers[row.Index] = best
    return pd.Series(numbers, index=listings.index, dtype="Int64")


def split_rejected(
    numbers: pd.Series, listings: pd.DataFrame, rejected: list[set[str]]
) -> pd.Series:
    """Separate matches that a person marked as wrong, giving each store its own model.

    `rejected` holds the links of each wrong match. The whole group is split, so another colour
    of the same products cannot bring the wrong match back.
    """
    numbers = numbers.copy()
    for links in rejected:
        for model in numbers[listings["url"].isin(links)].dropna().unique():
            members = listings[numbers.eq(model).fillna(False)]
            if len(links & set(members["url"])) < 2:
                continue
            for _, group in list(members.groupby("store"))[1:]:
                numbers[group.index] = numbers.max() + 1
    return numbers


def drop_price_gaps(table: pd.DataFrame, max_ratio: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split the matched table into models to keep and models whose store prices differ too much."""
    prices = table.filter(regex="_price$")
    too_far = prices.max(axis=1) > max_ratio * prices.min(axis=1)
    return table[~too_far].reset_index(drop=True), table[too_far].reset_index(drop=True)


def matched_table(listings: pd.DataFrame, rejected: list[set[str]] | None = None) -> pd.DataFrame:
    """One row per model, with each store's lowest price over its colours and `n_stores`."""
    numbers = split_rejected(group_models(listings), listings, rejected or [])
    data = listings.assign(model_id=numbers).dropna(subset=["model_id", "price"])
    # Lowest price first, so the name and link shown belong to that price.
    data = data.sort_values(["model_id", "store", "price", "name"])
    first = data.groupby(["model_id", "store"]).first()
    wide = first[["price", "name", "url"]].unstack("store")
    wide.columns = [f"{store}_{column}" for column, store in wide.columns]
    models = data.groupby("model_id").agg(
        category=("category", "first"), n_stores=("store", "nunique"), listings=("url", "size")
    )
    names = data.assign(length=data["name"].str.len()).sort_values(["model_id", "length", "name"])
    models.insert(1, "model", names.groupby("model_id")["name"].first())
    # The same model at very different prices is a warning that the match may be wrong.
    prices = first["price"].groupby("model_id")
    models["price_ratio"] = (prices.max() / prices.min()).round(2)
    return models.join(wide).reset_index()


def choose_links(models: pd.DataFrame, links: dict[str, str], limit: int) -> list[str]:
    """Pick product links that match known models, at most `limit`.

    `models` has the columns model_id, category, n_stores and name. `links` maps each link to
    the name written in it. Categories take turns, so each gets a fair share of the pages.
    Models already found in several stores come first. Extra colours use whatever room is left.
    """
    by_brand: dict[tuple[str, str], list[tuple[str, ModelKey]]] = {}
    for link, text in links.items():
        category = guess_category(text)
        key = read_name(text, category) if category else None
        if key:
            by_brand.setdefault((key.category, key.brand), []).append((link, key))

    first_links, extra_links, seen = [], [], set()
    for model in models.sort_values(["n_stores", "model_id"], ascending=[False, True]).itertuples():
        key = read_name(model.name, model.category)
        if key is None:
            continue
        scored = [
            (-score, link)
            for link, other in by_brand.get((key.category, key.brand), [])
            if link not in seen and (score := match_score(key, other, link_may_be_missing=True))
        ]
        for position, (_, link) in enumerate(sorted(scored)):
            seen.add(link)
            chosen = extra_links if position else first_links
            chosen.append((model.category, link))

    def in_turn(chosen: list[tuple[str, str]]) -> list[str]:
        turn: dict[str, int] = {}
        order = []
        for category, link in chosen:
            turn[category] = turn.get(category, 0) + 1
            order.append((turn[category], category, link))
        return [link for *_, link in sorted(order)]

    return (in_turn(first_links) + in_turn(extra_links))[:limit]


def pick_for_checking(table: pd.DataFrame, count: int, seed: int) -> pd.DataFrame:
    """Matches for a person to check: the largest price gaps, then a random spread.

    One in five are the most suspicious pairs. The rest are random, taking categories in turn.
    """
    several = table[table["n_stores"] >= 2]
    suspicious = several.nlargest(count // 5, "price_ratio")
    rest = several.drop(suspicious.index).sample(frac=1, random_state=seed)
    turn = rest.groupby("category").cumcount()
    spread = rest.assign(turn=turn).sort_values(["turn", "category"]).head(count - len(suspicious))
    chosen = pd.concat(
        [suspicious.assign(picked="largest price gap"), spread.assign(picked="random")]
    )
    return chosen.drop(columns="turn").reset_index(drop=True)
