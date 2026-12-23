# Data Integrity, Retention & Migration Safety Policy

## 1. Historical Data Retention Matrix

| Table / FK | Policy | Rationale |
|---|---|---|
| `gold_ledger.user_id` | `SET NULL` (`nullable=True`, rev `0007`) | Immutable financial audit trail survives account deletion |
| `repair_history.user_id` | `SET NULL` (`nullable=True`, rev `0008`) | Preserves repair history after user deletion |
| `repair_history.inventory_item_id` | `SET NULL` (`nullable=True`, rev `0008`) | Preserves repair history when items are deleted |
| `trade_history.sender_id` / `receiver_id` | `SET NULL` (`nullable=True`, rev `0008`) | Preserves counterparty's trade record on account deletion |
| `trade_history.inventory_item_id` | `SET NULL` (`nullable=True`, rev `0008`) | Preserves trade history if item is later deleted |
| `trades.{initiator_id, counterparty_id}` | `CASCADE` (active trades handled by service) | Operational offer metadata; `PENDING` trades are cancelled or block deletion inside `AccountDeletionService` |
| `sessions`, `refresh_tokens`, `profiles`, `inventory_items`, `login_history`, `email_verification_tokens`, `password_reset_tokens` | `CASCADE` | Operational/PII data removed on account deletion |

## 2. Authoritative Financial State & Repair Contract
- `profiles.gold` (`CheckConstraint("gold >= 0")`) is the single authoritative balance column.
- Every `profiles.gold` mutation executes exclusively inside `EconomyRepository` via `EconomyService` (enforced by automated test `test_zero_direct_profile_gold_mutations_outside_economy_repository`).
- Item repairs (`InventoryCommandService.repair_item`) charge server-calculated `required_cost = missing_durability * 5` atomically via `EconomyService.debit_gold(..., reason="item_repair", manage_uow=False)` alongside durability update and `repair_history` insertion.
- **Repair idempotency:** Optional `idempotency_key` on `RepairItemRequest` maps to `repair:{user_id}:{idempotency_key}` in `gold_ledger`. Valid retries return `200` with `repaired_points=0` and zero second gold debit or duplicate history row; conflicting reuse on another item returns `409 IDEMPOTENCY_KEY_CONFLICT`.

## 3. Safe Account Deletion Lifecycle (`AccountDeletionService`)
Executed inside one atomic `SQLAlchemyUnitOfWork` transaction (no premature nested commits):
1. Lock and load `User` (`FOR UPDATE` on PostgreSQL).
2. Lock all `PENDING` trades involving the user:
   - If `cancel_active_trades=False`: abort with `409 ACTIVE_TRADES_EXIST`.
   - If `cancel_active_trades=True`: atomically CAS `PENDING → CANCELLED` via `TradeRepository.claim_pending_transition`.
3. Revoke all active `Session` and `RefreshToken` rows inside the same transaction.
4. Delete `User`; database FKs anonymize (`SET NULL`) `gold_ledger`, `repair_history`, and `trade_history` while cascading operational/PII tables.
5. Emit non-PII `ACCOUNT_DELETED` domain event through UoW/transactional outbox.

## 4. Migration Safety Policy
- Never silently `DELETE` or `TRUNCATE` persistent user or historical records to force a downgrade.
- Revisions `0007_gold_ledger_retention_fk` and `0008_historical_retention_fks` check `SELECT COUNT(*)` for anonymized `NULL` references before restoring `NOT NULL` / `ON DELETE CASCADE` and abort with an actionable `RuntimeError` if any exist.
- SQLite `batch_alter_table(..., recreate="always")` must explicitly drop and recreate named FK constraints whenever changing `ondelete` semantics.
- Verify migrations on disposable SQLite and PostgreSQL 15 databases before deployment.
