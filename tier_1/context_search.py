"""
Searching by meaning: the part of a request no rule reads.

"Something spicy under 1000" is read in full by rules: a flavour and a limit. "Something for a
rainy evening" is not, and matching its words against menus finds nothing. Those are the requests
this module serves. It works out what is left of a request once every rule has read its part
(`context_words`), turns the request into text fit for an embedding model (`meaning`), and keeps
the safe dishes whose descriptions are closest to it (`nearest`).

Three things it must never do:
  - decide what is safe. It only ever narrows dishes Tier 1 has already let through;
  - search for what the request refuses. An embedding can't read "no": "no onion" sits next to
    Onion Rings. So refused things are cut out of the text first, and Tier 1 excludes them;
  - act on a request the rules read in full. There the search has nothing to add but noise.

The dish vectors and the model are in tier_2/semantic_index.py.
"""

import functools
import logging
import re

from pipeline.ingredients import ALLERGEN_TAGS, SPELLING_TO_NAMES
from tier_1 import query_words

log = logging.getLogger(__name__)

KEEP = 100  # dishes kept by meaning: room for refinements, few enough that meaning decides

# Roman Urdu, as the English the model was trained on. Phrases come before their own words.
ROMAN_URDU = {
    "halka phulka": "light",
    "halki phulki": "light",
    "pet bhar": "filling",
    "tabiyat kharab": "sick, warm comforting soup",
    "gala kharab": "sore throat, warm comforting soup",
    "ghar walay": "family sharing",
    "ghar wale": "family sharing",
    "halka": "light",
    "halki": "light",
    "garam": "warm",
    "thanda": "cool refreshing",
    "thandi": "cool refreshing",
    "teekha": "spicy",
    "teekhi": "spicy",
    "chatpata": "spicy tangy",
    "chatpati": "spicy tangy",
    "mirch": "spicy",
    "mirchi": "spicy",
    "meetha": "sweet dessert",
    "meethi": "sweet dessert",
    "khatta": "tangy sour",
    "khatti": "tangy sour",
    "namkeen": "salty savoury",
    "nashta": "breakfast",
    "sardi": "cold weather, warm comforting",
    "thand": "cold weather, warm comforting",
    "garmi": "hot weather, cool refreshing",
    "barish": "rainy weather, warm comforting",
    "baarish": "rainy weather, warm comforting",
    "dost": "friends sharing",
    "doston": "friends sharing",
    "mehman": "guests sharing",
    "bemar": "sick, warm comforting soup",
    "bimar": "sick, warm comforting soup",
    "beemar": "sick, warm comforting soup",
    "zukam": "a cold, warm comforting soup",
    "udaas": "sad, comfort food",
    "udas": "sad, comfort food",
    "thaka": "tired, comfort food",
    "thaki": "tired, comfort food",
    "gosht": "meat",
    "murgh": "chicken",
    "murghi": "chicken",
    "machli": "fish",
    "sabzi": "vegetables",
    "chawal": "rice",
    "anda": "egg",
}
# Said with a "not", but not refusing a food: cutting "feeling" out of "not feeling well" would
# leave "well".
UNWELL = re.compile(
    r"\b(?:not\s+(?:feeling\s+)?(?:too\s+|very\s+|so\s+)?well|(?:do|does)n['’]?t\s+feel\s+(?:well|good)|"
    r"not\s+feeling\s+(?:good|great|my\s+best))\b",
    re.I,
)
ALLERGY = re.compile(r"\b[a-z]+\s+(?:allergy|allergies|intoleran(?:t|ce))\b", re.I)
WORD = re.compile(r"[a-zà-ÿ]+(?:['’][a-z]+)?", re.I)
# A comma carries a refusal on only when the list ends the way lists do ("no onion, garlic or
# chilli"), as the exclusions in tier_1/query_words.py read it.
LIST_ENDS = re.compile(r"(?:[\w'-]+\s*,\s*)*[\w'-]+\s+(?:or|and)\s+[\w'-]+", re.I)

# Words that say nothing to search for: grammar, and the ways of asking for food at all.
PLAIN = frozenset(
    """
    a an the and or but with for from of in on at to is it its it's this that there here i i'm i'd
    i've im me my mine we we're us our you your he she they them be been am are was were will would
    should could can may might do does did doing done have has had having get got getting give go
    going gonna make take let lets let's what what's which who how why when where if so as about
    just only really very too quite bit little lot some any every all more most much many today
    tonight now please thanks thank want wants wanted need needs like likes love feel feels feeling
    think know find show tell looking look craving crave mood fancy something anything whatever
    someone thing things stuff kind sort type eat eating food foods dish dishes meal meals order
    ordering recommend suggest recommendation suggestion pick choose decide surprise hungry hunger
    starving good nice great best tasty delicious yummy new kuch khana khaana chahiye hai mujhe acha
    achha ka ki ke ko se mein aur ya one two three four five six eight ten person people persons
    restaurant restaurants place menu rs rupees pkr price budget under below around within upto up
    than less per each serving can't don't won't isn't cannot mujhe lagi laga hai hoon bhook bhookh
    bhooka bhooki
    """.split()
)


@functools.cache
def _rule_words() -> frozenset[str]:
    """Every word some rule reads: foods, dishes, cuisines, flavours, cooking, diets."""
    from tier_1.asks import CUISINE_WORDS, TASTE_WORDS
    from tier_1.symbolic_anchoring import CATEGORIES, DISH_NAMES, FOOD_GROUPS

    phrases = [
        *SPELLING_TO_NAMES,
        *ALLERGEN_TAGS,
        *FOOD_GROUPS,
        *(s for spellings in DISH_NAMES.values() for s in spellings),
        *(c.replace("_", " ") for c in CATEGORIES),
        *CUISINE_WORDS.values(),
        *TASTE_WORDS.values(),
        *query_words._FLAVOURS,
        *query_words.METHOD_WORDS,
        "vegan vegetarian veg halal pescatarian dessert pakistani thai japanese turkish arabic",
        "italian breakfast brunch lunch dinner supper snack allergic allergy hot mild savory",
        "protein",
    ]
    return frozenset(w for p in phrases for w in WORD.findall(p.lower()))


def _patterns() -> tuple[re.Pattern, ...]:
    """What the other rules read by pattern rather than by word."""
    from dialogue.questions import PARTY_SAID
    from tier_2 import scoring

    return (
        scoring.CHEAP_WORDS,
        scoring.PRICEY_WORDS,
        scoring.HEALTH_WORDS,
        scoring.FILLING_WORDS,
        *(pattern for pattern, _ in scoring.GOAL_WORDS),
        *(pattern for pattern, _ in query_words.UNSUPPORTED),
        query_words.GRILLED,
        query_words.FRIED,
        query_words.NEAR_ME,
        query_words.SECTOR,
        query_words.PLACE_WORDS,
        PARTY_SAID,
    )


def _food_length(words: list[str]) -> int:
    """How many of the leading words are one food ("green beans": 2), or 0."""
    for n in (3, 2, 1):
        phrase = " ".join(words[:n])
        if len(words) >= n and (
            phrase in SPELLING_TO_NAMES
            or phrase in ALLERGEN_TAGS
            or phrase in query_words._FLAVOURS
            or phrase in _rule_words()
        ):
            return n
    return 0


def without_refusals(text: str) -> str:
    """The request with everything it refuses cut out, and the refusal with it."""
    said = UNWELL.sub("feeling sick", text or "")
    said = ALLERGY.sub(" ", query_words._FREE.sub(" ", said))
    negation = re.compile(query_words.NEGATION + r"\b", re.I)
    out, at = [], 0
    while match := negation.search(said, at):
        out.append(said[at : match.start()])
        at = match.end()
        first = True
        while True:
            rest = re.match(r"(\s*,\s*|\s+(?:or|and)\s+|\s+)", said[at:]) if said[at:] else None
            if not rest:
                break
            tail = said[at + rest.end() :]
            # The words up to the end of the clause: a food's own words never cross a comma.
            words = [w.lower() for w in WORD.findall(re.split(r"[,.;!?]", tail)[0])]
            if not words:
                break
            length = _food_length(words)
            if "," in rest.group(1) and (first or not LIST_ENDS.match(tail)):
                break  # "no, something warm"; "no onions, chicken please" still wants chicken
            if first:
                length = length or 1  # the word refused, whether or not it's a known food
            elif not length or rest.group(1).strip() == "":
                break  # the list is over: what follows is wanted
            ends = list(re.finditer(WORD, tail))
            at += rest.end() + ends[length - 1].end()
            first = False
        out.append(" ")
    out.append(said[at:])
    return re.sub(r"\s+", " ", "".join(out)).strip(" ,.;!?")


def translated(text: str) -> str:
    """Roman Urdu words put into English, in place."""
    said = text or ""
    for urdu in sorted(ROMAN_URDU, key=len, reverse=True):
        said = re.sub(rf"\b{urdu}\b", ROMAN_URDU[urdu], said, flags=re.I)
    return said


def context_words(text: str) -> list[str]:
    """
    The words of a request that no rule reads: "rainy evening" in "chicken for a rainy evening".
    Empty when the rules read all of it, which is when there is nothing to search by meaning.
    """
    said = without_refusals(text)
    urdu = [u for u in ROMAN_URDU if re.search(rf"\b{u}\b", said, re.I)]
    for pattern in _patterns():
        said = pattern.sub(" ", said)
    from tier_1 import places

    # A place is read as a place (api/pipeline.read_request): "blue" in Blue Area isn't a meaning
    rules = _rule_words() | places.all_words()
    left = [
        w
        for w in (m.lower() for m in WORD.findall(said))
        if len(w) > 2 and w not in PLAIN and w not in rules and w.rstrip("s") not in rules
    ]
    if query_words.HOT_WEATHER.search(without_refusals(text)):
        left.append("hot")
    # Roman Urdu the rules don't know is still context, even a word the ingredient list shares.
    for phrase in urdu:
        left += [w for w in phrase.split() if w not in left]
    return left


def meaning(text: str) -> str:
    """The request as the embedding model should read it, or "" when there's nothing to search."""
    if not context_words(text):
        return ""
    return translated(without_refusals(text))


def nearest(candidates: list[dict], text: str) -> tuple[list[dict], dict | None]:
    """
    The KEEP candidates closest in meaning to the request, and what to tell the walkthrough; or
    all of them and None, when the request leaves nothing to search, too few are left to narrow,
    nothing is close, or the model can't be reached. A dish Tier 1 found close to the request by
    its own rules ("closeness") is never dropped.
    """
    from tier_2.semantic_index import score_query_candidates

    query = meaning(text)
    if not query or len(candidates) <= KEEP:
        return candidates, None
    scores = score_query_candidates(query, candidates)
    if not scores:
        return candidates, None
    ranked = sorted(candidates, key=lambda c: -scores.get(str(c.get("dish_id")), -1.0))
    kept = ranked[:KEEP] + [c for c in ranked[KEEP:] if (c.get("closeness") or 0) > 0]
    asked = " ".join(dict.fromkeys(context_words(text)))
    log.info("by meaning (%r): %d of %d candidates kept", asked, len(kept), len(candidates))
    return kept, {"step": "meaning", "asked": asked, "count": len(kept)}
