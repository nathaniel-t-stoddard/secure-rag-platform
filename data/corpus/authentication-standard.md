# Authentication Standard

## Passphrases

Passphrases must be at least 15 characters. They do not expire on a schedule; change yours only if you suspect it has been exposed or the Security Office tells you to.

## Multi-factor authentication

FIDO2 security keys are required for privileged accounts, remote access and the production cloud console. Push notifications are allowed only for standard accounts on the internal network.

Service accounts may not be exempted from multi-factor authentication without a written risk acceptance signed by the CISO.

## Account lockout

An account is locked after 10 consecutive failed sign-in attempts within 15 minutes. It unlocks automatically after 30 minutes, or sooner through the help desk after identity verification. This implements NIST SP 800-53 control AC-7 for Corvane systems.
