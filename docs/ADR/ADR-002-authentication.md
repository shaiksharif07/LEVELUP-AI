# ADR-002: authentication

## Status
Approved

## Context
A major requirement is robust security, session revocation, compromise detection, and account lockout features. Stateless refresh JWTs are difficult to revoke before expiration and do not support active session tracking.

## Decision
We implemented a hybrid session model:
1. **Access Tokens**: Short-lived (15 minutes), stateless JWTs containing user identity and role scopes.
2. **Refresh Tokens**: Random 256-bit opaque strings stored inside a database table `refresh_tokens` linked to a `sessions` entry. They are hashed using SHA-256 in the database.
3. **Revocation**: Refresh tokens can be instantly revoked from the database (logout current device, logout all devices), invalidating future token refreshes.

## Consequences
- Immediate session termination capabilities.
- Opaque tokens prevent local decoding of private info.
- Enhanced compromise detection through rotation history.
