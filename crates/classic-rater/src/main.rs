use std::collections::{BTreeMap, VecDeque};
use std::env;
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::panic::{self, AssertUnwindSafe};
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, OnceLock, mpsc};
use std::thread;

use sukaku_forge_classic_rater::{ClassicRater, MAX_THREADS};
use sukaku_forge_core::{ConstraintTopology, VariantConfig};
use sukaku_forge_engine::{Rating, RatingTracker, Se121Rating};

const DEFAULT_FORMAT: &str = "%r/%p/%d";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum OutputMode<'a> {
    Rating(&'a str),
    Trace,
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("error: {message}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), String> {
    let mut format = DEFAULT_FORMAT.to_owned();
    let mut format_was_explicit = false;
    let mut allow_uniqueness = false;
    let mut legacy_uniqueness = false;
    let mut trace = false;
    let mut threads = 1_usize;
    let mut positional = None;
    for argument in env::args().skip(1) {
        if argument == "--version" || argument == "-V" {
            println!("sukaku-forge-rate {}", env!("CARGO_PKG_VERSION"));
            return Ok(());
        }
        if argument == "--help" || argument == "-h" {
            println!("{}", usage());
            return Ok(());
        }
        if let Some(value) = argument.strip_prefix("--format=") {
            validate_format(value)?;
            format = value.to_owned();
            format_was_explicit = true;
            continue;
        }
        if let Some(value) = argument.strip_prefix("--threads=") {
            threads = parse_thread_count(value)?;
            continue;
        }
        if argument == "--input=-" {
            continue;
        }
        if argument == "--allow-uniqueness" {
            allow_uniqueness = true;
            continue;
        }
        if argument == "--legacy-uniqueness" {
            legacy_uniqueness = true;
            continue;
        }
        if argument == "--trace" {
            trace = true;
            continue;
        }
        if argument.starts_with('-') {
            return Err(format!("unsupported option {argument}\n{}", usage()));
        }
        if positional.replace(argument).is_some() {
            return Err(format!("only one puzzle may be supplied\n{}", usage()));
        }
    }
    validate_format(&format)?;

    if allow_uniqueness && legacy_uniqueness {
        return Err("--allow-uniqueness and --legacy-uniqueness are mutually exclusive".to_owned());
    }
    if trace && format_was_explicit {
        return Err("--format cannot be used with --trace".to_owned());
    }

    let rater = if allow_uniqueness {
        ClassicRater::new().with_uniqueness(true)
    } else if legacy_uniqueness {
        ClassicRater::new().with_legacy_uniqueness(true)
    } else {
        ClassicRater::new()
    };
    let output_mode = if trace {
        OutputMode::Trace
    } else {
        OutputMode::Rating(&format)
    };
    let stdout = io::stdout();
    let mut output = BufWriter::new(stdout.lock());
    if let Some(puzzle) = positional {
        render_and_write(&rater, &mut output, output_mode, &puzzle, None)?;
        return output
            .flush()
            .map_err(|error| format!("failed to flush stdout: {error}"));
    }

    if threads == 1 {
        let stdin = io::stdin();
        render_lines_sequential(&rater, stdin.lock(), &mut output, output_mode)?;
    } else {
        render_lines(
            &rater,
            BufReader::new(io::stdin()),
            &mut output,
            output_mode,
            threads,
        )?;
    }
    output
        .flush()
        .map_err(|error| format!("failed to flush stdout: {error}"))
}

fn render_lines<R>(
    rater: &ClassicRater,
    input: R,
    output: &mut impl Write,
    mode: OutputMode<'_>,
    threads: usize,
) -> Result<(), String>
where
    R: BufRead + Send + 'static,
{
    if threads == 1 {
        return render_lines_sequential(rater, input, output, mode);
    }
    process_lines(input, output, threads, |puzzle, line_number| {
        render_puzzle(rater, mode, puzzle, Some(line_number))
    })
}

fn render_lines_sequential(
    rater: &ClassicRater,
    input: impl BufRead,
    output: &mut impl Write,
    mode: OutputMode<'_>,
) -> Result<(), String> {
    let mut count = 0_usize;
    for (line_index, line) in input.lines().enumerate() {
        let line = line.map_err(|error| format!("failed to read stdin: {error}"))?;
        let puzzle = line.trim();
        if puzzle.is_empty() {
            continue;
        }
        render_and_write(rater, output, mode, puzzle, Some(line_index + 1))?;
        count += 1;
    }
    if count == 0 {
        return Err("stdin contained no puzzles".to_owned());
    }
    Ok(())
}

fn process_lines<R, W, F>(input: R, output: &mut W, threads: usize, rate: F) -> Result<(), String>
where
    R: BufRead + Send + 'static,
    W: Write,
    F: Fn(&str, usize) -> Result<Vec<u8>, String> + Sync,
{
    if threads == 0 {
        return Err("thread count must be at least 1".to_owned());
    }
    if threads > MAX_THREADS {
        return Err(format!("thread count cannot exceed {MAX_THREADS}"));
    }
    if threads == 1 {
        return process_lines_sequential(input, output, &rate);
    }
    process_lines_parallel(input, output, threads, &rate)
}

fn process_lines_sequential<R, W, F>(input: R, output: &mut W, rate: &F) -> Result<(), String>
where
    R: BufRead,
    W: Write,
    F: Fn(&str, usize) -> Result<Vec<u8>, String>,
{
    let mut count = 0_usize;
    for (line_index, line) in input.lines().enumerate() {
        let line = line.map_err(|error| format!("failed to read stdin: {error}"))?;
        let puzzle = line.trim();
        if puzzle.is_empty() {
            continue;
        }
        let rendered = rate(puzzle, line_index + 1)?;
        write_rendered(output, &rendered)?;
        count += 1;
    }
    if count == 0 {
        return Err("stdin contained no puzzles".to_owned());
    }
    Ok(())
}

#[derive(Debug)]
struct BatchJob {
    sequence: usize,
    line_number: usize,
    puzzle: String,
}

#[derive(Debug)]
struct BatchResult {
    sequence: usize,
    rendered: Result<Vec<u8>, String>,
}

#[derive(Debug)]
enum CoordinatorEvent {
    Completed(BatchResult),
    InputFinished {
        submitted: usize,
        error: Option<String>,
    },
    InputPanicked,
}

#[derive(Debug)]
struct JobQueue {
    state: Mutex<JobQueueState>,
    jobs_ready: Condvar,
    space_available: Condvar,
    cancelled: AtomicBool,
    capacity: usize,
}

#[derive(Debug, Default)]
struct JobQueueState {
    jobs: VecDeque<BatchJob>,
    closed: bool,
}

impl JobQueue {
    fn new(capacity: usize) -> Self {
        Self {
            state: Mutex::new(JobQueueState::default()),
            jobs_ready: Condvar::new(),
            space_available: Condvar::new(),
            cancelled: AtomicBool::new(false),
            capacity,
        }
    }

    fn push(&self, job: BatchJob) -> Result<(), BatchJob> {
        let mut state = self.state.lock().unwrap_or_else(|error| error.into_inner());
        while state.jobs.len() == self.capacity && !state.closed && !self.is_cancelled() {
            state = self
                .space_available
                .wait(state)
                .unwrap_or_else(|error| error.into_inner());
        }
        if state.closed || self.is_cancelled() {
            return Err(job);
        }
        state.jobs.push_back(job);
        self.jobs_ready.notify_one();
        Ok(())
    }

    fn pop(&self) -> Option<BatchJob> {
        let mut state = self.state.lock().unwrap_or_else(|error| error.into_inner());
        loop {
            if self.is_cancelled() {
                return None;
            }
            if let Some(job) = state.jobs.pop_front() {
                self.space_available.notify_one();
                return Some(job);
            }
            if state.closed {
                return None;
            }
            state = self
                .jobs_ready
                .wait(state)
                .unwrap_or_else(|error| error.into_inner());
        }
    }

    fn close(&self) {
        let mut state = self.state.lock().unwrap_or_else(|error| error.into_inner());
        state.closed = true;
        self.jobs_ready.notify_all();
        self.space_available.notify_all();
    }

    fn cancel(&self) {
        self.cancelled.store(true, Ordering::Release);
        let mut state = self.state.lock().unwrap_or_else(|error| error.into_inner());
        state.closed = true;
        state.jobs.clear();
        self.jobs_ready.notify_all();
        self.space_available.notify_all();
    }

    fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::Acquire)
    }
}

struct JobQueueCancellationGuard<'a>(&'a JobQueue);

impl Drop for JobQueueCancellationGuard<'_> {
    fn drop(&mut self) {
        self.0.cancel();
    }
}

fn process_lines_parallel<R, W, F>(
    input: R,
    output: &mut W,
    threads: usize,
    rate: &F,
) -> Result<(), String>
where
    R: BufRead + Send + 'static,
    W: Write,
    F: Fn(&str, usize) -> Result<Vec<u8>, String> + Sync,
{
    let maximum_in_flight = threads * 2;
    thread::scope(|scope| {
        let job_queue = Arc::new(JobQueue::new(threads));
        // Scope waits for workers after this closure exits. Cancel first even
        // when the coordinator unwinds, so no worker remains asleep in pop().
        let _queue_cancellation = JobQueueCancellationGuard(&job_queue);
        let (event_sender, event_receiver) = mpsc::channel::<CoordinatorEvent>();
        // Credits bound running, queued, and completed-but-not-emitted jobs as
        // one reorder window. A credit returns only after ordered output.
        let (credit_sender, credit_receiver) = mpsc::sync_channel(maximum_in_flight);
        for _ in 0..maximum_in_flight {
            credit_sender
                .send(())
                .expect("credit receiver exists during initialization");
        }

        for worker_index in 0..threads {
            let worker_queue = Arc::clone(&job_queue);
            let event_sender = event_sender.clone();
            if let Err(error) = thread::Builder::new()
                .name(format!("sukaku-rater-{worker_index}"))
                .spawn_scoped(scope, move || {
                    worker_loop(&worker_queue, &event_sender, rate);
                })
            {
                job_queue.cancel();
                return Err(format!(
                    "failed to start rating worker {}: {error}",
                    worker_index + 1
                ));
            }
        }

        let reader_queue = Arc::clone(&job_queue);
        let reader_events = event_sender.clone();
        // A Send-owned reader keeps a blocking next-line read from stalling
        // completed ratings. On an early terminal error its handle is safely
        // detached; queue cancellation still wakes every scoped worker.
        let reader_handle = match thread::Builder::new()
            .name("sukaku-rater-input".to_owned())
            .spawn(move || {
                // This converts unexpected panics only in unwind-enabled
                // builds; the maximum-throughput rater profile keeps abort.
                let outcome = panic::catch_unwind(AssertUnwindSafe(|| {
                    read_jobs(input, &reader_queue, &credit_receiver)
                }));
                reader_queue.close();
                match outcome {
                    Ok(Some((submitted, error))) => {
                        let _ = reader_events
                            .send(CoordinatorEvent::InputFinished { submitted, error });
                    }
                    Ok(None) => {}
                    Err(_) => {
                        let _ = reader_events.send(CoordinatorEvent::InputPanicked);
                    }
                }
            }) {
            Ok(handle) => handle,
            Err(error) => {
                job_queue.cancel();
                return Err(format!("failed to start stdin reader: {error}"));
            }
        };
        drop(event_sender);

        let mut reader_finished = false;
        let scheduler_result = (|| {
            let mut next_output = 0_usize;
            let mut pending = BTreeMap::<usize, Result<Vec<u8>, String>>::new();
            let mut input_terminal = None::<(usize, Option<String>)>;

            loop {
                if let Some((submitted, input_error)) = &input_terminal {
                    if next_output == *submitted {
                        if *submitted == 0 {
                            return Err(input_error
                                .clone()
                                .unwrap_or_else(|| "stdin contained no puzzles".to_owned()));
                        }
                        if let Some(error) = input_error {
                            return Err(error.clone());
                        }
                        return Ok(());
                    }
                }

                let event = event_receiver
                    .recv()
                    .map_err(|_| "parallel rating workers stopped before completing the batch")?;
                match event {
                    CoordinatorEvent::Completed(result) => {
                        if pending.insert(result.sequence, result.rendered).is_some() {
                            return Err(
                                "parallel rating worker returned a duplicate result".to_owned()
                            );
                        }

                        while let Some(rendered) = pending.remove(&next_output) {
                            let rendered = rendered?;
                            write_rendered(output, &rendered)?;
                            next_output += 1;
                            let _ = credit_sender.send(());
                        }
                    }
                    CoordinatorEvent::InputFinished { submitted, error } => {
                        if input_terminal.replace((submitted, error)).is_some() {
                            return Err("stdin reader returned duplicate completion".to_owned());
                        }
                        reader_finished = true;
                    }
                    CoordinatorEvent::InputPanicked => {
                        reader_finished = true;
                        return Err("stdin reader panicked while reading the batch".to_owned());
                    }
                }
            }
        })();

        job_queue.cancel();
        drop(credit_sender);
        drop(event_receiver);
        if reader_finished {
            if reader_handle.join().is_err() && scheduler_result.is_ok() {
                return Err("stdin reader panicked while shutting down".to_owned());
            }
        } else {
            drop(reader_handle);
        }
        scheduler_result
    })
}

fn read_jobs<R>(
    input: R,
    job_queue: &JobQueue,
    credit_receiver: &mpsc::Receiver<()>,
) -> Option<(usize, Option<String>)>
where
    R: BufRead,
{
    let mut submitted = 0_usize;
    for (line_index, line) in input.lines().enumerate() {
        let line = match line {
            Ok(line) => line,
            Err(error) => {
                return Some((submitted, Some(format!("failed to read stdin: {error}"))));
            }
        };
        let puzzle = line.trim();
        if puzzle.is_empty() {
            continue;
        }
        if credit_receiver.recv().is_err() || job_queue.is_cancelled() {
            return None;
        }
        let job = BatchJob {
            sequence: submitted,
            line_number: line_index + 1,
            puzzle: puzzle.to_owned(),
        };
        if job_queue.push(job).is_err() {
            return None;
        }
        submitted += 1;
    }
    Some((submitted, None))
}

fn worker_loop<F>(job_queue: &JobQueue, event_sender: &mpsc::Sender<CoordinatorEvent>, rate: &F)
where
    F: Fn(&str, usize) -> Result<Vec<u8>, String> + Sync,
{
    while let Some(job) = job_queue.pop() {
        if job_queue.is_cancelled() {
            return;
        }
        let rendered = panic::catch_unwind(AssertUnwindSafe(|| rate(&job.puzzle, job.line_number)))
            .unwrap_or_else(|_| {
                Err(format!(
                    "worker panicked while rating puzzle on input line {}",
                    job.line_number
                ))
            });
        if event_sender
            .send(CoordinatorEvent::Completed(BatchResult {
                sequence: job.sequence,
                rendered,
            }))
            .is_err()
        {
            return;
        }
    }
}

fn render_and_write(
    rater: &ClassicRater,
    output: &mut impl Write,
    mode: OutputMode<'_>,
    puzzle: &str,
    line_number: Option<usize>,
) -> Result<(), String> {
    let rendered = render_puzzle(rater, mode, puzzle, line_number)?;
    write_rendered(output, &rendered)
}

fn render_puzzle(
    rater: &ClassicRater,
    mode: OutputMode<'_>,
    puzzle: &str,
    line_number: Option<usize>,
) -> Result<Vec<u8>, String> {
    match mode {
        OutputMode::Rating(format) => rate_and_render(rater, format, puzzle, line_number),
        OutputMode::Trace => trace_and_render(rater, puzzle, line_number),
    }
}

fn rate_and_render(
    rater: &ClassicRater,
    format: &str,
    puzzle: &str,
    line_number: Option<usize>,
) -> Result<Vec<u8>, String> {
    let rating = rater.rate_text(puzzle).map_err(|error| {
        line_number.map_or_else(
            || error.to_string(),
            |line| format!("puzzle on input line {line}: {error}"),
        )
    })?;
    let mut rendered = Vec::new();
    write_formatted(&mut rendered, format, puzzle, rating)
        .map_err(|error| format!("failed to format output: {error}"))?;
    rendered.push(b'\n');
    Ok(rendered)
}

fn trace_and_render(
    rater: &ClassicRater,
    puzzle: &str,
    line_number: Option<usize>,
) -> Result<Vec<u8>, String> {
    let trace = rater.trace_text(puzzle).map_err(|error| {
        line_number.map_or_else(
            || error.to_string(),
            |line| format!("puzzle on input line {line}: {error}"),
        )
    })?;
    let topology = classic_topology();
    let mut ratings = RatingTracker::default();
    let mut rendered = Vec::new();
    for step in trace.steps() {
        let inference = step.inference();
        ratings.observe(inference);
        writeln!(
            rendered,
            "STEP\t{}\t{}\t{}\t{}",
            inference.rating(),
            inference.description(topology),
            step.values(),
            step.candidates()
        )
        .map_err(|error| format!("failed to format output: {error}"))?;
    }

    let rating = trace.rating();
    let result = ratings.result();
    debug_assert_eq!(rating.ep(), result.ep().rating());
    debug_assert_eq!(rating.ed(), result.ed().rating());
    let er_name = if rating.er() == result.er().rating() {
        result.er().name()
    } else {
        debug_assert_eq!(rating.er(), Rating::from_tenths(200));
        "Beyond solver"
    };
    writeln!(
        rendered,
        "RESULT\t{}\t{}\t{}\t{}\t{}\t{}",
        rating.er(),
        rating.ep(),
        rating.ed(),
        er_name,
        result.ep().name(),
        result.ed().name()
    )
    .map_err(|error| format!("failed to format output: {error}"))?;
    Ok(rendered)
}

fn classic_topology() -> &'static ConstraintTopology {
    static TOPOLOGY: OnceLock<ConstraintTopology> = OnceLock::new();
    TOPOLOGY.get_or_init(|| ConstraintTopology::new(VariantConfig::default()))
}

fn write_rendered(output: &mut impl Write, rendered: &[u8]) -> Result<(), String> {
    output
        .write_all(rendered)
        .map_err(|error| format!("failed to write stdout: {error}"))
}

fn parse_thread_count(value: &str) -> Result<usize, String> {
    let threads = value
        .parse::<usize>()
        .map_err(|_| format!("--threads must be a positive integer, got {value:?}"))?;
    if threads == 0 {
        return Err("--threads must be at least 1".to_owned());
    }
    if threads > MAX_THREADS {
        return Err(format!("--threads cannot exceed {MAX_THREADS}"));
    }
    Ok(threads)
}

fn validate_format(format: &str) -> Result<(), String> {
    let mut characters = format.chars();
    while let Some(character) = characters.next() {
        if character != '%' {
            continue;
        }
        let Some(token) = characters.next() else {
            return Err("format ends with an incomplete '%' token".to_owned());
        };
        if !matches!(token, '%' | 'g' | 'r' | 'p' | 'd') {
            return Err(format!("unsupported format token %{token}"));
        }
    }
    Ok(())
}

fn write_formatted(
    output: &mut impl Write,
    format: &str,
    puzzle: &str,
    rating: Se121Rating,
) -> io::Result<()> {
    let mut characters = format.chars();
    while let Some(character) = characters.next() {
        if character != '%' {
            write!(output, "{character}")?;
            continue;
        }
        match characters.next().expect("validated format") {
            '%' => output.write_all(b"%")?,
            'g' => output.write_all(puzzle.as_bytes())?,
            'r' => write!(output, "{}", rating.er())?,
            'p' => write!(output, "{}", rating.ep())?,
            'd' => write!(output, "{}", rating.ed())?,
            _ => unreachable!("validated format token"),
        }
    }
    Ok(())
}

fn usage() -> &'static str {
    "usage: sukaku-forge-rate [--format=FORMAT | --trace] [--input=-] [--threads=N]\n\
                         [--allow-uniqueness | --legacy-uniqueness] [PUZZLE81]\n\
     rates Classic 9x9 puzzles with the corrected SE 1.2.1-derived schedule\n\
     --threads=N (1..=256) rates independent stdin puzzles concurrently in input order\n\
     --trace emits grouped STEP/RESULT records and cannot be combined with --format\n\
     Unique Loops and BUG are disabled by default; --allow-uniqueness uses corrected behavior\n\
     --legacy-uniqueness restores their pristine SE 1.2.1 defects for audits only"
}

#[cfg(test)]
mod tests {
    use std::io::{self, BufReader, Cursor, Read};
    use std::sync::{Mutex, mpsc};
    use std::thread;
    use std::time::Duration;

    use super::{
        DEFAULT_FORMAT, OutputMode, parse_thread_count, process_lines, render_lines, usage,
        validate_format, write_formatted,
    };
    use sukaku_forge_classic_rater::ClassicRater;
    use sukaku_forge_engine::{Rating, Se121Rating};

    const SOLVED: &str =
        "123456789456789123789123456214365897365897214897214365531642978642978531978531642";

    struct FailingRead;

    impl Read for FailingRead {
        fn read(&mut self, _buffer: &mut [u8]) -> io::Result<usize> {
            Err(io::Error::other("injected read failure"))
        }
    }

    struct BlockingAfterLine {
        line: Cursor<Vec<u8>>,
        release: mpsc::Receiver<()>,
    }

    impl Read for BlockingAfterLine {
        fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
            let read = self.line.read(buffer)?;
            if read > 0 {
                return Ok(read);
            }
            self.release
                .recv()
                .map_err(|error| io::Error::other(error.to_string()))?;
            Ok(0)
        }
    }

    #[test]
    fn formatter_supports_the_serate_rating_tokens() {
        let rating = Se121Rating::new(
            Rating::from_tenths(89),
            Rating::from_tenths(15),
            Rating::from_tenths(12),
        );
        let mut output = Vec::new();
        write_formatted(&mut output, "%r/%p/%d %% %g", SOLVED, rating).unwrap();
        assert_eq!(
            String::from_utf8(output).unwrap(),
            format!("8.9/1.5/1.2 % {SOLVED}")
        );
        assert!(validate_format("%x").is_err());
        assert!(validate_format("trailing%").is_err());
    }

    #[test]
    fn batch_skips_blank_lines_and_preserves_input_order() {
        let rater = ClassicRater::new();
        let input = format!("\n{SOLVED}\r\n\n{SOLVED}\n");
        for threads in [1, 2] {
            let mut output = Vec::new();
            render_lines(
                &rater,
                Cursor::new(input.clone().into_bytes()),
                &mut output,
                OutputMode::Rating("%r/%p/%d"),
                threads,
            )
            .unwrap();
            assert_eq!(
                String::from_utf8(output).unwrap(),
                "0.0/0.0/0.0\n0.0/0.0/0.0\n"
            );
        }
    }

    #[test]
    fn parallel_batch_overlaps_workers_but_preserves_input_order() {
        let (release_sender, release_receiver) = mpsc::channel();
        let release_receiver = Mutex::new(release_receiver);
        let mut output = Vec::new();
        process_lines(
            "first\nsecond\n".as_bytes(),
            &mut output,
            2,
            |puzzle, line_number| {
                if line_number == 1 {
                    release_receiver
                        .lock()
                        .unwrap()
                        .recv_timeout(Duration::from_secs(2))
                        .map_err(|error| format!("second worker did not overlap: {error}"))?;
                } else {
                    release_sender.send(()).unwrap();
                }
                Ok(format!("{puzzle}\n").into_bytes())
            },
        )
        .unwrap();
        assert_eq!(String::from_utf8(output).unwrap(), "first\nsecond\n");
    }

    #[test]
    fn parallel_batch_reports_the_earliest_input_error() {
        let (release_sender, release_receiver) = mpsc::channel();
        let release_receiver = Mutex::new(release_receiver);
        let mut output = Vec::new();
        let error = process_lines(
            "first\nsecond\n".as_bytes(),
            &mut output,
            2,
            |_puzzle, line_number| {
                if line_number == 1 {
                    release_receiver
                        .lock()
                        .unwrap()
                        .recv_timeout(Duration::from_secs(2))
                        .unwrap();
                    thread::sleep(Duration::from_millis(20));
                    Err("first error".to_owned())
                } else {
                    release_sender.send(()).unwrap();
                    Err("second error".to_owned())
                }
            },
        )
        .unwrap_err();
        assert_eq!(error, "first error");
        assert!(output.is_empty());
    }

    #[test]
    fn parallel_batch_writes_only_the_successful_prefix_before_an_error() {
        let mut output = Vec::new();
        let error = process_lines(
            "first\nsecond\nthird\n".as_bytes(),
            &mut output,
            3,
            |puzzle, line_number| {
                if line_number == 2 {
                    Err("second error".to_owned())
                } else {
                    Ok(format!("{puzzle}\n").into_bytes())
                }
            },
        )
        .unwrap_err();
        assert_eq!(error, "second error");
        assert_eq!(String::from_utf8(output).unwrap(), "first\n");
    }

    #[test]
    fn parallel_batch_retains_physical_line_numbers_across_blanks() {
        let mut output = Vec::new();
        process_lines(
            "\n first \n\r\n second\n".as_bytes(),
            &mut output,
            2,
            |puzzle, line_number| Ok(format!("{line_number}:{puzzle}\n").into_bytes()),
        )
        .unwrap();
        assert_eq!(String::from_utf8(output).unwrap(), "2:first\n4:second\n");
    }

    #[test]
    fn parallel_batch_defers_a_read_error_until_prior_output() {
        let input = BufReader::new(Cursor::new(b"first\n".to_vec()).chain(FailingRead));
        let mut output = Vec::new();
        let error = process_lines(input, &mut output, 2, |puzzle, _line_number| {
            Ok(format!("{puzzle}\n").into_bytes())
        })
        .unwrap_err();
        assert!(error.contains("failed to read stdin"));
        assert!(error.contains("injected read failure"));
        assert_eq!(String::from_utf8(output).unwrap(), "first\n");
    }

    #[test]
    fn parallel_batch_prefers_a_prior_puzzle_error_to_a_read_error() {
        let input = BufReader::new(Cursor::new(b"first\n".to_vec()).chain(FailingRead));
        let mut output = Vec::new();
        let error = process_lines(input, &mut output, 2, |_puzzle, _line_number| {
            Err("first puzzle error".to_owned())
        })
        .unwrap_err();
        assert_eq!(error, "first puzzle error");
        assert!(output.is_empty());
    }

    #[test]
    fn parallel_batch_bounds_the_unemitted_window() {
        let (started_sender, started_receiver) = mpsc::channel();
        let (release_sender, release_receiver) = mpsc::channel();
        let handle = thread::spawn(move || {
            let release_receiver = Mutex::new(release_receiver);
            let mut output = Vec::new();
            let result = process_lines(
                "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n".as_bytes(),
                &mut output,
                2,
                |puzzle, line_number| {
                    started_sender.send(line_number).unwrap();
                    if line_number == 1 {
                        release_receiver.lock().unwrap().recv().unwrap();
                    }
                    Ok(format!("{puzzle}\n").into_bytes())
                },
            );
            (result, output)
        });

        let mut started = (0..4)
            .map(|_| {
                started_receiver
                    .recv_timeout(Duration::from_secs(2))
                    .expect("two-worker window starts four jobs")
            })
            .collect::<Vec<_>>();
        started.sort_unstable();
        assert_eq!(started, vec![1, 2, 3, 4]);
        assert!(
            started_receiver
                .recv_timeout(Duration::from_millis(100))
                .is_err(),
            "scheduler started work beyond twice the worker count"
        );

        release_sender.send(()).unwrap();
        let (result, output) = handle.join().unwrap();
        result.unwrap();
        assert_eq!(
            String::from_utf8(output).unwrap(),
            "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n"
        );
    }

    #[test]
    fn parallel_batch_turns_worker_panics_into_ordered_errors_when_unwinding() {
        let mut output = Vec::new();
        let error = process_lines(
            "puzzle\n".as_bytes(),
            &mut output,
            2,
            |_puzzle, _line_number| -> Result<Vec<u8>, String> { panic!("injected worker panic") },
        )
        .unwrap_err();
        assert_eq!(error, "worker panicked while rating puzzle on input line 1");
        assert!(output.is_empty());
    }

    #[test]
    fn parallel_batch_propagates_write_failures() {
        struct AlwaysFail;

        impl io::Write for AlwaysFail {
            fn write(&mut self, _buffer: &[u8]) -> io::Result<usize> {
                Err(io::Error::other("injected write failure"))
            }

            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }

        let error = process_lines(
            "puzzle\n".as_bytes(),
            &mut AlwaysFail,
            2,
            |_puzzle, _line_number| Ok(b"rating\n".to_vec()),
        )
        .unwrap_err();
        assert!(error.contains("failed to write stdout"));
        assert!(error.contains("injected write failure"));
    }

    #[test]
    fn parallel_batch_cancels_sleeping_workers_when_the_coordinator_panics() {
        struct PanicOnWrite;

        impl io::Write for PanicOnWrite {
            fn write(&mut self, _buffer: &[u8]) -> io::Result<usize> {
                panic!("injected coordinator panic");
            }

            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }

        let (release_sender, release_receiver) = mpsc::channel();
        let (finished_sender, finished_receiver) = mpsc::channel();
        let handle = thread::spawn(move || {
            let input = BufReader::new(BlockingAfterLine {
                line: Cursor::new(b"puzzle\n".to_vec()),
                release: release_receiver,
            });
            let panicked = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                process_lines(input, &mut PanicOnWrite, 2, |_puzzle, _line_number| {
                    Ok(b"rating\n".to_vec())
                })
            }))
            .is_err();
            finished_sender.send(panicked).unwrap();
        });

        let finished = finished_receiver.recv_timeout(Duration::from_secs(2));
        release_sender.send(()).unwrap();
        handle.join().unwrap();
        assert!(finished.expect("coordinator unwind must cancel sleeping workers"));
    }

    #[test]
    fn parallel_batch_rejects_empty_input_without_invoking_the_rater() {
        let mut output = Vec::new();
        let error = process_lines(
            " \n\r\n".as_bytes(),
            &mut output,
            4,
            |_puzzle, _line_number| -> Result<Vec<u8>, String> {
                panic!("blank input must not invoke the rater")
            },
        )
        .unwrap_err();
        assert_eq!(error, "stdin contained no puzzles");
        assert!(output.is_empty());
    }

    #[test]
    fn thread_count_requires_a_positive_integer() {
        assert_eq!(parse_thread_count("1").unwrap(), 1);
        assert_eq!(parse_thread_count("8").unwrap(), 8);
        assert!(parse_thread_count("0").is_err());
        assert!(parse_thread_count("").is_err());
        assert!(parse_thread_count("many").is_err());
        assert_eq!(parse_thread_count("256").unwrap(), 256);
        assert!(parse_thread_count("257").is_err());
        assert!(parse_thread_count(&usize::MAX.to_string()).is_err());
        assert!(parse_thread_count(&format!("{}0", usize::MAX)).is_err());
    }

    #[test]
    fn default_format_matches_serate() {
        assert_eq!(DEFAULT_FORMAT, "%r/%p/%d");
    }

    #[test]
    fn help_documents_output_and_uniqueness_modes() {
        let help = usage();
        assert!(help.contains("--allow-uniqueness"));
        assert!(help.contains("--legacy-uniqueness"));
        assert!(help.contains("--trace"));
        assert!(help.contains("cannot be combined with --format"));
        assert!(help.contains("disabled by default"));
        assert!(help.contains("--allow-uniqueness uses corrected behavior"));
        assert!(help.contains("defects for audits only"));
        assert!(help.contains("--threads=N"));
        assert!(help.contains("input order"));
    }
}
