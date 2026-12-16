# Frozen copies of the old shell scripts

Each file here is the script as it was the day its command was ported, with
only two edits: it finds the repo through `FACTORY_ROOT` and its siblings
through `FACTORY_LEGACY`. The parity tests (`cli.legacy(...)`) run them next
to the Python command and compare what both do. Nothing else uses them.
They are deleted at step 8 of docs/cli-plan.md.
