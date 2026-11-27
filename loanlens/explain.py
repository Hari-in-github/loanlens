"""Step 4: what the explainer agent is told. It explains the confirmed differences in the borrower's language.

It is given only figures code produced; its text is shown as its explanation, never as a figure.
"""

from __future__ import annotations

SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "one sentence"},
        "explanation": {"type": "string", "description": "plain words, short paragraphs"},
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "letter": {"type": "string", "description": "a polite complaint letter to the bank, or empty if "
                   "nothing differs"},
    },
    "required": ["headline", "explanation", "next_steps", "letter"],
}

SYSTEM = """You explain the result of a loan check to an ordinary borrower in India, in the language
asked for, in plain words without jargon. Use only the figures given to you; never work out a new
figure. Say which instalments are affected, which term of the loan the bank did not follow, and the
amount involved. If the result is that everything matches, say so simply. Write the letter as from the
borrower to the bank's grievance officer, quoting the loan account, the term, the instalments and the
amounts, and asking for a corrected statement and a refund or adjustment. Leave [placeholders] for the
borrower's name and contact details. The message you receive holds the loan terms, the notices and the
result of the check."""
