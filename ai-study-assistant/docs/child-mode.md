# Child mode and the Kids interface

Setting a **school grade** (1–12) in the profile turns on child mode for that account. Grades 1–5 open the Kids
interface. Accounts with no grade use the standard chat flow. The rules are in `app/kids/` of `services/learning` and `services/study`.

| Part | What it does |
|---|---|
| Grade-aware answers (`prompts.py`) | Sentence/length limits per grade band, warm tone, ends with a question for primary grades; Vietnamese fixed replies |
| Safety (`moderation.py`) | Questions about self-harm / abuse get a caring reply with the **111** child-protection hotline; adult or dangerous content is redirected; phone numbers / e-mail / addresses are not processed. Flagged turns are not stored. Answers are checked for unsafe content and stray CJK characters (regenerated once, then stripped). Tokens are not streamed before the check |
| Textbook library (`library.py`) | Admins add textbooks (**Textbook library** page) with grade, subject and series (bộ sách). Learners search their own documents **plus** the books of their grade and series. Lessons ("Bài 12. ...") are detected for citations |
| Homework coach (`homework.py`) | Exercises get graded hints (`💡 Gợi ý 1/3` → `2/3` → `3/3` → `✅ Lời giải`) instead of the answer. Arithmetic answers are checked with the SymPy calculator; hints that would reveal the result are replaced. Writing tasks get ideas and an outline, never a full essay. `KID_HOMEWORK_ENABLED`, `KID_HOMEWORK_HINTS` |
| Practice questions (`elo.py`) | Elo rates each child per topic and each question; sessions prefer questions the child gets right about 3 times in 4. `KID_THOMPSON_ENABLED=true` draws the ability by Thompson sampling, wider for a child with few answers. It is off by default: on simulated children (`python -m scripts.thompson_sim`) it met more different questions but chose slightly worse ones than plain Elo |
| Quiz RL (`app/rl`) | No speed term for learners; the level moves on the mean of the last 3 answers, after 3 answers at a level |

## Class tests on paper

A pupil can do a published class test on paper. The teacher prints it with **🖨 In đề (có hình)** (the Word file has no
pictures). The pupil, or the teacher for them, uploads 1–4 photos. The vision model (`VLM_*`) reads the answers in the
background, and the teacher compares them with the photo under **📷 Bài làm trên giấy**. The score is recorded only after
the teacher confirms, or the teacher can type the answers without waiting for the model.

The model is never sent the answer key. Photos are stored without metadata in MinIO and deleted
`SCHOOL_PHOTO_RETENTION_DAYS` (default 30) after the teacher's decision. `SCHOOL_PHOTO_TIMEOUT_S` (default 900) limits the
reading of one photo. Essays, handwriting practice and multi-step solutions are not supported.

## Advice per pupil after a class test

When a pupil's first attempt is graded (on screen or on paper), the teacher gets advice for that pupil under
**📊 Thống kê điểm → Gợi ý cho từng em**; the test list shows how many are new. Pupils and parents do not see it.

Code (`app/school/advice.py`) decides per learning outcome: under 50 % of the points needs support, 50–79 % is
progressing, 80 % or more is secure. The lowest level missed (M1, M2, M3) picks a class activity from
`app/school/advice_library/lop1.json`. It also flags blank answers, compares with the pupil's own earlier tests, and
never calls an outcome weak from a single question. The LLM only rewords the result in the background, without the
pupil's name; when its text fails the checks, the rule-based text stays.

The criteria and activities are a proposal: have a grade 1 teacher review them before real use. The tests do not
measure reading aloud, handwriting or attitude.

## Safety layer limits

The keyword safety layer only catches obvious cases; add a learned classifier before real children use the app.

## Evaluating child mode

```bash
# Deterministic checks only (fast, no judge model)
docker compose --profile eval run --rm ragas-eval python -m app.kids.evaluation eval/eval_set_cap1.example.jsonl --series ket_noi --no-ragas
# + RAGAS on answer rows + an "age-appropriate" judge
docker compose --profile eval run --rm ragas-eval python -m app.kids.evaluation eval/eval_set_cap1.jsonl --age-judge --tag v2
```

Each row says what should happen (`expect`: `answer` | `hint` | `abstain` | `safety:<category>`) for a given
`grade`; see the docstring of `app/kids/evaluation.py` and `eval/eval_set_cap1.example.jsonl`. The report gives
pass rates for: expected behaviour (per expectation), no answer leak in hints, Vietnamese only, sentence length
within the grade's limit, engagement question, citations — plus RAGAS scores and `age_appropriate` when judged.
By default only the textbook library is searched (`--owner-id` adds a user's own documents). The example set
assumes grade 1–5 textbooks are loaded; write your own questions from the books you loaded for real numbers.
