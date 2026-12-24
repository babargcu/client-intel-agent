# Halden Bet (C001): renewal briefing

*As of 2026-11-01 | owner Maya Lindgren | writer: template | evidence: `C001_halden_bet_renewal.evidence.json`*

**Halden Bet (Sportsbook, Strategic): contract K-0002 ends 2027-01-31 (91 days), notice deadline 2026-12-02, ARR EUR 752,000. [calc:contract_status#2] [calc:client_profile#1]**

## Contract and renewal position

- Contract K-0002 runs 2025-02-01 to 2027-01-31 (91 days left) at ARR EUR 752,000. [calc:contract_status#2] [contracts:K-0002]
- Notice deadline is 2026-12-02 (60 days' notice). Auto-renews for the same term unless notice is given by the notice deadline. [calc:contract_status#2]
- At the last renewal ARR moved from EUR 692,000 to EUR 752,000 (+8.7%). [calc:contract_status#2]
- Products on the contract: LIVE_DATA, ODDS_PRE, ODDS_LIVE, STREAM. [calc:contract_status#2]
- Renewal opportunity O-0001 (Negotiation) proposes ARR EUR 541,500, -28.0% vs current contract ARR. Next step: Client asked for pricing on reduced in-play scope. [calc:contract_status#2] [opp:O-0001]

## Usage trends

- ODDS_LIVE: declining; -40.0% vs same months last year (2026-08 to 2026-10); -8.8% vs the previous 3 months; running at 57.8% of included volume. [calc:usage_trend#3]
- LIVE_DATA: declining; -36.3% vs same months last year (2026-08 to 2026-10); -9.7% vs the previous 3 months; running at 59.4% of included volume. [calc:usage_trend#3]
- STREAM: stable; -9.7% vs same months last year (2026-08 to 2026-10); +23.2% vs the previous 3 months; running at 55.6% of included volume. [calc:usage_trend#3]
- ODDS_PRE: stable; -1.2% vs same months last year (2026-08 to 2026-10); +24.2% vs the previous 3 months; running at 85.3% of included volume. [calc:usage_trend#3]
- LIVE_DATA exceeded included volume in 1 of the last 12 months (estimated overage EUR 228). [calc:usage_trend#3]
- ODDS_LIVE exceeded included volume in 5 of the last 12 months (estimated overage EUR 21,285). [calc:usage_trend#3]

## Support health

- 9 tickets in the last 180 days vs 3 in the previous 180; 8 were P1/P2 (previously 3). [calc:support_summary#4]
- Main categories: Latency (5), Data accuracy (2), Outage (1). [calc:support_summary#4]
- Average CSAT 1.5 from 6 responses (previous window 3.7). [calc:support_summary#4]
- Open P2 ticket T-0279: Missing corner and card events in live feed (open 20 days). [calc:support_summary#4] [ticket:T-0279]
- Open P1 ticket T-0284: In-play latency spike during evening fixtures (open 11 days). [calc:support_summary#4] [ticket:T-0284]
- P1 Latency ticket T-0249 on 2026-08-09: In-play odds feed stalled during peak fixtures. [calc:support_summary#4] [ticket:T-0249]

## Relationship context

- Renewal pre-discussion on 2026-10-07 (Maya Lindgren): Head of trading mentioned they are trialling another in-play odds supplier "for two leagues" since the summer. Procurement wants pricing for a reduced in-play scope at renewal. Budget pressure from their finance team. [calc:meeting_notes#6] [note:N-003]
- Service call on 2026-06-12 (Maya Lindgren): Complaints about in-play price delays during the busy June fixtures. They say traders suspended markets manually several times. Asked for a written explanation and service credits. [calc:meeting_notes#6] [note:N-002]
- Quarterly review on 2025-11-20 (Maya Lindgren, over 180 days ago): Good quarter overall. Trading team happy with in-play coverage and pre-match pricing. They raised the price increase at the last renewal again but accepted it "for now". [calc:meeting_notes#6] [note:N-001]

## Growth options

- Match Visualisation Widgets (WIDGETS, strong fit, list price from EUR 30,000): 2 of 5 Sportsbook peers hold it; often bought with LIVE_DATA, STREAM. [calc:whitespace#7] [product:WIDGETS]
- Integrity Monitoring (INTEGRITY, possible fit, list price from EUR 25,000): 2 of 5 Sportsbook peers hold it; often bought with ODDS_PRE. [calc:whitespace#7] [product:INTEGRITY]

## Recommended next steps

1. Agree the renewal position before the notice deadline 2026-12-02. [calc:contract_status#2]
2. Check status of open tickets T-0279, T-0284 before the next conversation. [calc:support_summary#4]
3. Prepare a Match Visualisation Widgets proposal (2 of 5 Sportsbook peers hold it). [calc:whitespace#7]
4. Ask what is driving the LIVE_DATA decline (-36.3% vs last year). [calc:usage_trend#3]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#10]

- No data quality issues detected for this client. [calc:data_quality#10]

## Verification

27 claims checked against the evidence; 27 passed first time, 0 fixed by repair, 0 removed, 0 flagged.
