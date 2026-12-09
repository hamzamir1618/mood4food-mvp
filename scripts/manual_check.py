"""
A guided, by-hand check of the app: what to type, what you should see, and your verdict.

    python -m scripts.manual_check                  # the local app on port 8012
    python -m scripts.manual_check --base http://192.168.10.9:8012
    python -m scripts.manual_check --only drinks    # one section (see SECTIONS)

For each check it prints the steps and what you should see, then asks:
    y = looks right   n = wrong (you'll be asked what you saw)   s = skip   q = stop here
Your answers go to data_review/manual_checks/<date-time>.md (git-ignored), and it prints a
summary at the end. Use it on the phone too: open the address it prints on the same Wi-Fi.

It also asks the app itself for each request (--peek, on by default) and prints what the
server picked, so you can tell a display problem from a picking problem. Each peek spends
one Groq call; turn it off with --no-peek.
"""

import argparse
import datetime as dt
import socket
import sys
from pathlib import Path

import httpx

# (section, title, what to do, what you should see, the request to peek at, or None)
CHECKS = [
    # -- Setup
    (
        "setup",
        "The app opens",
        "Open the address above in a browser (and on the phone, on the same Wi-Fi).",
        "The home screen loads with the request box. No error banner.",
        None,
    ),
    # -- Drinks
    (
        "drinks",
        "Doodh patti picks tea",
        "Type: doodh patti",
        "The pick is a tea (Doodh Patti, Karak Chai or similar), with the chai photo. "
        "Never Steamed Rice, a steak or a burrito.",
        "doodh patti",
    ),
    (
        "drinks",
        "The walkthrough says a drink was named",
        "On that same pick, open “From your words to this dish”.",
        "A line like “You named a drink, so I looked at the drinks too: N dishes and drinks "
        "match …”. The numbers are small (tens, not hundreds).",
        None,
    ),
    (
        "drinks",
        "Doodh patti again (the reader varies)",
        "Start a new request and type doodh patti two more times.",
        "A tea every time. If any try gives a non-drink, note what it picked.",
        "doodh patti",
    ),
    (
        "drinks",
        "Chai, lassi, coffee",
        "Type each as a new request: chai / mango lassi / cold coffee",
        "Each picks that drink (a chai, a lassi, a coffee drink).",
        "mango lassi",
    ),
    (
        "drinks",
        "No drinks unless asked",
        "Type: something sweet — then: I'm hungry",
        "Neither pick nor the other options is a drink (no shakes, juices, teas).",
        "something sweet",
    ),
    (
        "drinks",
        "Saying no to tea",
        "Type: biryani, no chai",
        "A biryani. No tea or chai anywhere in the options.",
        "biryani, no chai",
    ),
    # -- Search
    (
        "search",
        "Whole words, not pieces",
        "Type: egg",
        "Egg dishes. No eggplant / baingan dishes picked for “egg”.",
        "egg",
    ),
    ("search", "Plurals", "Type: chicken wings", "Wings come out on top.", "chicken wings"),
    (
        "search",
        "A dish by name",
        "Type: chicken biryani under 1000",
        "A biryani at Rs 1,000 or less.",
        "chicken biryani under 1000",
    ),
    # -- Photos
    (
        "photos",
        "Right photo or none",
        "Type: chicken tikka — then: gulab jamun — then: naan",
        "Tikka shows the tikka photo, gulab jamun the gulab jamun photo, a nan/naan the naan "
        "photo. A photo that shows a different food is a fail.",
        "naan",
    ),
    (
        "photos",
        "No photo is fine",
        "Type: something healthy — and look through the other options.",
        "Some dishes may have no photo at all. That's intended: none rather than a wrong one. "
        "Fail only if a photo shows the wrong food.",
        None,
    ),
    (
        "photos",
        "Every photo is labelled",
        "Look under any photo on the pick.",
        "It says “Representative image”.",
        None,
    ),
    (
        "photos",
        "Commons photos carry their credit",
        "On the chicken tikka (or chai) pick, look under the photo, then tap the credit.",
        "“Photo: <author>, <licence>, via Wikimedia Commons”. Tapping opens the photo's "
        "Wikimedia file page in a new tab.",
        None,
    ),
    (
        "photos",
        "Credit on the order screen",
        "From a pick with a Commons photo, go on to the order/done screen.",
        "The photo there is labelled and credited too.",
        None,
    ),
    (
        "photos",
        "Photos load on the phone",
        "Scroll a few picks on the phone.",
        "No broken-image icons, no grey boxes where a photo should be.",
        None,
    ),
    # -- Taste start
    (
        "taste",
        "Taste-start cards all have photos",
        "Open the taste start (sign out or use a private window if it doesn't appear).",
        "Six dishes, each with a photo that matches its name. Commons photos show their "
        "credit as plain text.",
        None,
    ),
    (
        "taste",
        "Taste start finishes",
        "Tap at least the minimum number of dishes and continue.",
        "It says back what it learned about your taste, then goes on to the request box.",
        None,
    ),
    # -- Rules
    (
        "rules",
        "Vegetarian",
        "Type: vegetarian dinner",
        "No meat, chicken or fish in the pick or the options.",
        "vegetarian dinner",
    ),
    (
        "rules",
        "Allergies",
        "Type: no nuts, something sweet — then: I'm allergic to dairy",
        "The allergens on every option leave out nuts / dairy. The walkthrough says "
        "“Your rules leave N of the … dishes”.",
        "no nuts, something sweet",
    ),
    # -- Conversation
    (
        "conversation",
        "Refining",
        "Type: spicy chicken karahi — then tap Cheaper, then Milder.",
        "Each tap changes the pick in that direction (lower price, then less spicy).",
        "spicy chicken karahi",
    ),
    (
        "conversation",
        "Questions",
        "Type: I'm hungry",
        "It may ask a question with chips; answering or “just pick” leads to a pick.",
        None,
    ),
]

SECTIONS = sorted({c[0] for c in CHECKS}, key=[c[0] for c in CHECKS].index)


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _peek(base: str, text: str) -> str:
    """What the server picks for `text`, in one line."""
    try:
        with httpx.Client(base_url=base, timeout=60) as client:
            turn: dict = {"text": text, "new": True}
            for _ in range(5):
                r = client.post("/chat", json=turn)
                if r.status_code != 200:
                    return f"HTTP {r.status_code}"
                reply = r.json()
                if reply.get("type") == "recommendation":
                    dish = reply["recommendation"].get("winning_dish") or {}
                    photo = "photo" if dish.get("image_url") else "no photo"
                    if dish.get("image_credit"):
                        photo += ", credited"
                    price = dish.get("price_pkr") or 0
                    return (
                        f"{dish.get('name')} — {dish.get('restaurant_name')}, Rs {price:,.0f}, "
                        f"{dish.get('category')}, {photo}"
                    )
                turn = {"skip": True}
    except httpx.HTTPError as exc:
        return f"couldn't ask: {exc}"
    return "no pick after 5 turns"


def _ask(prompt: str) -> str:
    while True:
        answer = input(prompt).strip().lower()
        if answer in ("y", "n", "s", "q"):
            return answer
        print("  y = looks right, n = wrong, s = skip, q = stop")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8012")
    parser.add_argument("--only", choices=SECTIONS, help="run one section")
    parser.add_argument("--no-peek", action="store_true", help="don't ask the server")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    port = base.rsplit(":", 1)[-1] if base.count(":") == 2 else "8012"
    print(f"\nOn this computer: {base}")
    if "127.0.0.1" in base or "localhost" in base:
        print(f"On the phone (same Wi-Fi): http://{_lan_ip()}:{port}")
    try:
        health = httpx.get(f"{base}/health", timeout=15).json()
        print(f"App health: {health}")
    except (httpx.HTTPError, ValueError) as exc:
        print(f"The app isn't answering at {base} ({exc}). Start it first.")
        sys.exit(1)

    checks = [c for c in CHECKS if not args.only or c[0] == args.only]
    results: list[tuple[str, str, str, str, str]] = []  # section, title, verdict, note, peek
    for i, (section, title, do, see, peek_text) in enumerate(checks, 1):
        print(f"\n[{i}/{len(checks)}] {section.upper()} · {title}")
        print(f"  Do:        {do}")
        print(f"  Expect:    {see}")
        server = ""
        if peek_text and not args.no_peek:
            server = _peek(base, peek_text)
            print(f"  Server picks for “{peek_text}”: {server}")
        verdict = _ask("  Right? [y/n/s/q] ")
        if verdict == "q":
            break
        note = input("  What did you see? ").strip() if verdict == "n" else ""
        if verdict == "y":
            note = input("  Note (Enter to skip): ").strip()
        results.append(
            (section, title, {"y": "PASS", "n": "FAIL", "s": "skip"}[verdict], note, server)
        )

    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    out = Path("data_review/manual_checks") / f"{stamp}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Manual check, {stamp.replace('_', ' ')}",
        "",
        f"App: {base}",
        "",
        "| Section | Check | Verdict | Note | Server picked |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {s} | {t} | {v} | {n.replace('|', '/')} | {p.replace('|', '/')} |"
        for s, t, v, n, p in results
    ]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    counts = {v: sum(r[2] == v for r in results) for v in ("PASS", "FAIL", "skip")}
    print(f"\n{counts['PASS']} pass, {counts['FAIL']} fail, {counts['skip']} skipped")
    for s, t, v, n, _ in results:
        if v == "FAIL":
            print(f"  FAIL  {t}: {n}")
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
