"""Child mode: age-appropriate prompts and safety checks for school learners (``users.grade_level`` is set).

* :mod:`app.kids.prompts`    — system prompts tailored to the grade, and the fixed replies children see.
* :mod:`asa_common.moderation` — input screening (self-harm, abuse, sexual, dangerous, personal info) and output
  checks (unsafe content, stray CJK characters from the LLM).

Adult learners (``grade_level`` is NULL) never go through this package, so their behaviour is unchanged.
"""
