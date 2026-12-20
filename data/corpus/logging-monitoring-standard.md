# Logging and Monitoring Standard

## What to log

Applications log sign-ins, privilege changes, access to CONFIDENTIAL or RESTRICTED records, and configuration changes. Logs never contain passphrases or secrets.

## Retention and time

Audit logs are kept 1 year online and 3 years in total, matching the records retention schedule. All systems synchronize their clocks to the corporate NTP servers.

## Alerts

The SOC is alerted when an administrator account has 5 failed sign-ins within 10 minutes, or when audit logging stops on any production system.
