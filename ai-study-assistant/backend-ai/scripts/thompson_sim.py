"""Compare ways of choosing practice questions on simulated children (no database).

    python -m scripts.thompson_sim
    python -m scripts.thompson_sim --children 60 --sessions 30 --runs 20

Each simulated child has a hidden ability per topic and each question of the Toán lớp 1 bank a hidden difficulty;
answers are drawn from the logistic model of app/kids/elo.py. The real ``Bank.build_session`` picks the questions
with

* **random**   — no ratings (missed questions and weak topics still come first);
* **greedy**   — the Elo estimate itself;
* **thompson** — an ability drawn around the estimate (``elo.draw``).

Every policy meets the same children and questions. This checks the algorithm only: the children follow the very model
Elo assumes, so it says nothing about how much real children learn.
"""
import argparse
import random
import statistics
from typing import Dict, List

from app.kids import elo
from app.kids.math1 import BANK

POLICIES = ("random", "greedy", "thompson")
TARGET = 0.75
GRADE = 1
GROWTH = 0.01            # ability gained in a topic per answer
HISTORY = 500


def simulate(policy: str, seed: int, children: int, sessions: int) -> Dict[str, float]:
    world = random.Random(seed)
    topics = BANK.topics_for_grade(GRADE)
    difficulty = {it.id: world.gauss(0, 1) for t in topics for it in t.items}
    ability = {}
    for c in range(children):
        level = world.gauss(0.5, 0.8)
        for t in topics:
            ability[c, t.code] = level + world.gauss(0, 0.5)
    rng = random.Random(f"{policy}-{seed}")
    ratings = elo.Ratings()
    history: Dict[int, List[tuple]] = {c: [] for c in range(children)}
    met: Dict[int, set] = {c: set() for c in range(children)}
    chances, right = [], 0
    skills = [t.code for t in topics]
    for _ in range(sessions):
        for c in range(children):
            predict = None
            if policy == "greedy":
                predict = lambda it, c=c: ratings.predict(c, BANK.name, it.skill, it.id)   # noqa: E731
            elif policy == "thompson":
                predict = ratings.sampler(c, BANK.name, skills, rng)
            for it in BANK.build_session(GRADE, None, history[c], rng, predict=predict):
                p = elo.expected(ability[c, it.skill], difficulty[it.id])
                ok = rng.random() < p
                chances.append(p)
                right += ok
                met[c].add(it.id)
                history[c].insert(0, (it.skill, it.id, ok))
                ratings.record(c, BANK.name, it.skill, it.id, ok)
                ability[c, it.skill] += GROWTH
            del history[c][HISTORY:]
    return {
        "right": right / len(chances),
        "gap": statistics.fmean(abs(p - TARGET) for p in chances),
        "too_hard": sum(p < 0.5 for p in chances) / len(chances),
        "met": statistics.fmean(len(m) for m in met.values()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--children", type=int, default=30)
    parser.add_argument("--sessions", type=int, default=20)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args(argv)
    if min(args.children, args.sessions, args.runs) < 1:
        parser.error("--children, --sessions and --runs must be at least 1")

    print(f"{args.children} children x {args.sessions} sessions, {args.runs} runs (mean, +/- sd between runs)")
    print(f"{'policy':10} {'right':>8} {'|P-0.75|':>16} {'too hard':>17} {'questions met':>16}")
    for policy in POLICIES:
        rows = [simulate(policy, seed, args.children, args.sessions) for seed in range(args.runs)]

        def show(key: str, fmt: str) -> str:
            values = [r[key] for r in rows]
            return f"{statistics.fmean(values):{fmt}} +/- {statistics.pstdev(values):{fmt}}"

        print(f"{policy:10} {statistics.fmean(r['right'] for r in rows):8.1%} {show('gap', '.3f'):>16} "
              f"{show('too_hard', '.1%'):>17} {show('met', '.1f'):>16}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
