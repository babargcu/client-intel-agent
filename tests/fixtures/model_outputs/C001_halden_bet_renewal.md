# Halden Bet (C001): renewal briefing

*As of 2026-11-01 | owner Maya Lindgren | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C001_halden_bet_renewal.evidence.json`*

**Halden Bet’s renewal is due in 91 days with a notice deadline on 2026-12-02; the contract auto-renews at €752,000 ARR unless a reduction is agreed. [calc:contract_status#2]**

## Contract and renewal position

- Current contract runs from 2025-02-01 to 2027-01-31 and will auto-renew for the same 24-month term. [calc:contract_status#2]
- Notice must be given by 2026-12-02 (60 days) to avoid auto-renewal. [calc:contract_status#2]
- Annual recurring revenue (ARR) is €752,000. [calc:contract_status#2]
- The renewal opportunity (O-0001) proposes €541,500 ARR, a €210,500 reduction (-28.0%). [opp:O-0001]
- ARR increased by €60,000 at the last renewal (8.7 % uplift). [calc:contract_status#2]

## Usage trends

- LIVE_DATA usage averaged 4,755.7 k API calls per month in the recent window, 59.4 % of the included 8,000 units, and is declining 36.3 % year-over-year. [calc:usage_trend#3]
- ODDS_LIVE usage averaged 1,110.3 k markets per month, 57.8 % of the included 1,920 units, and is declining 40.0 % year-over-year. [calc:usage_trend#3]
- ODDS_PRE utilisation is 85.3 % of the included 1,280 units and stable, with no overage. [calc:usage_trend#3]
- STREAM usage averaged 533.7 streamed hours per month, 55.6 % of the included 960 hours, and is stable. [calc:usage_trend#3]

## Support health

- Eight P1/P2 tickets were logged in the last 180 days, up from three in the prior window. [calc:support_summary#4]
- Average CSAT score fell to 1.5 (out of 5) in the recent window, down from 3.7 previously. [calc:support_summary#4]
- Two high-priority tickets remain open (latency and data-accuracy issues). [calc:support_summary#4]

## Relationship context

- Head of trading reports trialling another in-play odds supplier for two leagues since summer. [note:N-003]
- Procurement is asking for pricing on a reduced in-play scope due to budget pressure. [note:N-003]
- Earlier service call notes a cooler tone, complaints about in-play price delays, and a request for service credits. [note:N-002]
- Quarterly review (2025-11-20) showed overall satisfaction with live data and pre-match odds and interest in more streaming. [note:N-001]

## Growth options

- Match Visualisation Widgets (list price €30,000) have a strong fit (score 5.2) and are used by 40 % of peer Sportsbook accounts. [calc:whitespace#7]
- Integrity Monitoring (list price €25,000) shows possible fit (score 4.2) and similar peer adoption. [calc:whitespace#7]

## Questions to clarify

- How serious is the trial of the alternate in-play odds supplier and could it lead to a full switch? [note:N-003]
- What is the budget ceiling for a reduced in-play scope, and are there specific markets they want to keep or drop? [note:N-003]
- Can we address the latency and data-accuracy tickets quickly enough to improve CSAT before the notice deadline? [calc:support_summary#4] [note:N-002]
- Is there interest in piloting the Match Visualisation Widgets or Integrity Monitoring despite the current usage decline? [calc:whitespace#7]

## Recommended next steps

1. Prepare a renewal proposal with a reduced in-play scope and pricing options before 2026-12-02; owner: Maya Lindgren. [calc:contract_status#2] [note:N-003]
2. Schedule a technical call to review latency and data-accuracy tickets and outline a remediation plan; owner: Solutions Engineer. [calc:support_summary#4] [note:N-002]
3. Offer a pilot of Match Visualisation Widgets at the list price of €30,000 to demonstrate added value; owner: Maya Lindgren. [calc:whitespace#7]
4. Send a summary of CSAT trends and a draft SLA credit proposal to address the low CSAT score; owner: Customer Success Manager. [calc:support_summary#4]
5. Confirm with procurement the exact budget constraints and any required approvals for the reduced ARR scenario; owner: Maya Lindgren. [note:N-003]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#10]

- No data quality issues detected for this client. [calc:data_quality#10]

## Verification

28 claims checked against the evidence; 26 passed first time, 2 fixed by repair, 0 removed, 0 flagged.
