---
title: "Mental Model: Frames"
description: "A frame is a way of standing towards the work, defined by its orientations to knowledge, the subject and the object. Frames come in pairs across one switch: the goal or standard open or fixed. Grain, rigor and the moving cut decide which side a step takes."
domain: "Agent Architecture"
tags: [mental-model, frames, epistemics, grain, rigor, standards, review, hebbian]
---

# Mental Model: Frames

A frame is a way of standing towards the work. Every step works in a frame, and the same frame means the same thing whether the interaction role uses it or a plan step does. *(Settled 2026-12-18.)*

---

## 1. What a frame is

- A frame is defined by three orientations:
  - to **knowledge**: what kind of knowing the step seeks or uses;
  - to the **subject**: what is being asked of the person;
  - to the **object**: what is acted on, if anything is.
- Two frames are distinct if they differ on at least one orientation.
- The **subject is always the user.** Agents, auditors and tools are co-actors, not subjects.
- **Actors are not part of a frame.** They are a separate dimension of a step: a step is frame, domain, actors, goal (with rigor) and grain. A frame may be defined by its orientation to the subject, never by who carries it out.
- **Frames are frames whatever layer they act at.** A frame used in the interaction role and the same frame used in a plan step are one frame. The layer is a property of the use.
- **Gather and verify are not frames.** They are deterministic mechanisms that a frame calls on. Choosing what to gather, or what to expect, is judgment and belongs to the frame. **Gather** builds the basis a frame works from. **Verify** runs what can be tested in the result and compares it with what was expected.
- **Whether either one runs depends on the frame and the intention.** A phatic reply needs neither, and prose work may not use them. Verify needs an expectation to compare with. An edit has one, and so does an experiment with a hypothesis; an experiment without one runs things and looks. What a mismatch means differs too: in an edit something is wrong, in an experiment it is a finding.

## 2. The frames come in pairs

Every frame is one side of a pair. Both sides share a kind of thinking; they differ on one switch: whether the goal or standard is **open** (the frame works on it) or **fixed** (the frame works within it). The one exception is ping / acknowledge, whose switch is the connection itself: in question, or taken as holding.

| Open: works on the goal or standard | Fixed: works within it |
|---|---|
| challenge: attacks the premises | check: tests against the standard (on verify alone when the comparison settles it; with judgment, it is an audit) |
| imagine: envisions ends | propose: candidates for a fixed goal |
| weigh: settles which criteria matter | grade: rates options on fixed criteria |
| interpret: reads possible meanings | explain: conveys a settled meaning |
| inquire: open discovery | lookup: answers a fixed question (runs on gather alone) |
| experiment: tries, outcome unknown | edit: makes a known change (commit is the concept that settled it) |
| reframe: reshapes the request | plan: orders work for a fixed request *(tentative)* |
| reflect: mirrors the user's thinking | improve: sharpens or operationalizes the user's thinking, keeping its meaning *(name open)* |
| ping: checks for or probes the connection ("you there?") | acknowledge: confirms the connection, with little meaning beyond that ("got it") |

- Eighteen frames in nine pairs, nine on each side. Lookup is a frame that always collapses to using gather: gather is the mechanism, lookup the stance of answering a fixed question, with its own orientation to the subject (it answers the person).
- The frame that reshapes the request is named **reframe**, so it doesn't clash with "frame" itself.
- A check can run on verify alone, as a lookup runs on gather alone. Audit is the name for a check that takes judgment.
- A ping always gets an answer; an acknowledgement can end the exchange.
- **The nine pairs are nine kinds, each open or fixed.** A step or a message carries its kind (the pair) and its side.
- Each frame still has its three orientations. Drafting them frame by frame is open; the switch shows mostly in the orientation to the object (the goal or standard itself, or work inside it) and to knowledge.

## 3. Layer

- The plan filter picks the layer: a use with a side effect or a deliverable runs as an insetuPlan; otherwise it stays in the interaction role. Everything has a frame, and some frames just sometimes act as non-plan interactions.
- None of the frames has been used yet, so the layers are hypotheses about where each frame seems primarily to belong, not a categorical ontology; any frame may turn out to work at both layers. Worked out from the pairs table: reflect and reframe seem to belong primarily in the interaction role (their object is the user or the request); experiment, edit and plan primarily as plans; the rest at either layer.
- The weighting is still useful: it should help the decision model choose a layer.
- **A message can carry several frames.**
  - The most active part decides the layer: anything in it that changes or delivers something gets a plan.
  - The dominant part decides the reply.
  - When the parts bear on the same thing, the open side goes first: a challenge, a reframe or an inquiry comes before the edit it could change.
  - Parts that don't bear on each other both run.
  - When it can't tell, it answers before it acts.

## 4. Challenge and check

- Challenge and check are different modes of thinking, not two methods of one frame.
- **Check judges against local standards; challenge judges against primary ones.** Check takes the standard as given; challenge makes the standard itself the object.
- The split holds across domains. In code, check is localized logic (statement order, variable scope) and challenge is fundamental flow and global scope. In prose, challenge is outline and argument development; check is construction, grammar and style.
- A written mental model turns a primary standard into a local one, so work once challenged can then be checked.

## 5. Grain, rigor and the moving cut

- **Grain is the scale** (below). A step's **grain level** is the level it begins from.
- **Rigor** is part of the goal and has three parts:
  - **verification depth:** the grain level the step must be verified down to;
  - **reach:** how far up it is verified: one layer (the parent's goal: do the actions fulfil the immediate aims?) or to the top (the root intent: do they fulfil the overall intention?);
  - **tolerance:** how fine a gap matters.
- A step may begin at intent and still have to be verified through construction.
- Reach to the top happens at two fixed points, the plan step and implementation completion, and dynamically when an event during the work calls for it: a machine resolving a scope gap, the plan being reshaped after a stop, or a hard dependency that stops.
- For the paired frames, the grain level picks the side; rigor decides when settling stops.
- Every step has grain, so every frame runs at some grain.
- **Grain is absolute at the top plan and relative below it:** each step is at the same grain as its parent or finer.
- **The scale:**
  1. intent: what the user wants and why
  2. specification: what must be true when done
  3. design: the approach or argument
  4. structure: the parts and how they connect
  5. construction: the lines themselves
- **The cut moves.** A step takes the fixed side when the level above it has a recorded goal or standard that is still trusted, and the open side when it does not: a standard that exists but has gathered doubt (the signs in §6) is challenged, not checked against. Today the cut usually sits between structure and construction; writing models moves it up. This suits projects of different sizes.
- Decided for review steps (challenge or check). For propose it is agreed on gut feel; for the other pairs it is assumed, not yet tested.
- The person or the dial can override the default side.

## 6. Which standards count

- All of these count: mental models, a brief's done-when list, ADRs, written conventions. Engineering standards are one type of standard among these.
- Executable rules (fitness rules, test contracts) validate standards; without interpretation they are not standards themselves. Given nothing else, a fitness function can be read as a standard.
- **What each counts against is judged at runtime,** never declared. Occasional misjudgment is acceptable as long as the trend is right.
- Gather finds the candidate standards as part of the basis, before the review frame is chosen.
- A version of the affinity work could rank candidates: which documents, in which folders, with which terms, count as what.
- The Hebbian affinity algorithm needs a rethink, as one general mechanism that several subsystems can plug in, the way PageRank can be applied to any graph; ranking standards would be one use. The known findings on today's affinity graph are input to that rethink, and so is how the standards use would start and learn (one proposal: seeded by folder and term signals, learning from the outcomes of its calls), which waits for it.
- **Weights follow continuity, not location** (an input to the rethink, for every use). A weight must survive changes to what it is attached to, so it can't be keyed by content; keyed by path and name, it carries over falsely to a new file at an old path, and is lost when code moves or is renamed. Weights follow a thing where continuity is shown, and reset or fall back to a weak prior where it breaks. Evidence of continuity: the bridge ledger's recorded `RELOCATE` and `RENAME`; git's modify against delete-and-add, and its rename detection by similarity; body similarity.
- Each judgment (the standards chosen, the frame that follows) is recorded, so the trend can be seen. Where the record lives is open: it might live with the plan, but diagnostics important to inSetu's functioning and not semantically part of the repo have tended not to be stored with the repo's data.
- Two signs of a wrong call: a check later overturned by a global issue, or a challenge that finds nothing. They are not assumed to be the only signs: the architecture and the model leave room to understand wrong calls more broadly.
- Another sign: the code contradicting a model. A model the code contradicts reopens challenge at its level.
- These signs feed the runtime judgment of whether a standard is still trusted, and so they can move the cut (§5).

## 7. Ties to other models

- The insetuPlan model (in draft): the readiness review's frame (challenge or check) follows from grain and the cut; the plan mode filter decides the layer.
- A candidate study theme: local versus global review. A lens tag on review findings could test it.

## 8. Open

- Orientations for each of the eighteen frames.
- Reframe and plan as a pair; the name improve.
- Whether tolerance can differ by grain level within one step.
- Whether the moving cut picks the side for every pair, not only review and propose.
- **Gaps as vectors:** a gap between a model and the code means different things depending on which side leads and whether it is closing. If the model is the north star the code reaches towards, a gap is work not yet done and says nothing against the model; if the model describes the code and the code has moved on, the gap means the model is stale. Trend matters too: closing, widening or static. How inSetu knows which side leads is open (a model declaring its stance, perhaps per section; a plan naming the model as its basis; the trend itself).
- Prior-art reading, after the first-principles answers are complete.
