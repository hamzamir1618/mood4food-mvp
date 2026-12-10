# Study guide

A plain-language guide to how Mood4Food works, for preparing to explain it to the evaluation panel. Read in order:

1. [1_HOW_A_REQUEST_BECOMES_A_DISH.md](1_HOW_A_REQUEST_BECOMES_A_DISH.md): the journey from your words to one dish.
2. [2_THE_SCORING_MATH.md](2_THE_SCORING_MATH.md): the maths of the scoring, worked by hand with real numbers.
3. [3_THE_OTHER_SMART_PARTS.md](3_THE_OTHER_SMART_PARTS.md): data, meaning search, questions, learning, trade-offs, conversation, explanations, evaluation.
4. [4_FILE_MAP_AND_GLOSSARY.md](4_FILE_MAP_AND_GLOSSARY.md): which file does what, misleading names, glossary.

[GEMINI_INIT_PROMPT.md](GEMINI_INIT_PROMPT.md) is the prompt to start a tutoring session with Gemini in Antigravity.

The code is the source of truth. If anything here disagrees with `tier_2/scoring.py` or the other code, the code is right.

To reproduce the worked example's numbers yourself (needs the local Neo4j running, uses no LLM):

```bash
python study/worked_example.py "something spicy under 1000" '{"spice": 0.9}' 1000
```
