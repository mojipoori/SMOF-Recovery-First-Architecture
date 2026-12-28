# SMOF — Recovery-First Symbolic Mathematics Orchestration Framework

**SMOF** is an experimental, Python-orchestrated multi-agent framework for solving mathematical problems through a combination of LLM-based reasoning, executable Python, symbolic/numerical tools, independent checking, and recovery-driven workflow control.

Its central idea is simple: **a failed step should inform what the system does next, not automatically end the attempt.** SMOF therefore treats recovery as a core part of the architecture rather than as an exception-handling add-on.

> SMOF is a research-oriented framework under active development. The examples below demonstrate specific successful runs; they do not establish general mathematical reliability or superiority over a single-agent model.

## Why a recovery-first design?

A multi-step mathematical workflow can fail for different reasons: an unclear problem interpretation, an incomplete plan, unavailable documentation, invalid generated code, an execution error, an inconclusive verifier, or a rejected answer. Repeating the same step is not necessarily a useful response to all of these failures.

SMOF is designed around three principles:

1. **Separate responsibilities.** Problem understanding, planning, implementation, execution, verification, review, and answer construction are distinct responsibilities with explicit hand-offs.
2. **Make failures actionable.** A recovery controller uses the current state and failure context to select a useful next step. The LLM Recovery Strategist proposes a route; a deterministic Python fallback handles unavailable or invalid strategy decisions.
3. **Preserve continuity.** A persistent `AgentState` and an outer Python orchestrator retain the problem, intermediate artifacts, workflow status, next destination, and recovery history across agent invocations.

### What “Recovery-First” means

“First” does not mean that recovery runs before ordinary problem solving. It means **recovery is a first-class architectural concern from the beginning**. The system is designed to continue through a different agent or approach when a step fails or is rejected, rather than treating the first failure as the end of the workflow.

The outer orchestrator invokes one selected LangGraph agent node at a time, persists its result, and then decides what runs next. This avoids relying on one indefinitely expanding LangGraph cycle or a global workflow-attempt cap. It does **not** mean unbounded execution: per-process timeouts and output limits remain, and the workflow can pause for user clarification, be interrupted, or stop when explicit provider quota/credit exhaustion is detected.

## 1. The normal problem-solving path

The normal route moves from problem understanding to implementation, execution, checking, review, and answer construction. Documentation retrieval is optional: it is used when external API or library details could help the implementation.

```mermaid
flowchart TD
    U["User: Mathematical Problem"]
    O["Python Orchestrator"]
    A["1. Problem Analyzer"]
    P["2. Implementation Planner"]
    D["3. Documentation Search (Optional)"]
    G["4. Code Generator"]
    E["5. Python Executor"]
    V["6. Independent Verifier"]
    R["7. Code Reviewer"]
    C{"8. Acceptance Contract"}
    AN["9. Answer Generator"]
    DONE(["Completed"])

    U --> O
    O --> A --> O
    O --> P --> O
    O --> D --> O
    O --> G --> O
    O --> E --> O
    O --> V --> O
    O --> R --> O
    O --> C
    C -->|Accepted| O
    O --> AN --> O
    O --> DONE
```

Each agent returns its result to the orchestrator. The orchestrator—not an agent-to-agent conversation—controls the next transition. The chart shows the nominal route; optional retrieval and recovery decisions can change the path for a particular problem.

## 2. Failure is a routing decision

A failure or rejection enters the recovery path. The Recovery Controller asks the LLM Recovery Strategist to choose the next useful destination. If the strategy is unavailable or does not satisfy the expected decision contract, a deterministic Python fallback selects a route.

```mermaid
flowchart TD
    FAIL["Agent Failure / Rejection"] --> O["Orchestrator"]
    O --> RC["Recovery Controller"]
    RC --> RS["LLM Recovery Strategist"]
    RS -->|"Valid Decision"| CHOOSE["Select Recovery Target"]
    RS -->|"Invalid / Unavailable"| FB["Python Deterministic Fallback"]
    FB --> CHOOSE

    CHOOSE --> A["Problem Analyzer"]
    CHOOSE --> P["Implementation Planner"]
    CHOOSE --> D["Documentation Search"]
    CHOOSE --> G["Code Generator"]
    CHOOSE --> V["Independent Verifier"]
    CHOOSE --> R["Code Reviewer"]
    CHOOSE --> E["Python Executor"]
    CHOOSE --> ALT["Alternative Code Generator"]
    ALT --> E
```

Recovery is intended to be **cause-aware**, not a blind retry loop. For example, a code-generation failure may call for a revised plan or an alternative implementation; a verifier contract failure may require fixing the representation or verification method rather than asking the same verifier to repeat the same task. The run observations below show that this routing policy is still being refined.

## 3. System architecture

The architecture brings the solving pipeline, recovery control, model/tool services, persistent state, and run observability under one outer orchestration loop.

```mermaid
flowchart TB
    USER([User submits a math problem]) --> MAIN["main.py<br/>Session and problem entry point"]
    MAIN --> ORCH["Python Orchestrator<br/>run_until_terminal()"]
    ORCH <--> STATE[("Persistent AgentState<br/>problem • artifacts • status<br/>next_node • recovery history")]
    ORCH --> SELECT["Read next_node / select agent"]
    SELECT --> INVOKE["Invoke LangGraph<br/>one selected agent node"]
    INVOKE -. "dispatch" .-> ANALYZER

    subgraph PIPELINE["Problem-solving agents"]
        direction TB
        ANALYZER["Problem Analyzer"] --> PLANNER["Implementation Planner"]
        PLANNER -->|"when useful"| DOCS["Context7 Documentation Search<br/>(optional)"]
        PLANNER -->|"otherwise"| GENERATOR["Code Generator"]
        DOCS --> GENERATOR["Code Generator"]
        GENERATOR --> EXECUTOR["Python Executor<br/>per-process timeout and output limits"]
        EXECUTOR --> VERIFIER["Independent Verifier"]
        VERIFIER --> REVIEWER["Code Reviewer<br/>blind / contextual assessment"]
        REVIEWER --> CONTRACT{"Acceptance contract satisfied?"}
        CONTRACT -->|Yes| ANSWER["Answer Generator"]
        ALT["Alternative Code Generator<br/>independent implementation approach"] --> EXECUTOR
    end

    INVOKE -. "may dispatch selected node" .-> PLANNER
    INVOKE -. "may dispatch selected node" .-> DOCS
    INVOKE -. "may dispatch selected node" .-> GENERATOR
    INVOKE -. "may dispatch selected node" .-> EXECUTOR
    INVOKE -. "may dispatch selected node" .-> VERIFIER
    INVOKE -. "may dispatch selected node" .-> REVIEWER
    INVOKE -. "may dispatch alternative approach" .-> ALT

    CONTRACT -->|No / inconclusive| RECOVERY
    EXECUTOR -. "execution failure" .-> RECOVERY
    DOCS -. "retrieval failure" .-> RECOVERY
    VERIFIER -. "failed / invalid report" .-> RECOVERY
    REVIEWER -. "stop / rejection" .-> RECOVERY

    subgraph RECOVERY_CONTROL["Recovery and failure control"]
        direction TB
        RECOVERY["Recovery Controller"] --> STRATEGIST["LLM Recovery Strategist"]
        STRATEGIST -->|"valid decision"| TARGET["Choose recovery destination"]
        STRATEGIST -->|"unavailable / invalid"| FALLBACK["Deterministic Python fallback"]
        FALLBACK --> TARGET
    end
    TARGET -. "sets next_node" .-> ORCH
    RECOVERY -. "records failure and recovery reason" .-> STATE

    subgraph SERVICES["Model runtime and tools"]
        direction TB
        RUNTIME["Model Runtime<br/>per-agent model selection"]
        REQUESTY["Requesty API"]
        LOCAL["Local Qwen backend<br/>(when configured)"]
        RUNTIME --> REQUESTY
        RUNTIME --> LOCAL
        TOOLS["Allow-listed agent tools"]
        SYMBOLIC["Symbolic / numerical tools"]
        CONTEXT["Documentation retrieval"]
        TOOLS --> SYMBOLIC
        TOOLS --> CONTEXT
    end
    ANALYZER -. "model request" .-> RUNTIME
    PLANNER -. "model request" .-> RUNTIME
    GENERATOR -. "model request" .-> RUNTIME
    VERIFIER -. "model request" .-> RUNTIME
    REVIEWER -. "model request" .-> RUNTIME
    STRATEGIST -. "model request" .-> RUNTIME
    DOCS -. "retrieval" .-> CONTEXT

    subgraph OBSERVABILITY["Observability and run artifacts"]
        direction TB
        TERMINAL["Terminal output<br/>progress • routes • errors"]
        SESSION["Session log"]
        RUNLOG["Per-problem console log"]
        CALLS["llm_calls.jsonl<br/>model • usage • latency • call metadata"]
        RESULTS["result.json / CSV<br/>final state and run summary"]
        REASONING["Provider-emitted reasoning fields<br/>only when supplied by the provider"]
        TERMINAL --> SESSION
        TERMINAL --> RUNLOG
    end
    MAIN -. "starts session logging" .-> TERMINAL
    ORCH -. "step and route events" .-> TERMINAL
    RUNTIME -. "call metadata" .-> CALLS
    RUNTIME -. "reasoning stream, if available" .-> REASONING
    REASONING -. "streamed when available" .-> TERMINAL
    STATE -. "run state" .-> RESULTS
    ANSWER --> COMPLETE([Completed])
    COMPLETE --> RESULTS

    subgraph TERMINAL_STATES["Pause and terminal states"]
        direction LR
        EXHAUSTED(["requesty_exhausted<br/>explicit quota / credit exhaustion"])
        PAUSED(["awaiting_user<br/>clarification required"])
        INTERRUPTED(["interrupted<br/>user interruption"])
    end
    MAIN -. "clarification needed" .-> PAUSED
    MAIN -. "keyboard interrupt" .-> INTERRUPTED
    INVOKE -. "provider/API failure" .-> CLASSIFY{"Provider error classification"}
    CLASSIFY -->|"explicit quota / credits exhausted"| EXHAUSTED
    CLASSIFY -->|"retryable / other failure"| RECOVERY

    classDef entry fill:#e8f1ff,stroke:#3867a8,color:#142b49;
    classDef agent fill:#eef7f0,stroke:#43835a,color:#173d25;
    classDef recovery fill:#fff3df,stroke:#b77a21,color:#52350d;
    classDef state fill:#f0edff,stroke:#7662b3,color:#30245a;
    classDef service fill:#edf5f7,stroke:#4d8794,color:#173b42;
    classDef terminal fill:#f4f4f4,stroke:#666,color:#222;
    class USER,MAIN,ORCH,SELECT,INVOKE entry;
    class ANALYZER,PLANNER,DOCS,GENERATOR,EXECUTOR,VERIFIER,REVIEWER,ANSWER,ALT agent;
    class RECOVERY,STRATEGIST,FALLBACK,TARGET recovery;
    class STATE state;
    class RUNTIME,REQUESTY,LOCAL,TOOLS,SYMBOLIC,CONTEXT service;
    class COMPLETE,EXHAUSTED,PAUSED,INTERRUPTED terminal;
```

### Main components and responsibilities

| Component | Responsibility |
|---|---|
| **Python Orchestrator** | Owns workflow continuation, selects `next_node`, invokes one agent node, and persists the resulting state. |
| **Problem Analyzer** | Interprets the mathematical task, identifies assumptions, variables, constraints, and expected output. |
| **Implementation Planner** | Turns the analysis into a proposed solution strategy, implementation steps, and tool choices. |
| **Context7 Documentation Search** | Optionally retrieves relevant API/library documentation for implementation decisions. |
| **Code Generator** | Converts the plan and available evidence into executable Python code. |
| **Python Executor** | Runs generated code and captures execution status, output, errors, timing, and related metadata. Process timeouts and output limits apply. |
| **Independent Verifier** | Attempts to derive or check a candidate result independently of the generated program, then compares results where a suitable symbolic/numeric comparison is available. It can return `VERIFIED`, `FAILED`, or `INCONCLUSIVE`. |
| **Code Reviewer** | Reviews the implementation and evidence. The review process can include a blind assessment and a contextual assessment. |
| **Acceptance Contract** | Determines whether the available checks and review evidence are sufficient to proceed to answer generation. |
| **Answer Generator** | Produces the final response from the accepted result and supporting evidence. |
| **Recovery Controller** | Converts failures, rejections, and inconclusive outcomes into a new workflow destination. |
| **LLM Recovery Strategist** | Proposes the next agent/action based on the failure context and current state. |
| **Deterministic Python fallback** | Supplies a predictable recovery route when the LLM strategy is unavailable or invalid. |
| **Alternative Code Generator** | Attempts a materially different implementation route instead of merely repeating the original generation step. |

### Runtime, tools, and observability

- **Model runtime:** supports per-agent model selection and routing through Requesty or a configured local backend such as Qwen.
- **Tools:** agents use allow-listed tools, which can include symbolic/numerical operations and documentation retrieval.
- **Run artifacts:** terminal progress and errors, session logs, per-problem console logs, `llm_calls.jsonl` for model/call metadata, and `result.json` / CSV summaries make runs inspectable.
- **Reasoning visibility:** logs can contain reasoning fields explicitly emitted by a provider. They cannot expose a model's hidden internal computations when the provider does not supply them.
- **Provider failures:** explicit quota/credit exhaustion is distinguished from retryable or other failures; the latter can be sent through recovery.

## 4. Early experimental observations

Two runs on 28 December 2026 provide useful case studies. They are **qualitative observations**, not a benchmark, and the problems differ in difficulty.

### A. Harder integral: recovery was exercised, verification was not conclusive

The system reached a solution through a multi-stage reasoning and recovery process. The generated mathematical route reduced the integral to a harmonic-number series:

$$
I=-\sum_{n=1}^{\infty}\frac{H_n}{n^4}
  =\zeta(2)\zeta(3)-3\zeta(5)
  =\frac{\pi^2\zeta(3)}{6}-3\zeta(5).
$$

The run contained **20 stages and 3 recovery cycles**. Context7 failed twice with HTTP 400. The Independent Verifier returned `INCONCLUSIVE` because the structured result did not fit its supported representation. The recovery strategy also selected the verifier again without first resolving the underlying contract/representation problem. The final answer was accepted through reasoned review rather than a successful independent verification.

**What this demonstrated:** the orchestrator preserved state and continued through failures; the LLM/Python combination produced a mathematical candidate and evaluated it numerically; recovery was operational. **What it exposed:** a verifier-interface weakness, repeated recovery choices, and the risk of treating reviewer acceptance as equivalent to independent verification.

### B. Medium-difficulty integral: the normal path reached `VERIFIED`

For

$$
I=\int_0^1 x\ln(1+x)\,dx,
$$

the system returned

$$
\boxed{I=\frac14}.
$$

The run completed the **8/8 main stages**, with no recovery cycle. The run-specific observations are summarized from `logs/smof_session_20261228_191307_012588.log`. Documentation search retrieved 22 SymPy documentation snippets. The generated Python calculation returned `1/4`; the Independent Verifier derived the same candidate from the original integral and reported `VERIFIED` after symbolic comparison; the reviewer accepted the result based on `VERIFIED_RESULT`.

This is a meaningful improvement over the harder run's inconclusive verifier result, but it is not a formal proof. The generator and verifier used the same model/backend, and both followed integration by parts, so their reasoning was not fully diverse. Symbolic equivalence checking validates the compared expressions, not every mathematical inference that produced them. The 22 retrieved snippets also show successful retrieval, not necessarily optimal relevance or ranking.

### What these runs do—and do not—show

Together, the examples show that SMOF can execute a coordinated multi-agent workflow, combine LLM mathematical reasoning with Python computation, recover from some failures, and sometimes obtain an independent verification result. They do **not** show that every recovery route is effective, that alternative generation is reliable, or that SMOF outperforms a single-agent model. No controlled single-agent baseline or systematic benchmark has been completed yet.

## 5. Current research priorities

The next stage is focused less on adding agents and more on strengthening the contracts and evidence that connect them.

1. **Strengthen the Independent Verifier.** Support structured symbolic outputs and richer derivations; distinguish an unsupported representation from a mathematical failure; require an explicit verification method and evidence.
2. **Introduce a Mathematical Evidence Ledger.** Track each mathematical claim, its source agent, derivation/evidence, verification status, and unresolved contradictions. A generated claim should not silently become an accepted fact.
3. **Make recovery more cause-aware.** Record why a route was selected, detect unproductive repeated destinations, and change the task or method before retrying the same agent.
4. **Separate levels of confidence.** Distinguish derived, executed, numerically checked, independently verified, and formally proved results. These labels should not be treated as interchangeable.
5. **Test diversity and disagreement.** Evaluate different models, backends, and mathematical methods for generation and verification, especially on problems where a shared reasoning error is plausible.
6. **Run controlled comparisons.** Compare SMOF with a single-agent baseline on the same problem set, with matched models, tools, and resource budgets. Measure correctness, independently verified correctness, false acceptance/rejection, recovery effectiveness, token usage, latency, and execution cost.

## 6. Scope and current status

SMOF is an evolving orchestration and experimentation framework—not yet a general-purpose mathematical proof assistant. Its current value is in making a multi-stage solving process explicit, inspectable, and recoverable. The central research question is whether stronger evidence contracts, more independent verification, and better recovery decisions can make that process more reliable than a single-agent approach under comparable conditions.

Contributions, issue reports, and reproducible evaluation cases are welcome.
