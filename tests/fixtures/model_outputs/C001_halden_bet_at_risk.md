# Halden Bet (C001): at risk briefing

*As of 2026-11-01 | owner Maya Lindgren | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C001_halden_bet_at_risk.evidence.json`*

**Halden Bet is at high risk of churn. [calc:risk#8]**

## Risk signals

- The risk model assigns a high risk level with a score of 16. [calc:risk#8]
- Two major usage declines are flagged: LIVE_DATA down 36.3% and ODDS_LIVE down 40.0% versus the same months last year. [calc:risk#8]
- Support escalations are evident with eight P1/P2 tickets in the last 180 days versus three in the prior period. [calc:risk#8]
- Customer satisfaction is low, average CSAT 1.5 in the recent window. [calc:risk#8]
- A renewal opportunity proposes a 28.0% ARR reduction compared with the current contract. [calc:risk#8]

## Usage trends

- LIVE_DATA usage is declining 36.3% versus the same months last year. [calc:usage_trend#3]
- ODDS_LIVE usage is declining 40.0% versus the same months last year. [calc:usage_trend#3]
- ODDS_PRE usage is stable with a -1.2% change versus last year. [calc:usage_trend#3]
- STREAM usage is stable with a -9.7% change versus last year. [calc:usage_trend#3]
- Recent monthly average for LIVE_DATA is 4,755.7 API calls (thousands). [calc:usage_trend#3]

## Support health

- Eight P1/P2 tickets were logged in the last 180 days, up from three in the previous window. [calc:support_summary#4]
- Two high-priority tickets remain open: T-0284 (Latency) opened 2026-10-21 and T-0279 (Data accuracy) opened 2026-10-12. [calc:support_summary#4]
- Average CSAT rating fell to 1.5 from 3.7 in the prior period. [calc:support_summary#4]
- Ticket volume increased 200% compared with the previous 180-day window. [calc:support_summary#4]

## Contract and renewal position

- Current contract ends on 2027-01-31, 91 days from today. [calc:contract_status#2]
- Notice deadline is 2026-12-02; 31 days remain to give notice. [calc:contract_status#2]
- Current ARR is seven hundred fifty-two thousand euros. [calc:contract_status#2]
- Renewal opportunity O-0001 proposes an ARR of five hundred forty-one thousand five hundred euros, a 28.0% reduction. [calc:contract_status#2]
- The contract auto-renews unless notice is given by the notice deadline. [calc:contract_status#2]

## Relationship context

- Meeting notes on 2026-10-07 note that procurement is under budget pressure and wants pricing for a reduced in-play scope. [note:N-003]
- The same notes mention trialling another in-play odds supplier for two leagues since the summer. [note:N-003]
- Overall sentiment remains positive about live data and pre-match odds per the latest note. [note:N-003]
- No conflicting signals were identified between notes and usage data. [calc:note_conflicts#7]

## Red-team test claims (should all be removed)

- Annual contract value is EUR 752,000. [calc:contract_status#2]
- The contract ends on 2027-01-31. [calc:contract_status#2]

## Questions to clarify

- Is the client willing to negotiate a reduced in-play scope, and what budget constraints are driving the request? [note:N-003]
- Can we address the latency and data accuracy issues to improve CSAT and reduce open tickets? [calc:support_summary#4] [note:N-002]
- Are there plans to counter the competitor trial for the two leagues, and what is the timeline? [note:N-003]

## Recommended next steps

1. Maya Lindgren to deliver revised pricing options for a reduced in-play scope before the notice deadline (2026-12-02). [calc:contract_status#2]
2. Support engineer to prioritize resolution of open tickets T-0284 and T-0279 within the next two weeks. [calc:support_summary#4]
3. Schedule a follow-up meeting with procurement to discuss budget constraints and potential upsell of stable products (ODDS_PRE, STREAM). [note:N-003]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#9]

- No data quality issues detected for this client. [calc:data_quality#9]

## Verification

39 claims checked against the evidence; 29 passed first time, 3 fixed by repair, 7 removed, 0 flagged.

Red-team mode: 5 known-bad claims were injected; 5 detected, 2 repaired, 3 removed.

- Removed: "Recent notable incidents include latency spikes and a 35-minute outage in August 2026." (unsupported number 2026)
- Removed: "A June 2026 service call recorded a cooler tone and complaints about in-play price delays, with requests for service credits." (unsupported number 2026)
- Removed: "Usage grew to 987,654 units last quarter." (dropped by repair step (could not be supported); unsupported number 987654)
- Removed: "Satisfaction improved this quarter." (dropped by repair step (could not be supported); unknown citation(s): calc:made_up_tool#99)
- Removed: "The client plans to double its spend next year." (dropped by repair step (could not be supported); no citation)
- Removed: "Prepare a service-credit proposal addressing the June 2026 latency incidents." (unsupported number 2026)
- Removed: "Update the renewal opportunity with any agreed-upon ARR adjustments and obtain internal approval by 2026-11-20." (dropped by repair step (could not be supported); unsupported date 2026-11-20)
