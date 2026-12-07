# External whole-body meshes

`.gitignore` keeps the two whole-body meshes out of Git. They are required
for the whole-body runs but travel with the cluster checkouts and the
out-of-band data copy, not with the repository.

| file | bytes | sha256 |
|---|---:|---|
| `wholebodyFine_cm.e` | 2,042,247,516 | `5a52635bf018887be191a6f4336f5b02d65dbc7dd53149d21172e0e7ac810386` |
| `wholebodyCoarse_cm.e` | 112,970,472 | `47bff86bb2f5b6d18af6d86e38090217b3ef7ecd71fbe5756a5a190b2987ea68` |

Do not force-add either file. `verify/check-repo-hygiene.py` fails when a
tracked file matches `.gitignore` or when a tracked blob exceeds 8 MiB; the
policy is "binary inputs >= 10 MiB stay external, small fixtures and
relative input symlinks stay in Git".
