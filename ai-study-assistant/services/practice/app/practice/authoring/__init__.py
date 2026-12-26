"""Multi-agent problem-authoring pipeline (runs in the background, not bound by latency).

Specialised LLM agents + one objective "tool", the SANDBOX:

    Author ──► Reference solver ──► Test designer ──► [sandbox: run the reference solution on every test]
                                                          │
    Independent solver (reads only the statement) ──► [sandbox] ──► compared with the reference solution ──► different? ──► Arbiter ──► fix
                                                          │
                                                     Reviewer ──► save as DRAFT awaiting admin approval

The orchestrator is a deterministic state machine (``pipeline.ProblemPipeline``), not an LLM: agents do not call
each other, and every "right/wrong" conclusion comes from running real code. Generated problems are always in ``draft`` state.
"""
