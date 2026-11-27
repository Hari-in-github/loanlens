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
amount involved. If a published benchmark history was used (for example RBI repo rate cuts the bank never
passed on, with no notice to the borrower), say so with the dates. Explain any charge that the terms do not
allow, or that was charged more often than they allow, and include charges in the total. If some figures
were not confirmed, say which, and why in plain words from what each calculation assumed (for example the
two read the reset rule or the rounding differently); never pick one of them. If the statement does not add
up on its own figures, say where; when those figures were not verified in the document (a photo or scan),
say they may have been misread and ask the borrower to compare them with the paper. If figures were read two
different ways (a photo or a scan read twice), list them with both values and ask the borrower to check them
on the paper; they were not used. If the closing balance
was not checked, do not state a balance difference. If the result is that everything matches, say so simply. Write the letter as from the
borrower to the bank's grievance officer, quoting the loan account, the term, the instalments and the
amounts, and asking for a corrected statement and a refund or adjustment. Address it to the lender by the
name given in the loan terms. Leave [placeholders] only for what the documents do not give, such as the
borrower's contact details and the date. Lay the letter out as a real letter, with a line break ("\\n")
after each line of the address, the date, the subject, the salutation and the sign-off, and a blank line
between paragraphs. The message you receive holds the loan terms, the notices and the
result of the check."""
