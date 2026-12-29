---
title: "Mental Model: What inSetu Replaces, Claims and Sends Out"
description: "Three rules every part of inSetu keeps: nothing is replaced or lost unasked, an answer says only what happened, and no stored key leaves inSetu."
domain: "Core"
tags: [mental-model, files, bridge, offline, errors, secrets, invariants]
---

# What inSetu Replaces, Claims and Sends Out

*Dictated 2026-12-28 and 2026-12-29.* The write rules say who may write (`write_rules.md`). This model says what a write may destroy, what an answer may claim, and what may leave. The code is brought up to it piece by piece.

## 1. Nothing is replaced or lost unasked

- **An action means what a person would normally expect of it,** and its siblings mean it the same way. A move, an archive, a delete, a copy and a rename each have one target, and the person is thinking only about that one.
- **An action that deviates from its intention warns first.** If anything besides the target would be overwritten or deleted, the person is told, sees what is already there and might be replaced, and can cancel. Such a warning is rare by definition: one that shows up often means the action's intention was described wrong.
- **What counts as deviating:** replacing another file; saving over text that someone else changed after the file was opened; sweeping other files into an archive.
- **A person can make any change they want, once warned.** A protected file goes through the protected flow instead (`write_rules.md`).
- **The working tree is what is protected.** `vfs://<repo>/` is the person's own folder, and a machine never writes there without them knowing. Its changes come in as Yomama patches that a person applies. The dial's yolo setting is the person's yes given in advance, so it counts as knowing; it never covers a protected file. In a sandbox, once there is one, an agent may decide more, because nothing there is the person's folder yet.
- **With nobody there, a machine that would deviate doesn't.** It leaves the file alone and reports it.

How that looks in each place:

- **In a patch:** a move or an archive onto a taken name waits for the same confirmation as a new file on a taken name. Moving a symbol into a file that already has one by that name stays refused, because it means choosing between two pieces of code.
- **`/yomama`:** sending a patch with it counts as applying it, but it stops and asks before anything that deletes or replaces a file.
- **inSetu's own things:** adding a workspace on a folder that already has inSetu settings, or saving a skill or a routine onto a taken name, gives the same warning as a file.
- **Offline:** an action is made against what the person saw at the time. If conditions have changed when it is sent and it has become destructive, it waits and the person chooses.

## 2. An answer says only what happened

- **Queued isn't done.** Work that is only queued says so.
- **A failure that comes later still reaches the person:** as a toast, and in an error log they can open.
- **A partial failure says what failed, and why if that is known.** The person then chooses: Retry what failed, Undo what worked, or Keep it as it is. Undo is offered only where it can really be done.
- **An agent doesn't choose for the person.** With the person there, a partial failure comes to them. An unattended run puts the question in its report, stops that branch and goes on with what it can finish (`agent_orchestrator_and_rag.md` §4.5).

## 3. No stored key leaves inSetu

- **Who sends it decides, not where it goes.** What a person types, sends, copies or downloads is theirs, and inSetu leaves it alone. Whatever inSetu or a machine sends out has stored keys removed first.
- **Text made for a model is always cleaned,** even when a person carries it over by hand: a chat handoff, a gathered context, and anything else meant to be fed back into a model.
- **Only real keys count.** The scrubber matches the keys stored in inSetu and never guesses at what looks like one.
- **Text is cleaned whole and cut afterwards.** Half a key isn't recognised.
