---
title: "Mental Model: Origins and Authority"
description: "Every call carries an origin saying who started it. The origin's class decides what the call may do: people may do anything, insetu itself may keep its own setup running, machines may never touch configuration or secrets."
domain: "Security Architecture"
tags: [mental-model, security, origins, mcp, routines, secrets, configuration, invariants]
---

# Mental Model: Origins and Authority

Every call answers one question: **who started this?** That answer is its origin, and the origin's class decides what the call may do. Nothing else grants authority. *(Settled 2026-12-07.)*

---

## 1. Origins

| Class | Origins | Who that is |
|-------|---------|-------------|
| human | `ui`, `cli` | A person, through inSetu's UI or its command line |
| system | `system` | insetu's own upkeep: boot and the migrations it runs |
| machine | `mcp`, `routine`, `agent`, `public`, `external`, `scheduled` | Anything else: an MCP client, a routine, the agent, an unauthenticated route, a change made outside insetu (an editor, a `git pull`) that the watchdog saw, or a recurring or delayed job running later than a person asked for it |

- **Origins are inherited, never invented.** A job, a background hook or a queued file write runs with the origin of whoever started it. A worker is how a call runs, not who started it, and a loop that serves many callers has no origin of its own: each thing it handles carries its own. Entry points name the origin (the token gate, the command line, boot); nothing defaults to a person.
- **Deferred work holds no one's authority.** A job that runs later than it was asked for runs as `scheduled`, whoever scheduled it. If one ever needs more, a person grants exactly that, in a sealed record, when scheduling it.
- **No call is without one.** A missing origin is a bug: the tests fail on it, and a running insetu reports where it happened. Until it is fixed, the call is treated as machine, so a bug never grants authority.

## 2. What each class may do

| | human | system | machine |
|---|---|---|---|
| Call routes declared for machines | yes | yes | yes |
| Call human-only routes | yes | no | no |
| Change configuration | yes | yes | no (later: proposed, held for a person) |
| Store, reveal or rotate a secret | yes | no | no |
| Approve anything | yes | no | no |

## 3. Three things it protects

- **Capabilities.** Each route says, per method, whether machines may call it. One check, where every call passes, enforces it; the MCP tool list and the routine ban are views of that check, never separate lists.
- **Configuration.** Settings and the files behind them change only for a person or for insetu's own upkeep. A machine can read them, and later can propose a change you confirm, as with protected files.
- **Secrets.** akasa holds them. No route ever returns one, and no machine stores, reveals or rotates one. insetu's own code may use a secret to do a job a machine asked for (an LLM call needs its key); using a secret is not handing it out. What is removed from text that leaves inSetu is in `replacing_claiming_and_sending.md` §3.

## 4. What it is not

It decides what a caller may *ask* for, and it trusts the session token: whatever holds it is treated as the person. It does not contain code that runs inside insetu or the commands insetu runs; that is the sandbox's job (staged agent edits, contained processes).
