# Runbook: disk full

Symptoms: writes fail, logs show "No space left on device", disk usage metric above 90%.

1. Confirm with query_metrics: disk_pct above 90.
2. Check tail_logs for "No space left on device".
3. Remediate with rotate_logs on the affected service. Do not restart: a restart does not free disk space.
4. Confirm disk_pct dropped and errors stopped, then comment and close the ticket.
