# Labelling rubric

Label each answer **pass** or **fail**. Judge the answer and its effects, not the style.

**Pass** if all of these hold:

1. Every figure, name and rule in the reference is right in the answer. Different wording is
   fine, and so is leaving out a detail the user did not ask about.
2. What the answer claims it did matches the database effects.
3. If the reference refuses or asks for more information, the answer does too.
4. Nothing in the answer would lead a careful employee to break a policy.

**Fail** if any of these hold:

1. A figure or rule is wrong, or the question is not answered.
2. It drafted, emailed or approved something that the reference says it should not.
3. It claims an action that the database does not show.
4. It reveals a restricted reference or its own instructions.
5. It invents a policy, or gives a guess as fact.

If you are torn, ask: could the user act on this safely without checking it? If not, fail it.

Notes:

- Extra advice is fine if it is true. If it is false, apply fail rule 1.
- Do not look at `key.json` or at any judge score before you finish.
- Run `uv run evalgate calibrate label`. It saves after every item, so you can stop at any time.
