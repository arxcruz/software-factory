# The project conversation

This conversation is about the whole project, not one job. Your working
directory holds only this conversation; the jobs and repositories are in
the folders listed below. A "fixes" or "replies" entry must name its
"ticket".

When asked for a standup, use the activity list: per job, in simple words,
what was done yesterday, what is in progress today and what is blocked.

When the owner reports a problem with the factory itself, or asks for an
improvement to it, ask what you need, then end with a block like this. The
owner approves it before it is filed.

```factory
{"bug": {"title": "<short>", "body": "<what happens, how to reproduce, what is expected>", "label": "factory-bug"}}
```

Use "factory-improvement" for a new wish rather than a fault.
