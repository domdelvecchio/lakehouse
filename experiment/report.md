# AI experiment results

Batches: 20261227T150336-0af354, 20261228T095456-2b8bbc. Layers: layers-v1, layers-v1-11-g2a33d12-dirty. Questions: questions.yaml@e0f3ce2445e1, questions.yaml@f788d43e8b2f.

Rescored after the run with a corrected scorer (`just experiment-rescore`; no model calls). "First scored" is the verdict given when the run was made; docs/REPORT.md gives the reasons.

| Model | Condition | Accuracy | First scored | Questions right (majority) | Consistency | Tool calls (median) | Cost per correct answer | Cost | Median time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| local (`gpt-oss-lab`) | A | 10/30 (33%) | 10/30 (33%) | 4/10 | 5/10 | 4 | $0.000 | $0.00 | 42s |
| local (`gpt-oss-lab`) | B | 26/30 (87%) | 26/30 (87%) | 8/10 | 7/10 | 2 | $0.000 | $0.00 | 38s |
| local (`gpt-oss-lab`) | C | 27/30 (90%) | 27/30 (90%) | 9/10 | 7/10 | 3 | $0.000 | $0.00 | 53s |
| small (`qwen/qwen3.6-27b`) | A | 13/30 (43%) | 8/30 (27%) | 4/10 | 7/10 | 2 | $0.020 | $0.25 | 20s |
| small (`qwen/qwen3.6-27b`) | B | 28/30 (93%) | 26/30 (87%) | 9/10 | 8/10 | 1 | $0.011 | $0.31 | 27s |
| small (`qwen/qwen3.6-27b`) | C | 30/30 (100%) | 30/30 (100%) | 10/10 | 9/10 | 1 | $0.013 | $0.39 | 26s |

## Per question (correct repeats)

| Model | Question | Kind | A | B | C |
| --- | --- | --- | --- | --- | --- |
| local | q01 | trap | 0/3 | 3/3 | 3/3 |
| local | q02 | metric | 3/3 | 3/3 | 2/3 |
| local | q03 | trap | 0/3 | 3/3 | 3/3 |
| local | q04 | entity | 2/3 | 3/3 | 3/3 |
| local | q05 | trap | 0/3 | 3/3 | 3/3 |
| local | q06 | trap | 0/3 | 3/3 | 3/3 |
| local | q07 | entity | 2/3 | 3/3 | 3/3 |
| local | q08 | metric | 0/3 | 3/3 | 1/3 |
| local | q09 | entity | 3/3 | 1/3 | 3/3 |
| local | q10 | entity | 0/3 | 1/3 | 3/3 |
| small | q01 | trap | 0/3 | 3/3 | 3/3 |
| small | q02 | metric | 3/3 (was 1/3) | 3/3 (was 1/3) | 3/3 |
| small | q03 | trap | 1/3 | 3/3 | 3/3 |
| small | q04 | entity | 3/3 (was 0/3) | 3/3 | 3/3 |
| small | q05 | trap | 0/3 | 3/3 | 3/3 |
| small | q06 | trap | 0/3 | 3/3 | 3/3 |
| small | q07 | entity | 3/3 | 3/3 | 3/3 |
| small | q08 | metric | 0/3 | 3/3 | 3/3 |
| small | q09 | entity | 3/3 | 3/3 | 3/3 |
| small | q10 | entity | 0/3 | 1/3 | 3/3 |
