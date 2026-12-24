---
description: |
  [TOPIC] How to name an agent, above all one that works on a schedule
  [DETAILS] The rhythm comes first: hourly-, daily-, weekly-, monthly-; then the subject, then the role.
tags: [scitex-agent-container-agent-names, naming, schedule]
---

# Names of agents

The name is the folder of `spec.yaml`, and it stands everywhere: in `sac agents
list`, on cards, in mail. A reader should see what the agent does and when.

## An agent that works on a schedule

`<rhythm>-<subject>-<role>`, with the rhythm as the first word:

| Rhythm | Example |
|---|---|
| `hourly-` | `hourly-machine-watcher` |
| `daily-` | `daily-scitex-tester`, `daily-security-auditor` |
| `weekly-` | `weekly-dependency-updater` |
| `biweekly-` | `biweekly-budget-reporter` |
| `monthly-` | `monthly-scitex-scholar-updater` |

- The word is the rhythm of the timer, not a wish. When the timer changes, so does the name
  (`sac agents rename OLD NEW`, with the agent stopped).
- The timer that starts it has the same name.
- One fixed role per agent. A second task gets a second agent.
- `scheduled-` alone says too little: it does not say how often.

## Any other agent

- Name the subject or the project (`paper-sleep-eeg`), not the engine or the model:
  an agent may change between Claude Code and Codex and keeps its name.
- Lower case, digits and hyphens; at most 63 characters.

`sac` does not check the rhythm word: a spec has no schedule field, the timer is outside of it.
