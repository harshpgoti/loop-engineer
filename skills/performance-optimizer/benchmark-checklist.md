# Benchmark checklist

Reference for Loop step 6 of `skills/performance-optimizer/SKILL.md`. Read it before you report,
commit or act on a performance number: a before and after, a regression claim, a choice between
libraries or configs, or the harness of a keep-or-revert loop (`docs/shared/keep-or-revert-loop.md`).
Answer each question from a run, not from reading the code.

## Before the first run

- Write the sentence you expect to ship, with its unit, percentile and dataset: "export p50 drops
  30% on the 60k-row fixture". Every question below tests that sentence.
- Read the timing script. Note what it times, what it counts and what it leaves out.
- Check how busy the machine is. Examples, not requirements: `uptime` and `nproc` on Linux;
  `uptime` and `sysctl -n hw.ncpu` on macOS; on Windows,
  `Get-Counter '\Processor(_Total)\% Processor Time'` and
  `(Get-CimInstance Win32_Processor).NumberOfLogicalProcessors`. If something else is running
  and cannot be stopped, interleave the two sides so both see the same noise, and say so.

## The seven questions

1. **What is the limiter?** Ask why the number is not twice as good. Name what bounds it (one
   core, disk, network, a lock, the load generator) from a profile or counters taken in a run you
   do not report, because profilers slow the work. Examples: `py-spy`, `node --cpu-prof`, `perf`
   and `strace -c` on Linux; Windows Performance Recorder (`wpr -start CPU`, then
   `wpr -stop trace.etl`) or PerfView on Windows. A guess from the source is not a limiter. If the
   load generator saturates first, you measured the load generator. If a change did not move the
   number, the limiter says why.
2. **Were both sides tuned the same?** Release builds, production flags and env, the same pools,
   batch sizes, versions and data, and caches as warm or cold as production keeps them, on every
   side. A side on defaults means you compared configurations, not implementations. A limiter
   that is a setting (a commit per row, a debug build, a missing index) marks that side untuned:
   tune it and run again before naming a winner.
3. **Does it break a limit?** Do the arithmetic: bytes per second against disk and network
   bandwidth; operations per second times the cost of one operation against the cores you have;
   the time saved against the time the changed piece took. Amdahl's law: removing a piece that is
   10% of the run makes the run at most about 11% faster (1 / 0.9). A result past a limit measured
   something else: a cache, a no-op, a bug.
4. **Did anything fail?** Count errors, non-success responses, timeouts and retries, and check
   that the outputs are correct, not just present. Rejections are fast and retries are slow, so
   both bend the timing. If the script does not count errors, add the count.
5. **Does it repeat?** At least 5 runs per side, alternating A, B, A, B, so warm-up, lazy setup,
   caches and drift favour neither side. Report the median and the range. A gap inside the
   run-to-run range is no measurable difference. When it is close, use a rank-sum test or the
   harness's own statistics.
6. **Does it matter end to end?** Measure the path a user waits on, at realistic data sizes and
   concurrency, and give the micro result as a share of it. A helper that is 1% of a request can
   save at most 1% of that request, however fast the helper gets.
7. **Did the work happen?** Confirm it ran inside the timed region: the request arrived, the rows
   were written, the bytes were read, the result was used. Lazy code (an un-iterated generator, an
   un-awaited promise, a result the JIT drops) and timeouts produce numbers for work that never
   ran. A harness prints its error count and its work count next to the timing, so every run
   answers questions 4 and 7.

## Trace artifacts

When the evidence is a capture (a CPU profile, a `.json.gz` trace, a heap snapshot, an `.etl`
file, a spindump), read the artifact as a fixed dataset; do not re-run it to look again.

- Reach a queryable shape first: load it into sqlite (or a dataframe), one row per sample, frame
  or node, then query for the frames that hold the most time and walk the call tree.
- Map the hot frame to file, symbol and line. A frame with no source mapping is not a diagnosis
  yet: resolve the symbols, or say the artifact does not carry them.
- Confirm with a paired capture: diff the before and after artifacts. Without a pair, the finding
  is the strongest hypothesis the artifact supports, not a confirmed cause.
- Parse large artifacts in a subagent and keep only the reduced finding in the main thread.

## The verdict

- Lead with one word: **faster**, **slower**, **no measurable difference**, or **inconclusive**.
- Then the number with its unit, the run count, the range and the limiter: "p95 120 ms to 96 ms,
  median of 7 runs per side, range 93-99 ms after, bound by row decoding on one core".
- The verdict is **inconclusive** when the limiter is unnamed, a side ran untuned, or questions 4
  and 7 went unchecked. Name the gap. An inconclusive or wrong-surface result is never recorded
  as a pass.
- A commit message or PR body carries one primary number. The runs, range and limiter evidence go
  in a linked notes file.

## The ballpark exception

When the user asks only for a rough figure, one run is enough. Still answer questions 4 and 7,
and say it was one run. Skip the rest unless that run looks wrong. A choice between options is
never a ballpark.

Adapted from pstack/skills/benchmark-checklist/SKILL.md, pstack/skills/principle-explain-the-number/SKILL.md and pstack/skills/poteto-mode/playbooks/{perf-issue,trace-forensics,hillclimb}.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
