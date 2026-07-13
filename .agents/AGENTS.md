# Project-Scoped Rules for LEVELUP AI

## Development Workflow
- **Incremental Implementation**: For all new feature sprints (starting with Sprint 4), do not implement the entire sprint in a single turn. Instead, execute the following workflow:
  1. **Plan**: Align on the high-level roadmap and architectural components.
  2. **Module Execution**:
     - Implement Module N in isolation.
     - Review logic structure and static types.
     - Write and run unit/integration tests for Module N.
     - Commit to Git.
  3. **Progression**: Only move to Module N+1 after the previous module is verified and committed.
