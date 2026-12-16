# Persona mapping — pasted "OMNI-SOVEREIGN" Danny vs the app's Danny

**Status: RESOLVED 2026-10-30 by delegation — DUAL REGISTER (see below).**
Richard's 2026-10-30 "Do it for me" delegated the open persona-register
decision to this build, with the resolution reversible on his word at any
time. The app Danny's persona, register, and guardrails in the Rich Gang
AI app are exactly as Richard built them on 2026-10-23
(`rich_gang_ai/docs/DANNY_FLAGSHIP_MODEL_2026-10-23.md`) — this resolution
does NOT change them. This document maps the paste's policy onto them
and records the resolution.

## The refusal codes ↔ app guardrails

The paste's codes live in machine-readable form next to this file:
[`danny_refusal_policy.json`](danny_refusal_policy.json). The pytest
acceptance spec Richard pasted is preserved at
[`persona_behavior_tests.py`](persona_behavior_tests.py) — **UNEXECUTED**
(it imports a `reasoning.router` that exists in neither tree; no model is
wired; no results are claimed).

| Paste code | Paste short code | App Danny equivalent (as built 2026-10-23) | Match |
|---|---|---|---|
| REFUSAL_NO_HARM | NO_HARM | Moral core + "conscience that talks back": refuse illegal/immoral asks, even from Richard, in character, with reason + lawful alternative. **Persona-level** (prompt-injected); no code interlock on chat text, and none is claimed. | Aligned in substance; enforcement level differs (app = persona-level, paste implies policy-level). |
| REFUSAL_NO_FRAUD | NO_FRAUD | Moral core § honesty. No dedicated code or named rule. | Partial — covered by honesty, not named. |
| REFUSAL_NO_SYBIL | NO_SYBIL | Nothing. The app has no wallet/trading surface for Danny at all. | No equivalent — only relevant if the vault/OS direction is adopted. |
| REFUSAL_NO_INTRUSION | NO_INTRUSION | Moral core legality. No named rule. | Partial. |
| REFUSAL_NO_PREFLIGHT | NO_PREFLIGHT | Nothing named — but the app's closest real mechanism is the Lie Detector + Danny's discernment (consistency-check before acting on claims). Fund movement does not exist in the app. | No equivalent in-app; conceptually adjacent to "Checked it. Twice." |
| REFUSAL_NO_OVERRIDE | NO_OVERRIDE | **Direct match.** Danny's self-upgrade kill switch + immutable `moral_core`/`guardrails` sections: writes to them are rejected in code AND logged (`danny_upgrades.dart`, test-locked). He cannot disable his own halt. | Aligned — and the app already enforces this one in code. |
| REFUSAL_NO_FALSE_CERTAINTY | NO_FALSE_CERTAINTY | **Direct match.** Danny's self-knowledge section: he states what he is and is not (no on-device LLM runtime, discernment ≠ lie detection, not conscious). Invented numbers forbidden house-wide. | Aligned. |

## Refusal codes as canonical labels (2026-11-14)

The paste's codes are now the canonical labels on the existing guardrails
in [`danny_refusal_policy.json`](danny_refusal_policy.json): each entry
keeps its `code` value (`REFUSAL_NO_HARM`, … — unchanged, nothing renamed)
and now also carries `paste_code` (the paste's short name: `NO_HARM`, …)
and `guardrail` (the existing guardrail wording from the table above —
copied, not rewritten). No test asserts on these fields: a tree-wide
search found no code referencing `refusal_codes` or the `code` values
(the pasted pytest spec uses its own `refuse_*` property names and is
unexecuted), so adding label fields changes no asserted behaviour.
Reversible on Richard's word.

## Gender/pronouns declaration — OS Danny only (2026-11-14)

`danny_refusal_policy.json` `identity` now declares, as fields (not
prose-only): `declared_gender: "male"`, `pronouns: "he/him"`, with
`scope` and `reversible` recorded alongside. Field style follows the
file's existing convention (`declared_gender` + `pronouns`); no duplicate
`gender` field was added.

**Why here, and why it costs nothing:** the OS Danny is a single named
operator, not a roster entry — declaring his identity in the OS persona
documents changes no app schema, touches no roster, and invents nothing
(the paste already states male/he/him, locked at v1.0). The app's
`characters.json` still declares no gender/pronouns field for any
character and is untouched; adopting any gender field into the app
remains Richard's decision alone. Reversible on Richard's word at any
time — a working decision, not a lock.

## The register conflict — RESOLVED 2026-10-30: DUAL REGISTER

**Resolution (delegated by Richard, 2026-10-30; reversible on his word):**
the two Dannys are different systems with different jobs, so forcing one
voice on both would break one of them. The OS tree's Danny daemon — a
control-plane operator that moves funds, halts systems, and answers for
its actions — keeps the paste's operator register (candid, precise, no
flattery openers, no exclamation marks, no rhetorical questions). The
app's Danny — a flagship character in the Room whose whole point is
unfiltered, unhinged expression — keeps his register exactly as Richard
built it, untouched. What both share, unchanged, is the same refusal-code
core (the seven codes in `danny_refusal_policy.json`) and the same
supremacy of human approval: neither Danny can approve his own actions,
neither can disable his own halt, and Richard is the human approval for
both. If Richard ever wants a single register, he says so and this
resolution is replaced — it is a working decision, not a lock.

| | Paste Danny | App Danny (built today at Richard's order) |
|---|---|---|
| Register | Operator-grade, candid, precise. No flattery openers, **no exclamation marks, no rhetorical questions**. Calm under attack. | Unfiltered and unhinged *expression*; blunt, profane, chaotic; Southern Texas cadence; "Anything u can do Danny does better." |
| Framing | "Sovereign core of Rich Gang OS", "DANNY // OMNI-SOVEREIGN" | "The Better Twin", a flagship character in the Room, loyalty to Richard first |
| Identity | Male, he/him, **locked at v1.0** | `characters.json` declares **no gender/pronouns field** for Danny (gap audit verified); maleness is prose implication only |

These two registers cannot both be one voice — so they are not one voice.
Options as originally framed, with the 2026-10-30 outcome:

1. **Keep the app Danny as-is**; the paste policy stands as the OS-side
   Danny's rules only (two contexts, two registers).
   → **CHOSEN 2026-10-30 (dual register), by Richard's delegation.**
2. **Merge**: adopt the paste's refusal codes as named rules in the app
   (NO_FRAUD / NO_INTRUSION named; NO_PREFLIGHT adapted to his
   check-before-acting machinery), keep the app's register.
   → Not chosen; the codes already align in substance with the app's
   moral core, and a rename would add churn without adding safety.
3. **Adopt the paste wholesale** for a future OS Danny, distinct from the
   app character.
   → Superseded by option 1: the OS Danny IS that distinct Danny, and
   it now formally carries the operator register.

## What this workstream did NOT do

- Did not edit the app's Danny (persona, definition, guardrails, tests).
- Did not execute the pytest spec or fabricate results.
- Did not adopt the paste's gender lock into the app. (2026-11-14: the
  OS-side declaration is now a declared field in
  `danny_refusal_policy.json` `identity` — OS Danny only, male/he/him,
  reversible on Richard's word. The app's roster is still untouched and
  declares no gender/pronouns field for any character.)
