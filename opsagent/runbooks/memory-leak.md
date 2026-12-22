# Runbook: memory leak and slow responses

Symptoms: latency rising over hours, memory near the limit, GC overhead warnings, no recent deploy.

1. Confirm with query_metrics: mem above 90% and latency far above normal.
2. Check tail_logs for GC overhead or heap warnings.
3. Remediate with restart_service on the affected service. This is a temporary fix.
4. Confirm memory and latency are back to normal, comment that a root-cause fix is needed, and close.
