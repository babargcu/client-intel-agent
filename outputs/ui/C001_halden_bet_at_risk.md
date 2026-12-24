# Halden Bet (C001): at risk briefing

*As of 2026-11-01 | owner Maya Lindgren | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C001_halden_bet_at_risk.evidence.json`*

**Halden Bet is at high risk of churn. [calc:risk#8]**

## Risk signals

- The risk model assigns a high risk level (score 16) driven by multiple strong signals. [calc:risk#8]
- Both LIVE_DATA and ODDS_LIVE usage are declining sharply (-36.3% and -40.0% versus the same months last year). [calc:usage_trend#3]
- Support escalations have risen: 8 P1/P2 tickets in the last 180 days versus 3 in the prior window. [calc:support_summary#4]
- Customer satisfaction is low, with an average CSAT of 1.5 in the recent window. [calc:support_summary#4]
- The renewal opportunity proposes a 28.0% reduction in ARR compared with the current contract. [opp:O-0001]

## Usage trends

- LIVE_DATA usage average this quarter is 4,755.7 API calls (thousands) with 59.4% utilisation of the included 8,000 units. [calc:usage_trend#3]
- ODDS_LIVE usage average this quarter is 1,110.3 markets priced (thousands) with 57.8% utilisation of the included 1,920 units. [calc:usage_trend#3]
- ODDS_PRE usage remains stable with 1,092.0 markets priced (thousands) and 85.3% utilisation of the included 1,280 units. [calc:usage_trend#3]
- STREAM usage is stable at 533.7 streamed hours with 55.6% utilisation of the included 960 hours. [calc:usage_trend#3]

## Support health

- Two high-priority tickets are still open (one P1 latency issue opened 2026-10-21, one P2 data accuracy issue opened 2026-10-12). [calc:support_summary#4]
- Total tickets in the last 180 days increased 200% (9 tickets vs 3 in the previous period). [calc:support_summary#4]
- Average CSAT dropped from 3.7 to 1.5, indicating dissatisfaction. [calc:support_summary#4]

## Contract and renewal position

- Current contract runs from 2025-02-01 to 2027-01-31, ending in 91 days. [calc:contract_status#2]
- Notice deadline is 2026-12-02 (31 days away); no notice has been given yet. [calc:contract_status#2]
- The contract auto-renews unless notice is given by the deadline. [calc:contract_status#2]

## Relationship context

- Meeting notes (2026-10-07) show the trading head is trialling another in-play odds supplier for two leagues. [note:N-003]
- Procurement expressed budget pressure and asked for pricing on a reduced in-play scope. [note:N-003]
- Earlier service call (2026-06-12) recorded a cooler tone, complaints about latency spikes, and a request for service credits. [note:N-002]
- Quarterly review (2025-11-20) was positive overall, but noted price increase concerns. [note:N-001]

## Questions to clarify

- How serious is the budget pressure and is a reduced in-play scope acceptable to the business? [note:N-003]
- What is the status of the trial with the competing in-play odds supplier, and could it replace our ODDS_LIVE product? [note:N-003]
- Is the client willing to accept a lower ARR or do we need to propose added value to maintain current pricing? [opp:O-0001]

## Recommended next steps

1. Maya to prepare detailed renewal options (including reduced in-play scope and pricing) before the notice deadline of 2026-12-02. [note:N-003] [calc:contract_status#2]
2. Escalate the two open P1/P2 tickets to the engineering team for rapid resolution and communicate updates to the client. [calc:support_summary#4]
3. Schedule a follow-up call with the head of trading to discuss the trial supplier and potential impact on ODDS_LIVE usage. [note:N-003]
4. Present a usage-trend analysis to the client, highlighting the declines and proposing usage-based incentives. [calc:usage_trend#3]
5. Review CSAT feedback to identify quick wins for improving support experience before renewal negotiations. [calc:support_summary#4]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#9]

- No data quality issues detected for this client. [calc:data_quality#9]

## Verification

29 claims checked against the evidence; 28 passed first time, 0 fixed by repair, 1 removed, 0 flagged.

- Removed: "Renewal opportunity O-0001 is in Negotiation with a proposed ARR of 541,500 EUR, a 28.0% reduction versus the current ARR of 752,000 EUR." (misattributed number 752000 (not a figure for O-0001))
