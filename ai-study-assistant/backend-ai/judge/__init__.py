"""Judge service: runs UNTRUSTED code (submissions, AI-written solutions/generators) in a sandbox.

This package is deliberately SELF-CONTAINED — it imports nothing from ``app`` — so the ``Dockerfile.judge`` image only needs to copy the
``judge/`` directory (no DB secrets, no AI models). The backend calls it over HTTP (``app.practice.judge_client``);
in test/dev without nsjail, the backend imports ``judge.runner`` directly with the ``subprocess`` runner.

The judge ONLY runs code and reports raw results (OK/TLE/MLE/RE/OLE + stdout). Comparing answers, producing the verdict and diagnosis
live in the backend (``app.practice.checker`` / ``app.practice.diagnosis``) so the judge stays simple and easy to verify.
"""
