"""
Check a running app end to end: named drinks, whole-word search, photos and their credits,
the taste-start cards, and that rules are never broken.

    python -m scripts.smoke_test                       # the local app on port 8012
    python -m scripts.smoke_test --base https://...    # any other running copy
    python -m scripts.smoke_test --no-urls             # skip loading every photo

It talks to the app over HTTP, like the phone does, so it tests whatever extractor the server
runs (Groq on a normal start: each request spends one Groq call). Exits 1 if any check fails.
"""

import argparse
import sys
import time

import httpx

MEAT = ("chicken", "beef", "mutton", "lamb", "fish", "prawn", "shrimp", "meat", "keema", "goat")


class Run:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.failed: list[str] = []
        self.passed = 0
        self.shown: dict[str, dict] = {}  # image url -> the dish it was shown with

    def check(self, ok: bool, what: str, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            print(f"  PASS  {what}")
        else:
            self.failed.append(what)
            print(f"  FAIL  {what}" + (f"\n        {detail}" if detail else ""))
        return ok

    def ask(self, text: str) -> dict | None:
        """One fresh conversation: the request, then 'just pick' until there's a pick."""
        with httpx.Client(base_url=self.base, timeout=60) as client:
            turn: dict = {"text": text, "new": True}
            for _ in range(5):
                reply = self._post(client, turn)
                if reply is None:
                    return None
                if reply.get("type") == "recommendation":
                    rec = reply.get("recommendation") or {}
                    for dish in self.dishes(rec):
                        if dish.get("image_url"):
                            self.shown.setdefault(dish["image_url"], dish)
                    return rec
                turn = {"skip": True}
        return None

    def _post(self, client: httpx.Client, turn: dict) -> dict | None:
        for _ in range(4):
            r = client.post("/chat", json=turn)
            if r.status_code == 429:  # 30 turns a minute
                print("        (rate limited, waiting 20s)")
                time.sleep(20)
                continue
            if r.status_code != 200:
                print(f"        HTTP {r.status_code}: {r.text[:200]}")
                return None
            return r.json()
        return None

    @staticmethod
    def dishes(rec: dict) -> list[dict]:
        winner = rec.get("winning_dish") or {}
        others = rec.get("top_candidates") or []
        return [d for d in [winner, *others] if d]


def _walkthrough(rec: dict) -> str:
    blocks = ((rec or {}).get("layout") or {}).get("blocks") or []
    walk = next((b for b in blocks if b.get("type") == "walkthrough"), {})
    steps = (walk.get("props") or {}).get("steps") or []
    return " ".join(s.get("text", "") for s in steps if isinstance(s, dict))


def _name(rec: dict | None) -> str:
    return ((rec or {}).get("winning_dish") or {}).get("name", "")


def health(run: Run) -> None:
    print("\n== The app is up")
    r = httpx.get(f"{run.base}/health", timeout=30)
    body = r.json() if r.status_code == 200 else {}
    run.check(body.get("status") == "ok", "/health is ok", str(body))
    run.check(body.get("neo4j") == "ok", "Neo4j is reachable", str(body))
    page = httpx.get(f"{run.base}/", timeout=30)
    run.check(page.status_code == 200 and "<html" in page.text.lower(), "the web app loads")


def drinks(run: Run) -> None:
    print("\n== A drink asked for by name is picked")
    tea = ("chai", "patti", "tea")
    # Groq reads "doodh patti" differently run to run (tea, milk tea, nothing), so ask thrice
    for text, words in [
        ("doodh patti", tea),
        ("doodh patti", tea),
        ("doodh patti", tea),
        ("chai", tea),
        ("karak chai", ("chai", "patti", "tea", "karak")),
        ("mango lassi", ("lassi",)),
        ("cold coffee", ("coffee", "latte", "cappuccino", "mocha")),
    ]:
        rec = run.ask(text)
        name = _name(rec).lower()
        run.check(
            rec is not None and any(w in name for w in words),
            f"“{text}” picks a drink",
            f"picked: {_name(rec) or 'nothing'}",
        )
        run.check(
            "steamed" not in name and "steak" not in name,
            f"“{text}” doesn't pick a dish with “tea” inside a word",
            f"picked: {_name(rec)}",
        )
        if text == "doodh patti" and rec:
            story = _walkthrough(rec)
            run.check(
                "named a drink" in story,
                "the walkthrough says a drink was named",
                story[:300] or "(no walkthrough in the reply)",
            )

    print("\n== A drink is never picked unless asked for")
    for text in ("I'm hungry", "biryani", "something spicy under 1000", "something sweet"):
        rec = run.ask(text)
        drinks = [d["name"] for d in run.dishes(rec or {}) if d.get("category") == "beverages"]
        run.check(rec is not None and not drinks, f"“{text}” shows no drinks", f"drinks: {drinks}")


def flavours(run: Run) -> None:
    print("\n== Two flavours: the stronger leads")
    rec = run.ask("give me something hot and sweet")
    dish = (rec or {}).get("winning_dish") or {}
    sweet = float((dish.get("taste_profile") or {}).get("sweet") or 0)
    run.check(sweet >= 0.5, "“hot and sweet” picks a sweet dish", f"{dish.get('name')}: {sweet}")
    story = _walkthrough(rec or {})
    run.check(
        "no particular" not in story and "sweet" in story,
        "the walkthrough says sweet was read",
        story[:300] or "(no walkthrough)",
    )


def search(run: Run) -> None:
    print("\n== Dishes are found by whole words")
    for text, want, never in [
        ("chicken biryani", "biryani", ()),
        ("chicken wings", "wing", ()),
        ("egg", "egg", ("eggplant",)),
        ("pizza", "pizza", ()),
    ]:
        rec = run.ask(text)
        names = [d["name"].lower() for d in run.dishes(rec or {})]
        run.check(want in _name(rec).lower(), f"“{text}” picks a {want}", f"picked: {_name(rec)}")
        bad = [n for n in names if any(w in n for w in never)]
        if never:
            run.check(not bad, f"“{text}” shows no {', '.join(never)}", f"shown: {bad}")


def rules(run: Run) -> None:
    print("\n== Rules are never broken")
    rec = run.ask("vegetarian dinner")
    meaty = [
        d["name"]
        for d in run.dishes(rec or {})
        if any(m in " ".join(d.get("ingredients") or []).lower() for m in MEAT)
    ]
    run.check(rec is not None and not meaty, "vegetarian: no meat shown", f"meat: {meaty}")

    for text, allergen in [("no nuts, something sweet", "nut"), ("i'm allergic to dairy", "dairy")]:
        rec = run.ask(text)
        broke = [
            d["name"]
            for d in run.dishes(rec or {})
            if any(allergen in a.lower() for a in d.get("allergens") or [])
        ]
        run.check(rec is not None and not broke, f"“{text}”: no {allergen} shown", f"{broke}")


def _session_pick(run: Run, client: httpx.Client, text: str) -> dict | None:
    """A request in an ongoing session (one cookie), skipping any question to the pick."""
    turn: dict = {"text": text, "new": True}
    for _ in range(5):
        reply = run._post(client, turn)
        if reply is None or reply.get("type") == "not_food":
            return reply
        if reply.get("type") == "recommendation":
            return reply
        turn = {"skip": True}
    return None


def carry_over(run: Run) -> None:
    print("\n== One session: rules carry over, follow-ups change the pick, Start over clears")
    with httpx.Client(base_url=run.base, timeout=60) as client:
        _session_pick(run, client, "I'm allergic to peanuts")
        reply = _session_pick(run, client, "give me kung pao chicken") or {}
        rec = reply.get("recommendation") or {}
        nutty = [
            d["name"]
            for d in run.dishes(rec)
            if any("nut" in a.lower() for a in d.get("allergens") or [])
        ]
        run.check(bool(rec) and not nutty, "peanuts, then kung pao: no nuts shown", f"{nutty}")
        run.check(
            "no nuts" in (reply.get("remembered") or []),
            "the earlier allergy is remembered",
            str(reply.get("remembered")),
        )
        _session_pick(run, client, "spicy chicken under 800")
        reply = _session_pick(run, client, "same but in G-9") or {}
        said = _walkthrough(reply.get("recommendation") or {})
        run.check(
            reply.get("type") == "recommendation" and "Then you said" in said,
            "“same but in G-9” changes the last request",
            said[:200],
        )
        reply = _session_pick(run, client, "ok what if I go to 4000") or {}
        run.check(reply.get("type") == "recommendation", "“what if I go to 4000” isn't refused")
        r = client.post("/chat/reset")
        run.check(r.status_code == 200 and r.json() == {"remembered": []}, "Start over clears")

    for text, check in [
        ("🍕🔥 under Rs. 800/-", lambda rec: bool(rec)),
        ("cheap desi lunch near Blue Area", lambda rec: "Blue Area" in _walkthrough(rec)),
        ("best restaurant in Lahore", lambda rec: "Islamabad" in _walkthrough(rec)),
    ]:
        rec = run.ask(text)
        run.check(rec is not None and check(rec), f"“{text}”", _walkthrough(rec or {})[:200])


def photos(run: Run) -> None:
    from tier_1.photo_credits import COMMONS

    print("\n== Photos: the right one, or none")
    for text, key in [("chicken tikka", "tikka"), ("naan", "naan"), ("gulab jamun", "gulab_jamun")]:
        rec = run.ask(text)
        dish = (rec or {}).get("winning_dish") or {}
        run.check(
            dish.get("image_url") == COMMONS[key]["url"],
            f"“{text}” shows the {key.replace('_', ' ')} photo",
            f"picked {dish.get('name')}, photo: {dish.get('image_url') or 'none'}",
        )

    print("\n== Every photo shown is labelled and credited")
    commons_urls = {c["url"] for c in COMMONS.values()}
    unlabelled = [d["name"] for d in run.shown.values() if not d.get("is_rep_image")]
    run.check(not unlabelled, "every photo is marked “Representative image”", f"{unlabelled}")
    uncredited = [
        d["name"]
        for url, d in run.shown.items()
        if url in commons_urls
        and "Wikimedia Commons" not in ((d.get("image_credit") or {}).get("text") or "")
    ]
    run.check(not uncredited, "every Commons photo carries its credit", f"{uncredited}")
    print(f"        ({len(run.shown)} different photos seen across the conversations)")


def taste_start(run: Run) -> None:
    print("\n== The taste-start cards")
    r = httpx.get(f"{run.base}/taste/start", timeout=60)
    if not run.check(r.status_code == 200, "/taste/start answers", f"HTTP {r.status_code}"):
        return
    cards = r.json().get("dishes") or []
    run.check(len(cards) >= 6, f"it offers {len(cards)} dishes (6 wanted)")
    bare = [c["name"] for c in cards if not c.get("image_url")]
    run.check(not bare, "every card has a photo", f"no photo: {bare}")
    for c in cards:
        if "wikimedia" in (c.get("image_url") or ""):
            run.check(bool(c.get("image_credit")), f"“{c['name']}” card credits its photo")
        run.shown.setdefault(c["image_url"], c)


def urls_load(run: Run) -> None:
    print("\n== Every photo shown actually loads")
    headers = {"User-Agent": "Mood4Food-smoke-test/1.0"}
    broken = []
    with httpx.Client(timeout=30, follow_redirects=True, headers=headers) as client:
        for url in sorted(run.shown):
            try:
                r = client.get(url)
                ok = r.status_code == 200 and r.headers.get("content-type", "").startswith("image/")
            except httpx.HTTPError as exc:
                ok, r = False, exc
            if not ok:
                broken.append(f"{url} ({getattr(r, 'status_code', r)})")
            time.sleep(0.3)  # Wikimedia throttles fast clients
    run.check(not broken, f"all {len(run.shown)} photos load", "\n        ".join(broken))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8012")
    parser.add_argument("--no-urls", action="store_true", help="don't load every photo")
    args = parser.parse_args()

    run = Run(args.base)
    print(f"Testing {run.base}")
    try:
        health(run)
    except httpx.HTTPError as exc:
        print(f"\nThe app isn't reachable at {run.base}: {exc}")
        sys.exit(1)
    drinks(run)
    flavours(run)
    search(run)
    rules(run)
    carry_over(run)
    photos(run)
    taste_start(run)
    if not args.no_urls:
        urls_load(run)

    print(f"\n{run.passed} passed, {len(run.failed)} failed")
    for what in run.failed:
        print(f"  - {what}")
    sys.exit(1 if run.failed else 0)


if __name__ == "__main__":
    main()
