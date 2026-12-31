---
title: "Mental Model: Frames"
description: "Frames are labels for pieces of text between actors, to operationalize them. Inside a plan, a frame is a way of standing towards the work. It is defined by its orientations to knowledge, the subject and the object. Frames come in pairs across one switch: the goal or standard open or fixed. Grain, rigor and the moving cut decide which side a step takes."
domain: "Agent Architecture"
tags: [mental-model, frames, epistemics, grain, rigor, standards, review, hebbian]
---

# Mental Model: Frames

Frames are labels for pieces of text between actors, to operationalize them. Inside a plan, a frame is a way of standing towards the work. *(Settled 2026-12-30.)* Every step works in a frame, and the same frame means the same thing whether the interaction role uses it or a plan step does. *(Settled 2026-12-18.)* A frame sets the orientation. The acts it takes differ by domain, and a plan is a nestable domain with its own internally consistent rules for action (§3). *(Settled 2026-12-30.)*

---

## 1. What a frame is

- A frame is defined by three orientations:
  - to **knowledge**: what kind of knowing the step seeks or uses;
  - to the **subject**: what is being asked of them;
  - to the **object**: what is acted on, if anything is.
- Two frames are distinct if they differ on at least one orientation.
- **There is only ever one subject: the user outside, the planner inside a plan.** Everyone else is a co-actor, not a subject. The planner surfaces to the user, or to the stand-in, as needed (`agent_orchestrator_and_rag.md` §4.5).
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
| reframe: reshapes the request | plan: makes the plan from the settled framing |
| reflect: mirrors the user's thinking | sharpen: makes what's been said or brought in clearer or workable, keeping its meaning |
| ping: checks for or probes the connection ("you there?") | acknowledge: confirms the connection, with little meaning beyond that ("got it") |

- Eighteen frames in nine pairs, nine on each side. Lookup is a frame that always collapses to using gather: gather is the mechanism, lookup the stance of answering a fixed question, with its own orientation to the subject (it answers whoever asked).
- **The pairs help imagine frames we wouldn't think of.** They suggest a possibility but don't prove that each one is needed in every place.
- The frame that reshapes the request is named **reframe**, so it doesn't clash with "frame" itself.
- **Reframe and plan are more metatextual than the rest.** Plan is its own frame, the one that makes the plans. Reframe is the open side, because it can move the work from one interpretive frame to another. Plan is the fixed side, because it works inside the framing that's been settled.
- A check can run on verify alone, as a lookup runs on gather alone. Audit is the name for a check that takes judgment.
- A ping always gets an answer; an acknowledgement can end the exchange.
- **The nine pairs are nine kinds, each open or fixed.** A step or a message carries its kind (the pair) and its side.
- Each frame still has its three orientations. Drafting them frame by frame is open; the switch shows mostly in the orientation to the object (the goal or standard itself, or work inside it) and to knowledge.

## 3. Layer

- **A plan is a sub-universe that deploys frames.** The interpretive layers and the chat agent's direct contact with the user are the outside space for it.
- **An issue inside a nested plan bubbles up one layer at a time.** At each layer the planner judges whether to settle it or pass it on, unless a set trigger passes it straight through. Every plan on the way records it.
- The plan filter picks the layer: a use with a side effect or a deliverable runs as an insetuPlan; otherwise it stays in the interaction role. Everything has a frame, and some frames just sometimes act as non-plan interactions.
- Where each frame primarily belongs is still a hypothesis: reflect and reframe in the interaction role (their object is the user or the request); experiment, edit and plan as plans; the rest at either layer.
- The weighting is still useful: it should help the decision model choose a layer.
- **A message can carry several frames.**
  - The most active part decides the layer: anything in it that changes or delivers something gets a plan.
  - The dominant part decides the reply.
  - When the parts bear on the same thing, the open side goes first: a challenge, a reframe or an inquiry comes before the edit it could change.
  - Parts that don't bear on each other both run.
  - When it can't tell, it answers before it acts.
- **All 18 frames exist inside a plan too.** What differs is what each one does there, and whether code or a model carries it.

### What each frame does, inside and outside a plan

For code. The outside column stays the same for every domain. Prose and databases get their own inside column when plans reach them.

The last column is a hypothesis we build towards, not a description of what's built. Building the coding loop may change it.

| Frame | Outside, in the chat | Inside a code plan | Carried inside by |
|---|---|---|---|
| inquire | looks into something the user wonders about | scouts the code before the plan is settled | a model chooses, code gathers |
| lookup | answers a fixed question | fetches a file, a function or a search result | code |
| reframe | reshapes the request with the user | finds that the request itself is wrong, stops, and surfaces | a model |
| plan | makes the plan from the settled framing | writes the plan, and changes it when issues come in | a model; code may unsettle a step, never settle one |
| experiment | tries an idea out with the user | runs something to see what happens, with or without a hypothesis | a model writes it, code runs it |
| edit | offers an edit as a plan | changes the step's targets | a model writes it, code applies it; code alone for a rename or a move |
| interpret | reads what the user may mean | reads what a surprising test result may mean | a model; code catches exact repeats |
| explain | answers, or walks the user through something | reports what a step did, or why something was refused | code for a refusal, a model for a report |
| challenge | questions what the request rests on | reviews the plan or the change blind, standards included | a model |
| check | tests a claim against a fixed standard | runs the tests and rules, and compares them with what was expected | code first, a model when it takes judgment |
| imagine | pictures what this could become | pictures what done could look like, before the plan says it (?) | a model |
| propose | offers ways to reach the user's goal | offers the ways out when a step stops | a model |
| weigh | works out what matters to the user in a choice | settles what decides between the ways out (?) | a model |
| grade | rates options on the user's criteria | ranks candidates or findings on fixed criteria | code when the criteria are numbers, a model for severity |
| reflect | mirrors the user's thinking | says a step back before starting on it (?) | a model |
| sharpen | makes what's been said or brought in clearer or workable | turns a loosely raised issue into one the planner can act on (?) | a model |
| ping | "you there?" | a callback that has to be answered | code |
| acknowledge | "got it" | the answer coming back, and the record of it | code |

A question mark marks a guess. Building the coding loop shows whether it's needed. If it isn't, it stays as it is, or becomes "unused".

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
- Which triggers pass an issue in a nested plan straight through (§3).
- Whether tolerance can differ by grain level within one step.
- Whether the moving cut picks the side for every pair, not only review and propose.
- **Gaps as vectors:** a gap between a model and the code means different things depending on which side leads and whether it is closing. If the model is the north star the code reaches towards, a gap is work not yet done and says nothing against the model; if the model describes the code and the code has moved on, the gap means the model is stale. Trend matters too: closing, widening or static. How inSetu knows which side leads is open (a model declaring its stance, perhaps per section; a plan naming the model as its basis; the trend itself).
- Prior-art reading, after the first-principles answers are complete.
