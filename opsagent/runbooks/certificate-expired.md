# Runbook: expired TLS certificate

Symptoms: clients report TLS handshake failures, logs show "x509: certificate has expired".

1. Confirm with query_metrics: cert_expires_in_days is 0 or negative.
2. Check tail_logs for x509 errors.
3. Remediate with renew_certificate on the affected service. Restarting or rolling back does not help.
4. Confirm handshakes succeed, then comment with the new expiry and close the ticket.
