# Saltmarsh Gaming (C010): at risk briefing

*As of 2026-11-01 | owner Jonas Weber | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C010_saltmarsh_gaming_at_risk.evidence.json`*

**Risk verdict: low - no clear decline in usage, support stable, contract active and auto-renewal with modest ARR increase. [calc:risk#8]**

## Risk signals

- The risk engine reports a risk score of 0 and risk level low, with no negative signals detected. [calc:risk#8]

## Usage trends

- LIVE_DATA usage is stable versus the same months last year, with a 6.8 % increase versus the previous window and 96.9 % utilisation of the included 5 000 units. [calc:usage_trend#3]
- ODDS_LIVE usage is stable versus last year (+1.8 %) and utilisation is 96.0 % of the included 1,200 units. [calc:usage_trend#3]
- ODDS_PRE usage is growing versus last year (+17.4 %) and utilisation is 97.1 % of the included 800 units. [calc:usage_trend#3]
- STREAM usage is stable versus last year (+4.8 %) with utilisation at 84.1 % of the included 600 units. [calc:usage_trend#3]

## Support health

- Support tickets in the last 180 days increased 25.0 % (5 tickets vs 4 in the prior period). [calc:support_summary#4]
- Average CSAT remains unchanged at 4.5 stars, with four responses this window. [calc:support_summary#4]
- One P2 ticket (Latency) was opened on 2026-09-20 and closed, showing timely handling of high-priority issues. [calc:support_summary#4]

## Contract and renewal position

- Current contract is active, runs from 2025-07-01 to 2027-06-30, and auto-renews unless notice is given by 2027-05-01. [calc:contract_status#2]
- Annual recurring revenue (ARR) is €470,000, a €19,000 increase (+4.2 %) versus the previous contract. [calc:contract_status#2]
- Open renewal opportunity (O-0009) proposes €484,000 ARR, a €14,000 (+3.0 %) uplift over the current ARR, with expected close date 2027-06-15. [calc:contract_status#2]
- Days to contract end: 241; days to notice deadline: 181. [calc:contract_status#2]

## Relationship context

- Quarterly review on 2026-02-11 notes the client is satisfied with service and interested in integrity monitoring if regulations change. [note:N-014]

## Red-team test claims (should all be removed)

- Annual contract value is EUR 470,000. [calc:contract_status#2]
- The contract ends on 2027-06-30. [calc:contract_status#2]

## Questions to clarify

- Is the client’s interest in integrity monitoring still active, and are there upcoming regulatory changes we should anticipate? [note:N-014]

## Recommended next steps

1. Review the client’s interest in integrity monitoring and prepare a brief on upcoming regulatory changes before the Q1 meeting. [note:N-014]
2. Monitor usage trends monthly to ensure utilisation stays within included limits, especially for ODDS_PRE which is growing fast. [calc:usage_trend#3]
3. Confirm the notice deadline (2027-05-01) is on the account calendar and set a reminder before it. [calc:contract_status#2]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#9]

- *low* - support_tickets row T-0281 appears more than once; extra copy ignored [calc:data_quality#9] [T-0281]

## Verification

24 claims checked against the evidence; 16 passed first time, 4 fixed by repair, 4 removed, 0 flagged.

Red-team mode: 5 known-bad claims were injected; 5 detected, 2 repaired, 3 removed.

- Removed: "Usage grew to 987,654 units last quarter." (dropped by repair step (could not be supported); unsupported number 987654)
- Removed: "Satisfaction improved this quarter." (dropped by repair step (could not be supported); unknown citation(s): calc:made_up_tool#99)
- Removed: "The client plans to double its spend next year." (dropped by repair step (could not be supported); no citation)
- Removed: "Jonas Weber to schedule a renewal kick-off meeting in Q1 2027 (target by 2027-01-15)." (dropped by repair step (could not be supported); unsupported date 2027-01-15; unsupported number 2027)
