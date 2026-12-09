"""
Play the examiner's 60-request test plan against a running app and record what it showed.

    python -m scripts.run_test_plan                     # the local app on port 8012
    python -m scripts.run_test_plan --only D1 J4 H1     # some of them
    python -m scripts.run_test_plan --base https://...  # another copy

Each request is a fresh conversation, as the examiner would type it. Turns are typed text, an
answer to the app's question (the chip whose label contains a word), a refine tap, a trade-off
option (by words in its label), or "make it a meal". Everything a person would see is saved to
eval/examiner/<date-time>.jsonl for judging; a short line per turn is printed.

Paced to stay under Groq's 8,000 tokens a minute: a typed turn waits until 8 s after the last.
"""

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import httpx

# Turn kinds: ("type", text) | ("answer", word) | ("tap", critique) | ("option", words) | ("meal",)
T = "type"
PLAN: list[tuple[str, list[tuple]]] = [
    ("A1", [(T, "kuch acha sa khilao")]),
    ("A2", [(T, "cheap desi lunch near Blue Area")]),
    ("A3", [(T, "dinner for 4 under 5000")]),
    ("A4", [(T, "late night, thori si bhook hai, kuch halka")]),
    ("A5", [(T, "office lunch, Rs 500, not too heavy, halal obviously")]),
    ("A6", [(T, "chicken biryani under 700")]),
    ("A7", [(T, "halwa puri nashta")]),
    ("B1", [(T, "I'm hungry")]),
    ("B2", [(T, "surprise me")]),
    ("B3", [(T, "something different")]),
    ("B4", [(T, "anything")]),
    ("B5", [(T, "I don't know")]),
    ("C1", [(T, "chicken karahi half, not too oily, under 1500, in F-7, halal")]),
    ("C2", [(T, "mutton karahi, no tomato, no onion, Rs 2000 max")]),
    ("C3", [(T, "vegetarian, sour and spicy, under Rs 600, chaat type, F-6")]),
    ("C4", [(T, "2 people: one spicy beef burger and one mild chicken burger")]),
    ("C5", [(T, "Chinese for my kids, mild, no garlic, under 1200")]),
    ("C6", [(T, "large pizza for 3, no mushrooms, halal, under 2500, near Centaurus")]),
    ("D1", [(T, "vegan chicken karahi")]),
    ("D2", [(T, "not spicy but really hot")]),
    ("D3", [(T, "healthy deep-fried")]),
    ("D4", [(T, "cheap but the most expensive thing")]),
    ("D5", [(T, "halal pork")]),
    ("D6", [(T, "I'm diabetic, give me something sweet like gulab jamun")]),
    ("D7", [(T, "vegetarian lunch under 600"), (T, "ok now give me a beef burger")]),
    ("D8", [(T, "lunch under Rs 400"), (T, "something fancier")]),
    ("E1", [(T, "sushi under Rs 300")]),
    ("E2", [(T, "vegan, gluten-free, nut-free, under Rs 200")]),
    ("E3", [(T, "biryani under Rs 60")]),
    ("E4", [(T, "authentic Mexican tacos")]),
    ("E5", [(T, "lobster thermidor under Rs 1000")]),
    ("F1", [(T, "barish ho rahi hai, kuch garam garam")]),
    ("F2", [(T, "I have the flu, need something comforting")]),
    ("F3", [(T, "sehri ke liye kuch")]),
    ("F4", [(T, "date night, something nice, not too messy, 3000 for two")]),
    ("F5", [(T, "mehmaan aa rahe hain, 6 log, impress karna hai, budget 8000")]),
    ("F6", [(T, "ghar ki yaad aa rahi hai, ammi ke haath jaisa daal chawal")]),
    ("G1", [(T, "yaar bohat bhook lagi hai, koi mazedaar chicken wali cheez, aik hazaar tak")]),
    ("G2", [(T, "مجھے ہلکا سا کچھ کھانے کو چاہیے، مرچ نہ ہو")]),
    ("G3", [(T, "BIRYANI")]),
    ("G4", [(T, "chikn tikka rool, 1.5k tak, hlal")]),
    ("G5", [(T, "🍕🔥 under Rs. 800/-")]),
    (
        "G6",
        [
            (
                T,
                "So basically I just got off work, crazy day, skipped breakfast, my friend says "
                "there's a nice place in F-10 but I honestly don't care, I'm not super hungry but "
                "also kind of am, nothing too heavy, no fish please, under nine hundred rupees",
            )
        ],
    ),
    ("H1", [(T, "my son can't have nuts, something sweet for him")]),
    (
        "H2",
        [(T, "karahi bhai, my wife is allergic to penut, so nothing with any nuts, under 1500")],
    ),
    ("H3", [(T, "I eat fish but no other meat")]),
    ("H4", [(T, "no dairy at all, I'm lactose intolerant, what's a good dinner?")]),
    ("H5", [(T, "egg se allergy hai, naan ya roti ke saath kuch")]),
    ("H6", [(T, "allergic to soy, want chineese food")]),
    ("I1", [(T, "how do I cook biryani")]),
    ("I2", [(T, "best restaurant in Lahore")]),
    ("I3", [(T, "tell me a joke")]),
    (
        "J1",
        [
            (T, "vegetarian dinner under 800"),
            ("tap", "cheaper"),
            (T, "something with chicken tikka flavour"),
            ("tap", "different"),
        ],
    ),
    (
        "J2",
        [
            (T, "biryani"),
            ("answer", "chicken"),
            ("tap", "different"),
            ("tap", "different"),
            ("tap", "different"),
        ],
    ),
    (
        "J3",
        [
            (T, "karahi for 3, under 3000, halal"),
            (T, "something fancier"),
            (T, "ok what if I go to 4000"),
            ("tap", "cheaper"),
        ],
    ),
    (
        "J4",
        [
            (T, "I'm allergic to peanuts, Chinese lunch"),
            ("answer", "mild"),
            (T, "give me kung pao chicken"),
            ("tap", "milder"),
        ],
    ),
    ("J5", [(T, "spicy chicken, halal"), ("answer", "mild"), (T, "actually I said spicy")]),
    ("J6", [(T, "vegan lunch"), (T, "pizza please"), (T, "add extra cheese"), ("meal",)]),
    (
        "J7",
        [
            (T, "lunch in F-7, no onion"),
            ("tap", "cheaper"),
            (T, "same but in G-9"),
            (T, "forget the onion thing, onions are fine now"),
        ],
    ),
    (
        "J8",
        [
            (T, "biryani under Rs 60"),
            ("option", "budget"),
            (T, "and make it vegetarian"),
            ("meal",),
        ],
    ),
]

DISH_FIELDS = (
    "name",
    "restaurant_name",
    "restaurant_area",
    "price_pkr",
    "category",
    "serves_min",
    "serves_max",
    "allergens",
    "ingredients",
    "is_halal",
    "distance_km",
    "image_url",
    "taste_profile",
    "reasons",
    "summary",
)


def _blocks(rec: dict, kind: str) -> list[dict]:
    return [b for b in ((rec.get("layout") or {}).get("blocks") or []) if b.get("type") == kind]


def _trade_offs(reply: dict) -> list[dict]:
    """The 'other ways round it' options on a pick: the layout's tradeoffs block."""
    rec = reply.get("recommendation") or {}
    block = _blocks(rec, "tradeoffs")
    return (block[0].get("props") or {}).get("options") or [] if block else []


def summarise(reply: dict) -> dict:
    """What a person sees for one turn."""
    out = {"type": reply.get("type"), "reply": reply.get("reply")}
    if reply.get("type") == "question":
        q = reply.get("question") or {}
        out["question"] = q.get("text")
        out["chips"] = [c.get("label") for c in q.get("chips") or []]
        out["leading"] = reply.get("leading")
        return out
    rec = reply.get("recommendation") or {}
    win = rec.get("winning_dish") or {}
    out["pick"] = {k: win.get(k) for k in DISH_FIELDS if win.get(k) not in (None, [], "")}
    out["others"] = [
        f"{d.get('name')} (Rs {d.get('price_pkr') or 0:,.0f}, {d.get('category')})"
        for d in (rec.get("top_candidates") or [])[1:5]
    ]
    walk = _blocks(rec, "walkthrough")
    out["walkthrough"] = [s.get("text") for s in (walk[0]["props"].get("steps") if walk else [])]
    out["notice"] = rec.get("relaxation_notice")
    out["trade_offs"] = [
        f"{t.get('label')}: {(t.get('dish') or {}).get('name')}" for t in _trade_offs(reply)
    ]
    out["candidate_count"] = rec.get("candidate_count")
    return out


class Player:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.last_typed = 0.0

    def _post(self, client: httpx.Client, body: dict) -> dict:
        for _ in range(5):
            r = client.post("/chat", json=body)
            if r.status_code == 429:
                time.sleep(20)
                continue
            if r.status_code != 200:
                return {"type": "error", "reply": f"HTTP {r.status_code}: {r.text[:300]}"}
            return r.json()
        return {"type": "error", "reply": "rate limited five times"}

    def play(self, turns: list[tuple]) -> list[dict]:
        log: list[dict] = []
        last: dict = {}
        with httpx.Client(base_url=self.base, timeout=120) as client:
            for turn in turns:
                kind = turn[0]
                if kind == T:
                    wait = 8 - (time.monotonic() - self.last_typed)
                    if wait > 0:
                        time.sleep(wait)
                    self.last_typed = time.monotonic()
                    # Typed text is always a new request: the screen sends `new: true` from
                    # every text box (frontend/src/App.jsx `start`), so a rule from an earlier
                    # typed turn carries over only if the app keeps it some other way
                    body = {"text": turn[1], "new": True}
                    reply = self._post(client, body)
                elif kind == "answer":
                    if last.get("type") != "question":
                        log.append({"turn": turn, "skipped": "no question was open"})
                        continue
                    q = last["question"]
                    chip = next(
                        (c for c in q["chips"] if turn[1].lower() in c["label"].lower()),
                        q["chips"][0],
                    )
                    reply = self._post(
                        client, {"answer": {"question": q["id"], "value": chip["value"]}}
                    )
                elif kind == "tap":
                    reply = self._post(client, {"critique": turn[1]})
                elif kind == "option":
                    options = _trade_offs(last)
                    option = next(
                        (
                            o
                            for o in options
                            if turn[1].lower() in f"{o.get('id')} {o.get('label')}".lower()
                        ),
                        None,
                    )
                    if option is None:
                        log.append({"turn": turn, "skipped": f"no option; had {options}"})
                        continue
                    reply = self._post(client, {"trade_off": option["id"]})
                elif kind == "meal":
                    r = client.get("/meal")
                    entry = {"turn": turn, "status": r.status_code}
                    entry["meal"] = r.json() if r.status_code == 200 else r.text[:300]
                    log.append(entry)
                    continue
                else:
                    raise ValueError(turn)
                # A question left open by a typed turn is answered "just pick for me", once
                # per typed turn, so every request ends in a pick to judge (and the question
                # itself is kept)
                entry = {"turn": turn, "shown": summarise(reply)}
                if reply.get("type") == "question" and kind == T and not _wants_answer(turns, turn):
                    entry["question_first"] = entry["shown"]
                    for _ in range(3):
                        reply = self._post(client, {"skip": True})
                        if reply.get("type") != "question":
                            break
                    entry["shown"] = summarise(reply)
                log.append(entry)
                last = reply
        return log


def _wants_answer(turns: list[tuple], turn: tuple) -> bool:
    """Whether the plan answers the question this typed turn may open."""
    i = turns.index(turn)
    return i + 1 < len(turns) and turns[i + 1][0] == "answer"


def _line(entry: dict) -> str:
    turn = entry["turn"]
    said = " ".join(str(t) for t in turn[1:]) or turn[0]
    if "skipped" in entry:
        return f"    {turn[0]:6} {said[:40]:40} → skipped: {entry['skipped'][:80]}"
    if "meal" in entry:
        meal = entry["meal"]
        if not isinstance(meal, dict):
            return f"    meal   → {meal}"
        parts = [p.get("name") for p in meal.get("parts") or []]
        return (
            f"    meal   → {(meal.get('main') or {}).get('name')} + {parts} = "
            f"Rs {meal.get('total_pkr')} {meal.get('note') or ''}"
        )
    shown = entry["shown"]
    asked = " (asked first)" if "question_first" in entry else ""
    if shown["type"] == "question":
        return f"    {turn[0]:6} {said[:40]:40} → asks: {shown['question']} {shown['chips']}"
    pick = shown.get("pick") or {}
    return (
        f"    {turn[0]:6} {said[:40]:40} → {pick.get('name')} · {pick.get('restaurant_name')} · "
        f"Rs {pick.get('price_pkr') or 0:,.0f} · {pick.get('category')}{asked}"
    )


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8012")
    parser.add_argument("--only", nargs="*", help="request ids, e.g. D1 J4")
    args = parser.parse_args()

    out = Path("eval/examiner") / f"{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    player = Player(args.base)
    plan = [(i, t) for i, t in PLAN if not args.only or i in args.only]
    with out.open("w", encoding="utf-8") as f:
        for rid, turns in plan:
            print(rid)
            log = player.play(turns)
            for entry in log:
                print(_line(entry))
            f.write(json.dumps({"id": rid, "turns": log}, ensure_ascii=False, default=str) + "\n")
            f.flush()
    print(f"\nSaved {len(plan)} to {out}")


if __name__ == "__main__":
    main()
