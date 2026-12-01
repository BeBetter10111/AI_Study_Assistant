"""Code practice — a study mode of the assistant that shares the AI core: problem bank, sandboxed judging, error diagnosis
+ laddered hints grounded in the learner's documents (RAG, ``materials``), RL-adjusted level (``level``),
streak / badges, and the multi-agent problem-generation pipeline (``app.practice.authoring``).

Principle: everything evaluative (verdict, streak, badges, level) is deterministic, verifiable code.
The LLM is only used to PHRASE hints and DRAFT problems — its output always goes through checks (sandbox, guard) before use.
"""
