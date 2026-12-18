# ICD-10 matcher tuning (5-fold CV on training rows only)

Rows: 849 · folds stratified by code · seed 42. The held-out test split and the acceptance cases are not used here.

## Grid (sorted)

| stemmer | w_word | w_char | w_fuzz | top_m | CV top-1 | CV top-3 |
|---|---:|---:|---:|---:|---:|---:|
| snowball | 0.45 | 0.45 | 0.1 | 3 | 0.936 | 0.987 |
| light | 0.45 | 0.45 | 0.1 | 3 | 0.935 | 0.987 |
| light | 0.5 | 0.5 | 0.0 | 3 | 0.934 | 0.987 |
| snowball | 0.5 | 0.5 | 0.0 | 3 | 0.933 | 0.987 |
| snowball | 0.4 | 0.4 | 0.2 | 3 | 0.931 | 0.987 |
| light | 0.4 | 0.4 | 0.2 | 3 | 0.931 | 0.985 |
| light | 0.6 | 0.3 | 0.1 | 3 | 0.929 | 0.989 |
| snowball | 0.6 | 0.3 | 0.1 | 3 | 0.929 | 0.987 |
| snowball | 0.6 | 0.3 | 0.1 | 5 | 0.923 | 0.984 |
| snowball | 0.5 | 0.5 | 0.0 | 5 | 0.922 | 0.985 |
| light | 0.5 | 0.5 | 0.0 | 5 | 0.922 | 0.982 |
| light | 1.0 | 0.0 | 0.0 | 5 | 0.922 | 0.980 |
| light | 0.6 | 0.3 | 0.1 | 5 | 0.921 | 0.984 |
| light | 0.45 | 0.45 | 0.1 | 5 | 0.920 | 0.980 |
| snowball | 0.4 | 0.4 | 0.2 | 1 | 0.919 | 0.986 |
| snowball | 1.0 | 0.0 | 0.0 | 5 | 0.919 | 0.982 |
| snowball | 1.0 | 0.0 | 0.0 | 3 | 0.919 | 0.980 |
| snowball | 0.5 | 0.5 | 0.0 | 1 | 0.918 | 0.982 |
| snowball | 0.45 | 0.45 | 0.1 | 5 | 0.918 | 0.982 |
| light | 0.4 | 0.4 | 0.2 | 5 | 0.918 | 0.979 |
| light | 0.45 | 0.45 | 0.1 | 1 | 0.916 | 0.988 |
| light | 0.4 | 0.4 | 0.2 | 1 | 0.916 | 0.987 |
| light | 1.0 | 0.0 | 0.0 | 3 | 0.916 | 0.982 |
| snowball | 0.4 | 0.4 | 0.2 | 5 | 0.916 | 0.981 |
| snowball | 0.45 | 0.45 | 0.1 | 1 | 0.915 | 0.987 |
| light | 0.0 | 1.0 | 0.0 | 3 | 0.915 | 0.972 |
| snowball | 0.0 | 1.0 | 0.0 | 3 | 0.915 | 0.972 |
| light | 0.5 | 0.5 | 0.0 | 1 | 0.914 | 0.982 |
| snowball | 0.6 | 0.3 | 0.1 | 1 | 0.914 | 0.978 |
| light | 0.0 | 1.0 | 0.0 | 1 | 0.914 | 0.976 |
| snowball | 0.0 | 1.0 | 0.0 | 1 | 0.914 | 0.976 |
| light | 0.6 | 0.3 | 0.1 | 1 | 0.913 | 0.981 |
| light | 0.0 | 1.0 | 0.0 | 5 | 0.906 | 0.967 |
| snowball | 0.0 | 1.0 | 0.0 | 5 | 0.906 | 0.967 |
| snowball | 1.0 | 0.0 | 0.0 | 1 | 0.903 | 0.976 |
| light | 1.0 | 0.0 | 0.0 | 1 | 0.896 | 0.978 |
| light | 0.5 | 0.5 | 0.0 | 10 | 0.892 | 0.974 |
| snowball | 0.5 | 0.5 | 0.0 | 10 | 0.892 | 0.974 |
| light | 0.45 | 0.45 | 0.1 | 10 | 0.892 | 0.973 |
| snowball | 0.45 | 0.45 | 0.1 | 10 | 0.889 | 0.974 |
| snowball | 0.6 | 0.3 | 0.1 | 10 | 0.888 | 0.976 |
| light | 0.6 | 0.3 | 0.1 | 10 | 0.887 | 0.975 |
| light | 0.4 | 0.4 | 0.2 | 10 | 0.887 | 0.972 |
| snowball | 1.0 | 0.0 | 0.0 | 10 | 0.887 | 0.971 |
| light | 1.0 | 0.0 | 0.0 | 10 | 0.886 | 0.969 |
| snowball | 0.4 | 0.4 | 0.2 | 10 | 0.881 | 0.973 |
| light | 0.0 | 1.0 | 0.0 | 10 | 0.875 | 0.965 |
| snowball | 0.0 | 1.0 | 0.0 | 10 | 0.875 | 0.965 |

## Softmax temperature (negative log-likelihood, lower is better)

| T | NLL |
|---:|---:|
| 0.01 | 0.323 |
| 0.02 | 0.224 |
| 0.03 | 0.236 |
| 0.05 | 0.382 |
| 0.08 | 0.730 |
| 0.12 | 1.192 |

**Selected:** stemmer=light, w_word=0.45, w_char=0.45, w_fuzz=0.1, top_m=3, temperature=0.02  
Configurations within 0.002 of the best CV top-1 (about 2 of 849 rows) are treated as tied. Ties go to (1) using all three signals, because the spec requires TF-IDF blended with RapidFuzz, then (2) the dependency-free light stemmer, then (3) higher top-3.
