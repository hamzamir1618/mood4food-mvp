"""
What the words say that the extractor's fields can't carry (Phase 3, 2026-09-21).

`GroundedIntent` has nine fields: a budget, allergens, six tastes, halal, vegan, vegetarian
and a category. A word sweep found that everything else a person might say was dropped in
silence: "nut allergy" by the fallback, and "healthy", "keto", "grilled", "for 4 people",
"in F-7", "pescatarian", "no onion", "popular" by both extractors.

Rather than widen the schema (and the prompt) for each one, the words are read here, by rule,
after extraction, so both the Groq extractor and the keyword fallback get the same reading:

  - dislikes and pescatarian become exclusions, which Tier 1 already applies as hard filters;
  - a cooking method narrows the pool (tier_1/symbolic_anchoring.py);
  - an area sets the location for this request (api/pipeline.py);
  - price level and nutrition goals lean the weights (tier_2/scoring.py reads them);
  - what the app genuinely cannot do is *said*, not ignored (`unsupported`).

Everything here only ever adds a constraint the user asked for, and each rule names the words
that trigger it.
"""

import re

from pipeline.ingredients import SPELLING_TO_NAMES, VOCABULARY

# The ways a request says it doesn't want something. One list, shared by everything that reads
# a negation — the foods left out here, the dishes not wanted (tier_1/symbolic_anchoring.py) and
# the flavours not wanted (tier_1/keyword_extractor.py). Each kept its own short list before,
# and a phrase one of them missed didn't just go unread: "doesn't have onions", "nothing with
# onions" and "I hate onions" were read as asking FOR onions, and every dish shown had them.
# The longer phrases come first, so "not a fan of" is read whole. Filler words after the
# negation ("no ANY onions", "not TOO spicy", "skip THE mayo") belong to it.
_NOT = r"n['’]?t"
NEGATION = (
    r"\b(?:"
    r"not\s+a\s+(?:big\s+)?fan\s+of|can" + _NOT + r"\s+stand|cannot\s+stand|"
    r"(?:i'?d\s+)?rather\s+not(?:\s+have)?|anything\s+(?:but|except)|nothing\s+with|"
    r"free\s+of|leave\s+out|hold\s+the|instead\s+of|no\s+more|allergic\s+to|but\s+not|"
    r"(?:do" + _NOT + r"|does" + _NOT + r"|did" + _NOT + r"|wo" + _NOT + r"|can" + _NOT + r"|"
    r"do\s+not|does\s+not|did\s+not|cannot|dont|doesnt|cant)\s+"
    r"(?:want|have|contain|include|like|eat|need|take)|"
    r"no|not|non|never|without|minus|nothing|skip|avoid|hate|dislike|except"
    r")"
    r"(?:\s+(?:any|anything|the|a|an|some|too|very|so|much|more|that|of|with|in|it))*"
)
_NEGATION = NEGATION  # read by wanted_food below
# "No onion", "doesn't have onions", "hold the mayo", "no onion or garlic": the words right after
# the negation, up to a stop word. The scope is deliberately short — the exclusion in
# tier_1/symbolic_anchoring.py runs on through lists, and a long scope excluded whole meals.
# The scope is read ahead rather than consumed, so a second negation inside it is still found:
# "not sweet and doesn't have onions" had stopped at "sweet" and never reached "onions".
# A comma carries the list on only when it ends the way a list does ("no onion, garlic or
# chilli"); otherwise it ends the scope ("no onions, chicken please" still wants the chicken).
_ITEM = r"[\w'-]+"
_DISLIKE = re.compile(
    rf"{NEGATION}\s+(?=((?:{_ITEM}\s*,\s*)+{_ITEM}(?:\s+(?:or|and)\s+{_ITEM})+"
    rf"|{_ITEM}(?:\s+(?:or|and)\s+{_ITEM}){{0,3}}))",
    re.I,
)
# "Onion-free", "dairy free": the same, said the other way round.
_FREE = re.compile(r"\b([a-z]+)[- ]free\b", re.I)
# Flavours a request doesn't want. "Not spicy" rules out what is properly spicy; "not too
# spicy" and "less spicy" only what is very spicy.
_FLAVOURS = {
    "spicy": "spice", "spice": "spice", "chilli": "spice", "chili": "spice", "sweet": "sweet",
    "sugary": "sweet", "sour": "sour", "tangy": "sour", "salty": "salty", "bitter": "bitter",
}  # fmt: skip
_AVOID = re.compile(rf"({NEGATION})\s+({'|'.join(_FLAVOURS)})\b", re.I)
_LESS = re.compile(rf"\b(?:less|milder|not\s+(?:too|very|so))\s+({'|'.join(_FLAVOURS)})\b", re.I)
_MILD = re.compile(r"\bmild\b", re.I)
AVOID_STRONG = 0.4  # a dish this strong in a flavour has it (Tier 1's mood filter uses the same)
AVOID_VERY = 0.7  # ...and this strong is very much of it
_STOP = {
    "too", "much", "very", "more", "less", "a", "an", "the", "any", "some", "please",
    "i", "it", "that", "this", "with", "but", "and", "or", "spicy", "sweet", "sour",
    "salty", "bitter", "hot", "mild", "expensive", "cheap", "heavy", "oily", "fried",
}  # fmt: skip
PESCATARIAN = re.compile(r"\b(pescatarian|pescetarian|no meat but fish|fish but no meat)\b", re.I)
# Land meat, as tier_1/symbolic_anchoring.py's FOOD_GROUPS defines it: fish and prawns stay.
PESCATARIAN_EXCLUDES = "meat"

GRILLED = re.compile(
    r"\b(grilled|grill|bbq|barbecue|barbeque|tandoori|roast(ed)?|smoked|char[- ]?grilled|"
    r"not fried|no(t| ) deep[- ]fried|nothing fried|not oily|less oil)\b",
    re.I,
)
FRIED = re.compile(
    r"\b(fried|deep[- ]fried|crispy|broast(ed)?|tempura|katsu|pakora|nuggets?)\b", re.I
)
NOT_FRIED = re.compile(
    r"\b(not|no|nothing|non)[- ]?(too |very |so )?(deep[- ])?(fried|oily|greasy)\b", re.I
)
# Grilled names in the data: what a dish is called when it is cooked this way.
GRILLED_NAME = re.compile(
    r"\b(grill(ed)?|bbq|barbecue|tandoori|tikka|seekh|sajji|kebab|kabab|shawarma|steak|"
    r"roast(ed)?|smoked|shashlik|boti|skewers?|tawook|taouk|malai boti)\b",
    re.I,
)
# Fried names in the data. Wider than FRIED, which reads the request: "chicken wings" asks for
# wings, not for frying, but a dish called wings is fried.
FRIED_NAME = re.compile(
    r"\b(fried|deep[- ]fried|crispy|broast(ed)?|tempura|katsu|pakora|nuggets?|zinger|strips|"
    r"tenders|wings?|tabaka|fingers|popcorn|fritters?|samosas?|spring rolls?|fries)\b",
    re.I,
)

# An Islamabad sector or a named place, so "something desi in F-7" measures from F-7.
SECTOR = re.compile(r"\b([a-i])[-\s]?(\d{1,2})\b", re.I)
# Worth looking the areas up for: a sector, or a word people use for a place. The lookup is a
# database read, so an ordinary request ("something spicy") never pays for it.
PLACE_WORDS = re.compile(r"\b(area|markaz|sector|town|chowk|road|enclave|near|close to)\b", re.I)


def mentions_a_place(text: str) -> bool:
    said = text or ""
    return bool(SECTOR.search(said) or PLACE_WORDS.search(said))


# "Near me" with no location: the app has no way to know where the user is until they choose.
NEAR_ME = re.compile(r"\b(near(by| me| here)?|close to me|around me|walking distance)\b", re.I)


def asks_for_nearby(text: str) -> bool:
    return bool(NEAR_ME.search(text or ""))


# What the app cannot do. Saying so is the difference between a silent miss and an honest one.
# "Hot" about the weather, not the food: "so hot today" isn't a request for spice.
HOT_WEATHER = re.compile(
    r"\bhot(?=\s+(?:outside|out|weather|days?|nights?|afternoons?|summers?|today|tonight)\b)", re.I
)
UNSUPPORTED = (
    (
        re.compile(
            r"\b(popular|best[- ]?sell(er|ing)|famous|trending|most ordered|top rated)\b", re.I
        ),
        "sort dishes by how popular they are",
    ),
    (
        # "Fast food" is a kind of food, not a request for speed
        re.compile(
            r"\b(quick(ly)?|fast(est)?(?![- ]?food)|in a hurry|asap|ready in|takes? long)\b", re.I
        ),
        "know how long a dish takes to make",
    ),
    (
        re.compile(r"\b(deliver(y|ed)?|takeaway|take[- ]away|home delivery|foodpanda)\b", re.I),
        "check what's available for delivery",
    ),
    (
        re.compile(r"\b(open now|still open|closing|timings?|opening hours)\b", re.I),
        "know a restaurant's opening hours",
    ),
    (
        re.compile(
            r"\b(kid[- ]friendly|for kids|for children|date night|romantic|ambien[ct]e|"
            r"seating|outdoor|rooftop)\b",
            re.I,
        ),
        "judge a restaurant's atmosphere",
    ),
    (
        # Served hot: no data says so, and "hot" alone is read as spice. Served cold is found by
        # name (COLD_ASKED, symbolic_anchoring.SERVED_COLD).
        re.compile(r"\b(piping hot|served hot)\b", re.I),
        "know how a dish is served",
    ),
)
# The food's temperature, not the weather's ("cold outside") or an illness ("I have a cold")
COLD_ASKED = re.compile(
    r"\b(?:cold(?=\s+(?:drinks?|beverages?|coffee|tea|water|shakes?|desserts?|soups?|"
    r"noodles|food|dish|dishes|meals?))|"
    r"(?<!have a )(?<!got a )(?<!caught a )(?<!it's )(?<!it’s )(?<!it is )"
    r"(?<!i'm )(?<!i’m )(?<!i am )(?<!so )(?<!feeling )(?<!feel )(?<!getting )cold"
    r"(?!\s+(?:outside|out|weather|days?|nights?|evenings?|mornings?|winters?|today|tonight))|"
    r"chilled|iced)\b",
    re.I,
)


def wants_cold(text: str) -> bool:
    """The request asks for food served cold ("something cold and spicy", "chilled")."""
    return bool(COLD_ASKED.search(text or ""))


def dislikes(text: str) -> list[str]:
    """Vocabulary ingredients the words ask to leave out ("no onion" -> ["onion"])."""
    found: list[str] = []
    for match in _FREE.finditer(text or ""):
        for name in SPELLING_TO_NAMES.get(match.group(1).lower(), ()):
            if name not in found and VOCABULARY[name].role != "trace":
                found.append(name)
    for match in _DISLIKE.finditer(text or ""):
        for word in re.split(r"[\s,]+(?:or|and)?\s*", match.group(1)):
            word = word.strip(".,!?;:'\" ").lower()
            if not word or word in _STOP:
                break  # the negation's scope ends at anything that isn't a food
            for name in SPELLING_TO_NAMES.get(word, ()):
                if name not in found and VOCABULARY[name].role != "trace":
                    found.append(name)
    return found


def excluded_foods(text: str) -> list[str]:
    """
    Everything the words exclude: dislikes, allergen groups ("doesn't have nuts", "dairy free"),
    and land meat for a pescatarian.
    """
    from pipeline.ingredients import ALLERGEN_TAGS

    out = list(dislikes(text))
    said = text or ""
    groups = [m.group(1).lower() for m in _FREE.finditer(said)]
    for match in _DISLIKE.finditer(said):
        groups += [w.strip(".,!?;:'\" ").lower() for w in re.split(r"[\s,]+", match.group(1))]
    for word in groups:
        tag = (
            word
            if word in ALLERGEN_TAGS
            else word.rstrip("s")
            if word.rstrip("s") in ALLERGEN_TAGS
            else None
        )
        if tag and tag not in out:
            out.append(tag)
    if PESCATARIAN.search(text or "") and PESCATARIAN_EXCLUDES not in out:
        out.append(PESCATARIAN_EXCLUDES)
    return out


# "Not fried or grilled", "neither fried nor grilled", "no bbq or fried": one negation covers
# every cooking method listed after it. Read as "not fried" alone, it asked for grilled.
_COOKED = r"(?:deep[- ])?(?:fried|oily|greasy|grilled|grill|bbq|barbecue|barbeque|tandoori)"
NOT_COOKED = re.compile(
    r"\b(?:not|no|nothing|non|neither|without|avoid)[- ](?:too |very |so |anything )?"
    rf"({_COOKED}(?:\s*(?:,|or|nor|and)\s*{_COOKED})*)\b",
    re.I,
)
_GRILL_WORD = re.compile(r"grill|bbq|barbe[cq]ue|tandoori", re.I)
_FRY_WORD = re.compile(r"fried|oily|greasy", re.I)


def avoided_cooking(text: str) -> set[str]:
    """The cooking methods the words rule out: {"fried"}, {"grilled"} or both."""
    out: set[str] = set()
    for match in NOT_COOKED.finditer(text or ""):
        if _FRY_WORD.search(match.group(1)):
            out.add("fried")
        if _GRILL_WORD.search(match.group(1)):
            out.add("grilled")
    if NOT_FRIED.search(text or ""):
        out.add("fried")
    return out


def cooking_asked(text: str) -> str | None:
    """ "grilled" or "fried" when the words ask for it, else None. Avoiding frying asks for
    grilled, which is what the menus name, unless grilling is ruled out too."""
    avoided = avoided_cooking(text)
    said = NOT_COOKED.sub(" ", text or "")  # what's left is asked for, not ruled out
    if "grilled" not in avoided and (GRILLED.search(said) or "fried" in avoided):
        return "grilled"
    return "fried" if "fried" not in avoided and FRIED.search(said) else None


def avoids_frying(text: str) -> bool:
    return "fried" in avoided_cooking(text)


def area_asked(text: str, areas: list[dict]) -> dict | None:
    """The area the words name, as {lat, lng, label}, matched against the areas on offer."""
    said = (text or "").lower()
    for area in areas:
        name = str(area.get("area") or "")
        if not name:
            continue
        if name.lower() in said:
            return {"lat": area["lat"], "lng": area["lng"], "label": name[:40]}
    for match in SECTOR.finditer(said):  # "f7", "f 7" and "f-7" all mean F-7
        wanted = f"{match.group(1).upper()}-{int(match.group(2))}"
        for area in areas:
            if str(area.get("area") or "").upper() == wanted:
                return {"lat": area["lat"], "lng": area["lng"], "label": wanted}
    return None


# How a dish is cooked is not a food to ask for: the vocabulary lists "fried" as a spelling of
# cooking oil, so "nothing fried" was read as a request for fried food.
METHOD_WORDS = frozenset(
    {"fried", "deep fried", "crispy", "grilled", "roasted", "smoked", "broast", "broasted"}
)


# A food the request asks *for*, when the extractor named no category. Groq returns nothing
# for "something with dairy", so any dish could win it. Checked longest spelling first, so
# "fish crackers" wins over "fish", and never for a food the request excludes.
def wanted_food(text: str, allergen_tags: tuple, food_groups: tuple) -> str | None:
    """The food or allergen group the words ask for ("something with dairy" -> "dairy")."""
    said = (text or "").lower()
    if not said:
        return None
    excluded = set(excluded_foods(said))  # "dairy free" and "no nuts" too, not only dislikes
    named = sorted(
        (
            spelling
            for spelling in (*allergen_tags, *food_groups, *SPELLING_TO_NAMES)
            if spelling not in METHOD_WORDS and re.search(rf"\b{re.escape(spelling)}\b", said)
        ),
        key=len,
        reverse=True,
    )
    for spelling in named:
        if re.search(rf"{_NEGATION}\s+(?:\w+\s+){{0,2}}{re.escape(spelling)}\b", said):
            continue  # "no cheese" asks for the opposite
        if spelling in excluded or set(SPELLING_TO_NAMES.get(spelling, ())) & excluded:
            continue
        return spelling
    return None


def avoided_tastes(text: str) -> dict[str, float]:
    """
    Flavours the words don't want, each with the strength a dish must stay under:
    "not sweet" -> {"sweet": 0.4}; "not too spicy", "less spicy", "mild" -> {"spice": 0.7}.
    """
    said = text or ""
    out: dict[str, float] = {}
    for match in _LESS.finditer(said):
        out[_FLAVOURS[match.group(1).lower()]] = AVOID_VERY
    if _MILD.search(said):
        out.setdefault("spice", AVOID_VERY)
    for match in _AVOID.finditer(said):
        dim = _FLAVOURS[match.group(2).lower()]
        very = re.search(r"\b(?:too|very|so|much)\b", match.group(1), re.I)
        out[dim] = min(out.get(dim, 1.0), AVOID_VERY if very else AVOID_STRONG)
    return out


def unsupported(text: str) -> list[str]:
    """What the request asks for that the app has no data for, in plain phrases."""
    said = text or ""
    return [phrase for pattern, phrase in UNSUPPORTED if pattern.search(said)]


# A rule said earlier in the session (dialogue/memory.py), taken back: "onions are fine now",
# "forget the onion thing", "I can eat nuts", "I'm not vegetarian any more". Only a rule that
# was kept can be dropped, so a stray "the price is fine" drops nothing.
_DROP_FOOD = re.compile(
    r"\bforget\s+(?:about\s+)?(?:the\s+|my\s+)?([a-z]+)"
    r"|\bi\s+can\s+(?:now\s+)?(?:eat|have)\s+([a-z]+)"
    r"|\b([a-z]+)\s+(?:is|are)\s+(?:fine|ok|okay|allowed)\b"
    r"|\b(?:no\s+longer|not)\s+allergic\s+to\s+([a-z]+)",
    re.I,
)
_DROP_DIET = re.compile(
    r"\b(?:not|no\s+longer)\s+(?:a\s+)?(vegan|vegetarian|veggie)\s+any\s*more\b"
    r"|\bno\s+longer\s+(?:a\s+)?(vegan|vegetarian|veggie)\b"
    r"|\b(?:forget|drop)\s+(?:the\s+)?(vegan|vegetarian|veggie)\b",
    re.I,
)


def dropped_rules(text: str) -> dict[str, list[str]]:
    """{"foods": [...], "diets": [...]} the words take back."""
    said = text or ""
    foods = [next(g for g in m.groups() if g).lower() for m in _DROP_FOOD.finditer(said)]
    diets = []
    for m in _DROP_DIET.finditer(said):
        diet = next(g for g in m.groups() if g).lower()
        diets.append("vegetarian" if diet == "veggie" else diet)
    return {"foods": foods, "diets": diets}


def without_drops(text: str) -> str:
    """The words with any rule taken back cut out: "forget the onion thing, something spicy"
    asks for something spicy, not for onions."""
    said = _DROP_DIET.sub(" ", _DROP_FOOD.sub(" ", text or ""))
    said = re.sub(r"\b(?:thing|rule|allergy|now)\b", " ", said, flags=re.I)
    return re.sub(r"[\s,.;!]+", " ", said).strip()


# A cuisine the words name, as the category it is on the menus. Groq reads "cheap desi lunch"
# as the category "lunch", which no dish is, and the desi was lost.
CUISINES = (
    (re.compile(r"\b(desi|pakistani|traditional)\b", re.I), "desi_traditional"),
    (re.compile(r"\b(afghan|kabuli)\b", re.I), "afghan"),
    (re.compile(r"\b(arab(ic)?|middle eastern|lebanese|turkish)\b", re.I), "middle_eastern"),
    (re.compile(r"\b(chinese|asian|thai|japanese|korean)\b", re.I), "chinese_asian"),
    (re.compile(r"\b(continental|italian|western)\b", re.I), "continental_upscale"),
    (re.compile(r"\bfast[- ]?food\b", re.I), "fast_food"),
    (re.compile(r"\b(caf[eé]|bakery)\b", re.I), "cafe_bakery"),
)


def cuisine_named(text: str) -> str | None:
    said = text or ""
    return next((cat for pattern, cat in CUISINES if pattern.search(said)), None)


def cuisines_named(text: str) -> list[str]:
    """Every cuisine the words name, in the order of CUISINES."""
    said = text or ""
    return [cat for pattern, cat in CUISINES if pattern.search(said)]


# Something sweet asked for in words. The menus file every dessert as café food, gulab jamun
# and kheer too, so "desi and sweet" can't be found by category.
SWEET_ASKED = re.compile(r"\b(sweet|sweets|dessert|desserts|mithai|meetha|meethi)\b", re.I)


def wants_sweet(text: str) -> bool:
    return bool(SWEET_ASKED.search(text or "")) and "sweet" not in avoided_tastes(text)


# Two things asked for that pull against each other. Each is said plainly, with the side kept:
# answering only one of them in silence reads as not having listened.
_CHEAP = re.compile(r"\b(cheap(est)?|budget|sast[ai]|affordable)\b", re.I)
_DEAR = re.compile(r"\b(most expensive|expensive|fancy|fanciest|luxur(y|ious)|premium)\b", re.I)
_HEALTHY = re.compile(r"\b(healthy|healthiest|light|low[- ]cal(orie)?)\b", re.I)
_DEEP_FRIED = re.compile(r"\b(deep[- ]?fried|fried|greasy|oily)\b", re.I)
_NOT_SPICY = re.compile(rf"(?:{NEGATION})\s+spicy\b|\bmild\b", re.I)
_HOT = re.compile(r"\bhot\b", re.I)
_DIABETIC = re.compile(r"\b(diabetic|diabetes|sugar (patient|problem))\b", re.I)
_SWEET = re.compile(
    r"\b(sweet|dessert|mithai|gulab jamun|jalebi|cake|halwa|kheer|ice cream|brownie)\b", re.I
)


def opposites(text: str) -> list[dict]:
    """
    [{"id", "said"}]: the pairs that pull apart, each with the sentence that says which side
    was kept. Effects are applied by the caller (api/pipeline.read_request).
    """
    said = text or ""
    out = []
    if _CHEAP.search(said) and _DEAR.search(said):
        out.append(
            {
                "id": "price",
                "said": "You asked for cheap and for expensive. They pull opposite ways, so I "
                "went with cheap.",
            }
        )
    if _HEALTHY.search(said) and _DEEP_FRIED.search(said) and not NOT_FRIED.search(said):
        out.append(
            {
                "id": "fried",
                "said": "Healthy and fried pull against each other, so I kept to fried and "
                "put the healthiest of them first.",
            }
        )
    if _NOT_SPICY.search(said) and _HOT.search(said) and not HOT_WEATHER.search(said):
        out.append(
            {
                "id": "spice",
                "said": "You said not spicy, so I read “hot” as served hot, not as chilli.",
            }
        )
    if _DIABETIC.search(said) and _SWEET.search(said):
        out.append(
            {
                "id": "sugar",
                "said": "I can't judge what's safe for diabetes, and sweets are high in sugar. "
                "Please check with the restaurant or your doctor.",
            }
        )
    return out


# Nothing asked for but a pick: "surprise me", "anything", "whatever you like"
SURPRISE = re.compile(
    r"\b(surprise me|random|anything( is fine| goes)?|whatever|you (choose|pick|decide)|"
    r"dealer'?s choice|kuch bhi)\b",
    re.I,
)


def wants_surprise(text: str) -> bool:
    return bool(SURPRISE.search(text or ""))
