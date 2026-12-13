"""Adversarial eval for the chatbot.

Run by hand behind the gate (OPENROUTER_API_KEY set AND EVAL=1):

    $env:EVAL = "1"
    python eval/run_eval.py

An ordinary ``pytest`` run never bills. ``tests/test_eval.py`` is the no-key
contract suite and uses a scripted fake model in place of OpenRouter.
"""
