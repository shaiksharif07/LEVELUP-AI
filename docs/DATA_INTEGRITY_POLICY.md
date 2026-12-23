# Data Integrity, Retention & Migration Safety Policy

## 1. Authoritative Financial State
- `profiles.gold` (`CheckConstraint("gold >= 0")`) is the single authoritative gold balance.
- `gold_ledger` is the append-only, immutable transaction ledger (`amount > 0`, `balance_before >= 0`, `balance_after >= 0`, `UNIQUE(user_id, idempotency_key)`).
- Every `profiles.gold` mutation executes exclusively inside `EconomyRepository` via `EconomyService` (enforced by automated test `test_zero_direct_profile_gold_mutations_outside_economy_repository`).
- Item repairs (`InventoryCommandService.repair_item`) charge server-calculated `required_cost = missing_durability * 5` atomically via `EconomyService.debit_gold(..., reason="item_repair", manage_uow=False)` alongside durability update and `repair_history` insertion. Overpaid client `cost_paid` values never overcharge the player.

## 2. Account Deletion & Ledger Retention
- `gold_ledger.user_id` uses `nullable=True` and `ON DELETE SET NULL` (revision `0007_gold_ledger_retention_fk`).
- Deleting a user account preserves all historical financial transactions as anonymized audit records (`user_id = NULL`).
- Anonymized `NULL` rows never collide under `UNIQUE(user_id, idempotency_key)` in PostgreSQL or SQLite.

## 3. Migration Safety Policy
- Never silently `DELETE` or `TRUNCATE` persistent user or financial records to force a downgrade or constraint change.
- Revision `0007_gold_ledger_retention_fk` checks `SELECT COUNT(*) FROM gold_ledger WHERE user_id IS NULL` before restoring `NOT NULL` / `ON DELETE CASCADE` and aborts with an actionable `RuntimeError` if any anonymized rows exist.
- Prefer additive expand-and-contract migrations. Document any irreversible step explicitly.
- Verify migrations against disposable databases (SQLite and PostgreSQL 15 in CI) — never experiment with destructive downgrades on production data.

## 4. Known Remaining Retention Follow-Ups (P1/P2)
- `repair_history.user_id` and `trade_history.{sender_id, receiver_id}` currently use `ON DELETE CASCADE`; migrating them to `ON DELETE SET NULL` / anonymization is tracked as a future retention hardening milestone.
- `trades.initiator_id` / `trades.counterparty_id` currently use `ON DELETE CASCADE` (active/historical trade offers tied to user rows).
- Inventory repair currently has no client-supplied idempotency key header/field (repeated calls after full repair already return `409 ITEM_FULL_DURABILITY`).
