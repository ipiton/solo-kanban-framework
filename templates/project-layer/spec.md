<!-- Example project add-on: copy to .claude/solo-kanban/spec.md in your repository.
     sk-addon prints this file into the context of /solo-kanban:spec. Name the step you
     extend; the skill applies the add-on at that step. Keep it under 32 KiB. -->

### After Step 3: Contract adversarial pass

When the spec introduces or changes a contract (HTTP endpoint, DB schema, event format,
public type), review the contract before any code exists, without opening the
implementation:

1. Incompatibility: list every consumer (search the whole repository) and state whether it
   survives the change.
2. Data loss: trace every field input -> model -> storage -> read -> response; a field that
   goes in but never comes out is a finding.

Record incompatibilities in Impact Analysis and data-loss points in Invariants. "No findings"
is written down explicitly.
