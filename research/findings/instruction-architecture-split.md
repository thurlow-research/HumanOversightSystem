# Finding: Loading Agent Instructions on Demand Is Fail-Open for Constraints — Split Them Into Code, Core and Selected Skills

**Role:** oversight-mechanism. Loading an agent's instructions on demand (skills whose body loads only when needed) reduces the context burden, but for rules that *constrain* the agent it is fail-open: a rule the agent has to choose to load is not enforced. The proposed response divides each agent's instructions three ways:
- deterministic steps go into **code** (tested tools);
- invariants and prohibitions stay in a short **always-loaded core**;
- situational procedures become **skills**, chosen by the deterministic orchestrator, not the model.

Status: a design proposal, accepted into the v0.7.2 refactor as a design pass. **Untested**; a replay-set measurement is the planned test.

**First raised:** 2026-12-06, by the human (ScottThurlow), who asked whether the refactor should decompose agent definition files into skills "to lower the context burden and help prevent some of the lost in the middle problems we've been seeing". Recorded as amendments 1–3 on #1643, with sequencing on #2520 and the worker half on #1644.

---

## The problem it addresses

The instructions an autonomous agent loads before doing any work have kept growing (`more-rules-more-skipped-rules.md`). On 2026-12-06:

| File | Lines |
|---|---|
| `.claude/agents/overseer.md` | 1,273 (1,009 on 2026-11-11) |
| `.claude/agents/worker.md` | 1,080 (1,049 on 2026-11-11) |
| `.claude/agents/oversight-evaluator.md` | 743 |
| `CLAUDE.md` | 550 |
| `AGENTS.md` | 477 |

The overseer alone loads about 2,300 lines before any task-specific content. The human reports agents missing rules buried mid-file, but no such case has yet been documented for an agent in this system. The nearest documented case is a human one, an analogue rather than an instance: in #1710 an operator merged a PR without seeing an escalation that sat below an Executive Summary reading "NO ACTION" (`buried-disclosure-fails-like-no-disclosure.md`). For language models, Liu et al. (2024) measured the corresponding position effect: models use information at the start and end of a long context better than information in the middle. Jaroslawicz et al. (2025) separately found that instruction-following degrades as the number of simultaneous instructions grows.

## The trap in the obvious fix

The obvious fix is progressive disclosure. Claude Code's skills keep only a short description in context and load the full body when the model judges it relevant. That cuts the always-loaded footprint. But **whether to load is the model's discretion**, and the cost of that discretion is not symmetric:
- for a **procedure** (how to resolve a merge conflict), not loading it when needed means doing the job less well, and the result is usually visible;
- for a **constraint** (never approve without an approving second review), not loading it means the rule is absent. The agent most likely to skip it is the one already drifting, and in unattended runs no one sees the skip.

So loading on demand is fail-open exactly where an oversight system can least afford it. This is the instruction-level version of `gate-on-computed-signal-not-self-reported-verdict.md`: a control whose application depends on the controlled party's own judgment is not a control.

## The proposed response (three targets)

1. **Code, for whatever is deterministic.** Step logic, eligibility, tier matrices and gating move into the orchestrator and tools. This is the general direction of v0.7.2 (`llms-belong-inside-deterministic-orchestration.md`), and the largest reduction in context.
2. **An always-loaded core, short and placed first: the invariants.** Prohibitions, the role boundary and fail-closed rules. These never become on-demand skills.
3. **Skills for situational procedures, selected deterministically.** The escalation format, the bounce relay, conflict resolution, the PR body and the decision form. The **orchestrator** chooses which skill a step needs and injects it. Selection becomes auditable and stops depending on the model.

**Deterministic steps get committed tools** (amendment 2). Every step whose result is fully determined by its inputs gets a tested Python tool, for example a GitHub read, a register parse, a range or tier computation, or fixed-format text. The agent calls the tool, and never re-implements, improvises or narrates the step. A skill is then a thin layer that says when to call the tool and how to read its output. Tools are product code: unit-tested, inside the mutation gate, indexed, and covered by an install-completeness test. This systematizes the "Use the Code, Don't Roll It Yourself" rule (`shell-as-launcher-not-logic-container.md`). Today that rule is enforced case by case, and agents still re-derive deterministic work inline.

**Costs specific to a distributed framework:**
- Skills sit outside HOS's region model for agent files (HOS-owned CORE and PACK regions, a consumer-owned PROJECT region) and outside its three-way install merge.
- An unprotected skills directory would be a back door into a protected agent's behaviour, so `.claude/skills/**` must be protected like `.claude/agents/**`.
- A shipped agent that references an unshipped skill or tool fails silently. That is the same class of bug as #2542 (consumer installs missing scripts the shipped agents call).

## How it will be tested

A **replay set**: past PR decisions whose right verdicts are known, run against the current agent file and against the split structure. It measures verdict accuracy and missed rules, overseer first. A new structure is adopted only if the measurement supports it. "Lost in the middle" in this system then becomes a number rather than an impression, and the number answers the instruction-load hypothesis of `more-rules-more-skipped-rules.md`.

## Designed for later reuse (amendment 3)

The step-to-tool inventory here covers only the worker's and overseer's agent files. The codebase-wide reuse inventory and consolidation stay deferred (#1575, #1633, and the change-time gates #1573 and #1629). The mechanisms are designed so that later work adopts them:
- a machine-readable tool registry: purpose, inputs, output contract and the steps covered;
- a step-to-tool table format;
- a reinvention detector that can later scan any code;
- recorded classification rules: what counted as deterministic, how matches were judged, and the false matches.

Prior art in this repo: #1577 (v0.8.0) already recommended Claude Code Skills for repeated procedures in agent files. It did not separate constraints from procedures, and did not address who selects a skill.

## Implications for research

1. **Instruction architecture is an oversight variable, not only a cost variable.** How a rule reaches the model (always present, loaded on demand, or applied by code) determines whether the rule is enforced. Studies of agent governance should report it alongside instruction size.
2. **Progressive disclosure needs a constraint/procedure distinction.** It is sound for procedures and fail-open for constraints. The distinction gives a test for where any rule belongs.
3. **Who selects matters more than what is loaded.** Moving skill selection from the model to deterministic orchestration keeps the context benefit and removes the discretion. It is the same move as "code decides which review dimensions are required" (#1643).
4. **Deterministic work an agent re-derives is a governance gap.** Each inline rebuild is unreviewed and may differ from the last one. A tool plus a detector turns "use the code" from a norm into something checked.

**Evidence strength:** design reasoning, the position effect measured in the literature (Liu et al., 2024), one human-reader analogue (#1710), and the measured growth of instruction size. No agent-side instance in this system is documented yet, and there is no outcome data; the replay set is the planned test.

## References

- Liu, N. F., Lin, K., Hewitt, J., Paranjape, A., Bevilacqua, M., Petroni, F., & Liang, P. (2024). Lost in the middle: How language models use long contexts. *Transactions of the Association for Computational Linguistics, 12*, 157–173. https://doi.org/10.1162/tacl_a_00638
- Jaroslawicz, D., Whiting, B., Shah, P., & Maamari, K. (2025). How many instructions can LLMs follow at once? *arXiv:2507.11538*. https://doi.org/10.48550/arXiv.2507.11538

## Related findings

- `more-rules-more-skipped-rules.md`: instruction load as an oversight risk; this finding is its structural follow-up
- `more-context-makes-llm-review-worse-not-better.md`: more context degrades LLM review
- `buried-disclosure-fails-like-no-disclosure.md`: the analogous effect for human readers (#1710)
- `llms-belong-inside-deterministic-orchestration.md`: the structural direction
- `gate-on-computed-signal-not-self-reported-verdict.md`: discretion by the controlled party is not a control
- `shell-as-launcher-not-logic-container.md`: logic belongs in committed code
- `refactor-to-reusable-is-a-quality-audit.md`: reuse work as an audit, relevant to the deferred inventory
- `prompt-resident-governance-is-unattributable.md`: prose rules are invisible to code search
