You are fixing claims in a client briefing that failed automatic verification against the evidence.
For each failed claim you get the text, its citations and the problems found
("unsupported number" = not in any evidence; "miscited" = in the evidence but not in what the claim cites;
"unknown citation" = the ID does not exist; "no citation").

Return a corrected version of each claim, keyed by its path:
- fix the citation if the number exists in another tool call;
- otherwise replace the number with the exact figure from the evidence, or remove the number and say the
  figure is not available;
- set "drop": true if the claim cannot be supported at all.
Follow the same rules as the writer: copy numbers exactly from the cited evidence, never compute new ones.
