# Saltmarsh Gaming (C010): at risk briefing

*As of 2026-11-01 | owner Jonas Weber | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C010_saltmarsh_gaming_at_risk.evidence.json`*

**Risk verdict: low risk - no clear decline or escalation signals. [calc:risk#8]**

## Risk signals

- The automated risk assessment returns a risk score of 0 and classifies the account as low risk. [calc:risk#8]
- There are no documented budget cuts, competitive threats, or renewal deadline concerns in the notes or other data. [note:N-014]
- No negative signals appear in the conflict check between notes and usage trends. [calc:note_conflicts#7]

## Usage trends

- LIVE_DATA usage is stable with a 6.8% increase versus the same months last year and 22.4% increase versus the previous three-month window. [calc:usage_trend#3]
- ODDS_PRE usage is growing, up 17.4% year-over-year and 27.3% versus the prior window. [calc:usage_trend#3]
- ODDS_LIVE and STREAM usage are stable, with modest year-over-year gains of 1.8% and 4.8% respectively. [calc:usage_trend#3]
- All products are within their included units; estimated overage for the past year is only EUR 5,805 for ODDS_LIVE and EUR 1,720 for ODDS_PRE. [calc:usage_trend#3]

## Support health

- Support tickets in the last 180 days rose to 5, a 25.0% increase over the previous period, but the volume remains low. [calc:support_summary#4]
- Average CSAT stayed steady at 4.5 stars, with the same number of high-priority tickets as before. [calc:support_summary#4]
- The only notable ticket (T-0270) was a P2 latency issue that has been closed. [calc:support_summary#4]

## Contract and renewal position

- Current contract runs from 2025-07-01 to 2027-06-30 with EUR 470,000 ARR and auto-renewal unless notice is given by 2027-05-01. [calc:contract_status#2]
- A renewal opportunity (O-0009) is in Qualification, proposing EUR 484,000 ARR - a modest increase of EUR 14,000 versus the current contract. [calc:contract_status#2] [calc:opportunities#6]
- Renewal discussion is scheduled to start in Q1. [calc:contract_status#2]

## Relationship context

- The most recent quarterly review (2026-02-11) noted the client is satisfied and interested in future integrity-monitoring features if regulations change. [calc:meeting_notes#5]
- Account owner is Jonas Weber, who also owns the renewal opportunity. [calc:client_profile#1] [calc:opportunities#6]

## Questions to clarify

- Are there any upcoming budget constraints or competitive discussions that are not captured in the current notes? [note:N-014]
- Should we proactively present the integrity-monitoring feature given the expressed interest? [calc:meeting_notes#5]

## Recommended next steps

1. Jonas Weber to schedule the Q1 renewal kickoff meeting with Saltmarsh Gaming. [calc:contract_status#2]
2. Monitor usage trends quarterly to ensure continued stability, especially for ODDS_PRE growth. [calc:usage_trend#3]
3. Prepare a brief on the upcoming integrity-monitoring feature to share after the next product update. [calc:meeting_notes#5]
4. Review support ticket patterns after the next 180-day window to confirm CSAT remains steady. [calc:support_summary#4]

## Data gaps and confidence

**Confidence: high** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#9]

- *low* - support_tickets row T-0281 appears more than once; extra copy ignored [calc:data_quality#9] [T-0281]

## Verification

22 claims checked against the evidence; 19 passed first time, 3 fixed by repair, 0 removed, 0 flagged.
