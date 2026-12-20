# Design Document: Crash Report Categoriser

This document explains the four core design decisions behind the categoriser: what was chosen, what was rejected and why, and the evidence from evaluating on `labelled-sample.txt` and `reports-week1.txt`–`reports-week4.txt`.

## 1. Same Issue: How does the program decide two reports originate from the same issue?

**Chosen approach.** Each report is distilled into a root-cause fingerprint:

1. **Unwrap exception chain:** Split on `Caused by:` and take the innermost exception class and message as the root cause. When walking frames, scan from the innermost section back outward so truncated `... N more` causes still recover the throwing app frames (for example, `java.net.SocketException` wrapped inside `SyncWorker.doWork`).
2. **Filter framework and library frames:** Drop standard library and common third-party prefixes (`java.*`, `kotlin.*`, `kotlinx.*`, `android.*`, `androidx.*`, `okhttp3.*`, `okio.*`, `retrofit2.*`, `com.squareup.*`, and similar) without hardcoding any app package name. If a trace contains no app frames (for example, `JsonDataException`, `TransactionTooLargeException`, or `RecyclerView`), fall back to the root section's frames.
3. **Strip volatile values:** Remove line numbers, normalize Kotlin coroutine lambda indices (`$1` → `$<n>`), deduplicate consecutive/repeated frames, and normalize dynamic message tokens (UUIDs, URLs/query strings, file paths, ISO datetimes, slash dates, hex IDs, quoted strings, and numbers) while preserving HTTP status codes (`HTTP 401` vs `HTTP 500`).
4. **Message sensitivity and callee-owned faults:**
   - Message-sensitive exceptions (`*ApiException`, `*ParseException`, `NumberFormatException`, `JsonDataException`) and framework-only traces include the normalized message in their exact digest and require message equality during fuzzy matching. This separates `HTTP 401 /v2/me` from `HTTP 500 /v2/entries` and ISO-datetime parse failures (`SyncApi`) from slash-date parse failures (`BackupImporter`).
   - Callee-owned resource/concurrency faults (`ConcurrentModificationException`, `OutOfMemoryError`, `SQLiteDatabaseLockedException`, `StackOverflowError`) match on the same top app frame across callers (for example, `EntryCache.prune` entered from `FeedViewModel` and `SyncWorker`).

**Rejected alternatives.**
- *Exact raw stack trace or message hashing:* Fails whenever line numbers shift, UUIDs/timestamps change, or a new release alters a frame.
- *Outermost exception class only:* Collapses unrelated `RuntimeException` wrappers into one bucket while splitting wrapped root causes.
- *Always requiring full stack equality:* Splits `issue-14` (`EntryDao_Impl.insert` vs `update`), `issue-29` (`ImageLoader.readAll` / `decode` / `scale`), and `issue-37` (`EntryCache.prune`) across distinct issues.
- *Merging whenever `(exception_class, normalized_message)` matches:* Falsely merges `issue-09` and `issue-10` (`BaseFragment.getBinding` called by `ProfileFragment.onDestroyView` vs `SearchFragment.onResume`).

**Evidence.** On `labelled-sample.txt` (500 reports, 37 ground-truth issues), the categoriser achieves:

| `jaccard_threshold` | `class_jaccard` | Predicted issues | Pairwise Precision | Recall | F1 | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.3 | 0.6 | 36 | 0.9816 | 1.0000 | 0.9907 | 130 | 0 |
| 0.4 | 0.6 | 37 | 1.0000 | 1.0000 | 1.0000 | 0 | 0 |
| **0.5 (chosen)** | **0.6** | **37** | **1.0000** | **1.0000** | **1.0000** | **0** | **0** |
| 0.6–1.0 | 0.6 | 37 | 1.0000 | 1.0000 | 1.0000 | 0 | 0 |

`0.50` sits above the `0.3` false-merge cliff while remaining permissive enough for single-frame insertions (for example, `bindAuthor` added above `bindEntry` and `onBindViewHolder` yields Jaccard `2/3 = 0.67`).

## 2. Importance: How do you measure which issues hurt the most people right now?

**Chosen approach.** Each issue receives a recency-weighted, severity-adjusted score:

$$\text{score} = (10 \cdot u_{\text{curr}} + 0.5 \cdot r_{\text{curr}}) \cdot (1 + 0.5 \cdot c) + \sum_{w < \text{curr}} u_w \cdot 0.25^{\text{curr} - w}$$

where $u_w$ is distinct users in week $w$, $r_{\text{curr}}$ is report count in the current week, and $c$ is the cumulative crash ratio (`crashed: yes` / total reports). Ties break by current-week users, current-week reports, cumulative users, cumulative reports, and issue ID. Reports without a `user` field count only toward $r$.

**Rejected alternatives.**
- *Cumulative report count:* Ranks dead historical issues above active regressions and lets a single crashing device inflate priority.
- *Current-week raw report count:* Ignores breadth across users and treats caught non-fatal errors identically to hard crashes.
- *Binary active/quiet sort with no decay:* Loses ordering signal among recently quieted high-impact regressions.

**Evidence.** After ingesting weeks 1–4 (24,410 valid reports, 40 issues), all 36 active issues rank above all 4 quiet issues. A hard crash affecting 162 users in week 4 (`ISS-0024`, score `2606.9`, 100% crashed) ranks slightly above a caught non-fatal error affecting 240 users (`ISS-0007`, score `2596.8`, 0% crashed), while top user-impact crashes (`ISS-0005`, 930 latest users, score `15025.2`; `ISS-0004`, 608 latest users, score `9810.1`) cleanly lead the list.

## 3. Identity: When a new release moves or renames code, how do its reports find their existing issue?

**Chosen approach.** Every issue receives an immutable ID (`ISS-0001`, `ISS-0002`, ...) on creation. Subsequent reports run a tiered, indexed lookup before creating a new issue:

1. **Exact digest lookup** (`_exact_index`): $O(1)$ hash match on the normalized fingerprint.
2. **Callee-owned frame lookup** (`_frame_index`): Matches resource/concurrency exceptions sharing the top app frame.
3. **Null-semantics frame lookup** (`_null_index`): Matches `NullPointerException`, `UninitializedPropertyAccessException`, or null-check `IllegalArgumentException` (`Required value was null.`) sharing the exact top two app frames.
4. **Fuzzy frame-set matching** (`_frame_index`, `_class_index`): Matches candidates under the same root exception class whose deduplicated frame Jaccard is $\ge 0.50$, or class-level Jaccard is $\ge 0.60$ with at least one shared frame.
5. **Same-package rename lookup** (`_msg_index`): If the top frame changed, matches candidates sharing the same root exception class, the same package, and an identical specific normalized message ($\ge 16$ chars, excluding generic boilerplate).

Once a new variant matches an existing issue, its digest and frame set (capped at `MAX_VARIANTS_PER_ISSUE = 16`) are indexed under the original `issue_id`, so future reports from the refactored release resolve in $O(1)$.

**Rejected alternatives.**
- *Content-addressed ID recomputed from the latest trace:* Mutates issue IDs whenever code changes.
- *Unconstrained fuzzy matching without package/top-frame guards:* Over-merges unrelated exceptions in large apps (such as `BaseFragment.getBinding` across different screens).

**Evidence.** Across releases `4.1.0`–`4.4.0` in weeks 1–4, all three cross-release refactors kept their original IDs:
- `FeedAdapter.bindEntry` → `FeedAdapter.bindAuthor` + `bindEntry`: remained `ISS-0005` (`weeks 1–4: 953 / 1012 / 972 / 1046`).
- `DraftStore.autosave` → `DraftRepository.persistDraft`: remained `ISS-0007` (`weeks 1–4: 225 / 275 / 220 / 247`).
- `SyncWorker.mergeRemote` (`NullPointerException` → `IllegalArgumentException: Required value was null.`): remained `ISS-0018` (`weeks 1–4: 172 / 193 / 149 / 164`).

Meanwhile, weeks 2 and 3 correctly created only the 3 genuinely new issues (`ISS-0038` `VoiceRecorder.start`, `ISS-0039` `SubscriptionPricing.parse`, `ISS-0040` `PdfExporter.loadFonts`), giving `37 → 39 → 40 → 40` total issues with status `back` observed on `ISS-0021` (`ThemeManager.apply`) in week 3.

## 4. Scale: What breaks first if report volume grows by 1,000×?

At ~6k reports/week, ingestion takes ~2.8–3.0 s per file and the JSON state file grows by ~1.2 MB/week (4.75 MB after 4 weeks / 24,410 reports). At 1,000× (~6M reports/week, ~24M/month), the bottlenecks break in this order:

1. **In-memory JSON state and full-file rewrite (breaks first):** Loading and atomically dumping a multi-gigabyte JSON file on every `ingest` exhausts RAM and dominates latency. **Fix:** Move persistence to SQLite (single node) or PostgreSQL + object storage (multi-node), storing issues, report metadata, dedup keys, and inverted indexes as indexed tables with incremental upserts.
2. **Unbounded `seen_report_ids` and per-issue `reports`/`users` sets:** Keeping 24M+ report IDs and raw user strings in Python `set`s takes multiple gigabytes of RAM. **Fix:** Back report-ID deduplication with a partitioned index (or Bloom filter + DB primary key check), paginate stored reports externally, and approximate high-cardinality per-issue user counts with HyperLogLog if exact counts are not required.
3. **Full-file `read_text()` parsing:** Reading multi-gigabyte weekly logs into a single string spikes peak memory. **Fix:** Stream reports incrementally line by line from disk or a queue (yielding one block at a time) and batch commits.
4. **Hot-bucket fuzzy matching:** Although inverted indexes (`_exact_index`, `_frame_index`, `_class_index`, `_msg_index`) already eliminate global $O(N_{\text{issues}})$ scans, a hot framework class (e.g., `RecyclerView`) can still create a wide candidate bucket. **Fix:** Bound candidate checks by posting-list size or use MinHash/LSH over frame n-grams, and keep only the top-$K$ representative frame variants per issue (already capped at 16).
