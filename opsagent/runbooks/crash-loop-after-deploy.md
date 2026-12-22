# Runbook: crash loop after a deploy

Symptoms: service status crashloop, many restarts, panic or fatal errors that mention the new version.

1. Confirm with query_metrics: status crashloop and a very high error rate.
2. Check tail_logs for a panic that names the current version.
3. Remediate with rollback_deploy on the affected service. Restarting only repeats the crash.
4. Confirm the service is stable on the previous version, then comment and close the ticket.
   Mention that the release needs a fix before it is redeployed.
