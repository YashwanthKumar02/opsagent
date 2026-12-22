# Runbook: triage when no fault is found

Use when a report is vague (for example "feels slow") and metrics and logs look normal.

1. Check query_metrics: status healthy, error rate and latency normal for the last hour.
2. Check tail_logs: no errors or warnings.
3. Take no remediation action. Restarting a healthy service causes an outage for no benefit.
4. Comment with what you checked and ask the reporter for details if it happens again, then close.
