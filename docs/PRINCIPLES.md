# Codebase Principles

## Treat every failure as a systemwide symptom

When a test, CI check, property test, or runtime call fails, do not stop at patching the one failing case.

1. **Find the root cause.** Trace the symptom back to the first place the system diverged from its contract.
2. **Search for the same pattern.** Before you fix the first instance, search the codebase for every other file, route, or helper that shares the same pattern and could fail the same way.
3. **Track every instance in GitHub issues.** Search open issues for the pattern first (`gh issue list --state open --search "<pattern>"`). If an issue already exists, update it with the new example and evidence. If no issue exists, file a new issue that names the pattern and every affected place.
