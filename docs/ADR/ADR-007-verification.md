# ADR-007: verification

## Status
Approved

## Context
When a player achieves the required progress for a quest (e.g., completes 10,000 steps or studies for 60 minutes), the quest reaches the `COMPLETED` state. However, to maintain high game-world integrity, avoid cheating, and support diverse proof formats (such as manually uploaded gym receipts, automated wearable sync data, or AI-evaluated camera proof), the quest must be verified before rewards are allocated. Coupling verification directly with the completion transition would pollute completion logic and make it difficult to support alternative, pluggable verification methods.

## Decision
We decouple quest verification from completion by separating the `COMPLETED` and `VERIFIED` states:
1. **Completion**: When target progress is achieved, the quest transitions automatically to `COMPLETED` (handled via `QuestLifecycleEngine.update_progress`).
2. **Verification**: A dedicated transition method `verify_quest` transitions the quest from `COMPLETED` to `VERIFIED`.
3. **Pluggable Verifiers**: We introduce a `QuestVerifier` abstraction interface:
   ```python
   class QuestVerifier(ABC):
       @abstractmethod
       def verify(self, hunter_quest: HunterQuest) -> VerificationResult:
           pass
   ```
4. This enables different verifiers to be injected into the `QuestLifecycleEngine` depending on the quest type without modifying business transition rules:
   - **RuleBasedQuestVerifier**: Compares raw database progress properties.
   - **Manual Verification**: Requires admin/moderator approval before invoking the verification transition.
   - **AI Verification**: Employs an AI subagent or model (e.g. Gemini vision model) to verify screenshots or photographs of completion proof.
   - **Wearable Verification**: Synchronizes sensor/GPS logs from Apple Health, Google Fit, or Garmin.

## Consequences
- **Flexibility**: New verification methods can be added seamlessly by implementing the `QuestVerifier` interface.
- **Maintainability**: The core `QuestLifecycleEngine` state machine remains unchanged regardless of whether verification is automated, AI-driven, manual, or wearable-based.
- **Auditability**: Specific verification outputs and metadata (such as AI confidence scores or sensor data streams) are encapsulated inside `VerificationResult.evidence` and persisted.
