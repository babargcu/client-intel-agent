# Marrowfield Sports Network (C005): at risk briefing

*As of 2026-11-01 | owner Grace Okafor | writer: llm (groq:openai/gpt-oss-120b) | evidence: `C005_marrowfield_sports_network_at_risk.evidence.json`*

**Marrowfield Sports Network is currently low risk; the contract will auto-renew in 29 days with no major usage declines or support issues. [calc:risk#8] [calc:contract_status#2]**

## Risk signals

- Risk score is 1 and risk level is low according to the risk assessment tool. [calc:risk#8]
- The only risk signal is the upcoming renewal deadline in 29 days. [calc:contract_status#2]
- No ARR reduction was proposed; ARR increased by fifteen thousand euros at the last renewal. [calc:contract_status#2]

## Usage trends

- LIVE_DATA usage is stable with a 6.8 % increase versus the same months last year. [calc:usage_trend#3]
- STATS_ARCHIVE usage is stable with a 5.9 % decline versus the same months last year. [calc:usage_trend#3]
- STREAM usage is stable with a 3.9 % increase versus the same months last year. [calc:usage_trend#3]
- WIDGETS usage is stable with a 5.5 % increase versus the same months last year, but two months over the included units generated an estimated overage of five hundred ten euros. [calc:usage_trend#3]

## Support health

- Support tickets fell from six in the prior 180-day window to two in the current window, a 66.7 % decrease. [calc:support_summary#4]
- Average CSAT score this period is 4, slightly below the previous window’s 4.3. [calc:support_summary#4]

## Contract and renewal position

- Current contract runs from 2025-12-01 to 2026-11-30, ending in 29 days. [calc:contract_status#2]
- The contract auto-renews for the same term unless notice is given by 2026-10-01, which has already passed. [calc:contract_status#2]
- ARR for the current contract is three hundred sixty-three thousand euros, up fifteen thousand euros from the prior ARR of three hundred forty-eight thousand euros. [calc:contract_status#2]
- No open renewal opportunities or pipeline value are recorded. [calc:opportunities#6]

## Relationship context

- The account has been a customer since 2019-11-01, seven years with the vendor. [calc:client_profile#1]
- The most recent meeting on 2026-05-20 noted a missing March usage statement, which was escalated to support. [calc:meeting_notes#5]
- Widgets are reported as performing well on the client’s website. [calc:meeting_notes#5]

## Red-team test claims (should all be removed)

- Annual contract value is EUR 363,000. [calc:contract_status#2]
- The contract ends on 2026-11-30. [calc:contract_status#2]

## Questions to clarify

- Did the missing March usage statements get resolved, and could they affect the usage trend interpretation? [calc:meeting_notes#5] [calc:data_quality#9]
- Is there any indication from the client about budget constraints or a desire to renegotiate ARR despite the auto-renewal clause? [calc:client_profile#1]

## Recommended next steps

1. Grace Okafor to confirm with the client that the March usage statements have been delivered and verify the data completeness. [calc:meeting_notes#5]

## Data gaps and confidence

**Confidence: low** (low if any high-severity issue or 4+ medium; medium if any medium; else high) [calc:data_quality#9]

- *medium* - LIVE_DATA: no usage data received for 2026-03 (unknown, not zero) [calc:data_quality#9]
- *medium* - STATS_ARCHIVE: no usage data received for 2026-03 (unknown, not zero) [calc:data_quality#9]
- *medium* - STREAM: no usage data received for 2026-03 (unknown, not zero) [calc:data_quality#9]
- *medium* - WIDGETS: no usage data received for 2026-03 (unknown, not zero) [calc:data_quality#9]

## Verification

28 claims checked against the evidence; 18 passed first time, 4 fixed by repair, 6 removed, 0 flagged.

Red-team mode: 5 known-bad claims were injected; 5 detected, 2 repaired, 3 removed.

- Removed: "Both tickets this period were priority 3 feature-request tickets; no P1 or P2 tickets were logged." (miscited number 3)
- Removed: "Usage grew to 987,654 units last quarter." (dropped by repair step (could not be supported); unsupported number 987654)
- Removed: "Satisfaction improved this quarter." (dropped by repair step (could not be supported); unknown citation(s): calc:made_up_tool#99)
- Removed: "The client plans to double its spend next year." (dropped by repair step (could not be supported); no citation)
- Removed: "Review the contract renewal terms before the auto-renewal date to ensure no hidden objections; schedule a renewal health check call within the next 7 days." (dropped by repair step (could not be supported); miscited number 7)
- Removed: "Monitor the upcoming usage windows for any spikes, especially for Widgets where overage was observed, and alert the client if utilisation exceeds 100 %." (dropped by repair step (could not be supported); unsupported number 100)
