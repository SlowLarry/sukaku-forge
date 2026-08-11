use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Output, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

const SOLVED: &str =
    "123456789456789123789123456214365897365897214897214365531642978642978531978531642";
const EASY: &str =
    "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79";
const SECOND_EASY: &str =
    "200080300060070084030500209000105408000000000402706000301007040720040060004010003";
const UNIQUE_RECTANGLE_TYPE_3_FIX: &str =
    "1........4.6.891...89.3...4.....5..1..7....2.6.....37..7..6......2...9.....843.5.";

fn run_rater(arguments: &[&str], input: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_sukaku-forge-rate"))
        .args(arguments)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("classic rater starts");
    child
        .stdin
        .take()
        .expect("classic rater stdin is piped")
        .write_all(input.as_bytes())
        .expect("test input is written");
    child.wait_with_output().expect("classic rater exits")
}

#[test]
fn threaded_cli_output_exactly_matches_the_default_ordered_stream() {
    let input = format!("{SOLVED}\n{EASY}\n{SECOND_EASY}\n");
    let base_arguments = ["--format=%g %r/%p/%d", "--input=-"];
    let default = run_rater(&base_arguments, &input);
    let one_thread = run_rater(
        &["--format=%g %r/%p/%d", "--input=-", "--threads=1"],
        &input,
    );
    let three_threads = run_rater(
        &["--format=%g %r/%p/%d", "--input=-", "--threads=3"],
        &input,
    );

    assert!(default.status.success());
    assert!(one_thread.status.success());
    assert!(three_threads.status.success());
    assert_eq!(one_thread.stdout, default.stdout);
    assert_eq!(three_threads.stdout, default.stdout);
    let output = String::from_utf8(default.stdout).unwrap();
    let lines = output.lines().collect::<Vec<_>>();
    assert_eq!(lines.len(), 3);
    assert!(lines[0].starts_with(SOLVED));
    assert!(lines[1].starts_with(EASY));
    assert!(lines[2].starts_with(SECOND_EASY));
}

#[test]
fn threaded_cli_does_not_wait_for_a_full_input_window_before_writing() {
    let format = format!("--format={}", "%g".repeat(120));
    let mut child = Command::new(env!("CARGO_BIN_EXE_sukaku-forge-rate"))
        .args(["--threads=2", &format])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("classic rater starts");
    let mut stdin = child.stdin.take().expect("classic rater stdin is piped");
    let stdout = child.stdout.take().expect("classic rater stdout is piped");
    let (line_sender, line_receiver) = mpsc::channel();
    let reader = thread::spawn(move || {
        let mut stdout = BufReader::new(stdout);
        let mut line = String::new();
        let result = stdout.read_line(&mut line);
        let _ = line_sender.send((result, line));
    });

    writeln!(stdin, "{SOLVED}").unwrap();
    stdin.flush().unwrap();
    let received = line_receiver.recv_timeout(Duration::from_secs(3));
    let (read_result, line) = match received {
        Ok(received) => received,
        Err(error) => {
            drop(stdin);
            let _ = child.kill();
            let _ = child.wait();
            reader.join().unwrap();
            panic!("threaded rater withheld completed output until stdin EOF: {error}");
        }
    };
    assert_eq!(read_result.unwrap(), SOLVED.len() * 120 + 1);
    assert!(line.starts_with(SOLVED));

    drop(stdin);
    let output = child.wait_with_output().expect("classic rater exits");
    reader.join().unwrap();
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
}

#[test]
fn threaded_cli_reports_the_earliest_invalid_input_line() {
    let first = ".".repeat(80);
    let second = ".".repeat(79);
    let output = run_rater(&["--threads=4"], &format!("{first}\n{second}\n"));

    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    let error = String::from_utf8(output.stderr).unwrap();
    assert!(error.contains("puzzle on input line 1"));
    assert!(error.contains("got 80"));
    assert!(!error.contains("input line 2"));
}

#[test]
fn threaded_cli_rejects_invalid_counts() {
    for argument in [
        "--threads=0",
        "--threads=",
        "--threads=many",
        "--threads=18446744073709551615",
        "--threads=999999999999999999999999999999999999999999999999",
    ] {
        let output = run_rater(&[argument], "");
        assert!(
            !output.status.success(),
            "{argument} unexpectedly succeeded"
        );
        assert!(output.stdout.is_empty());
        assert!(
            String::from_utf8(output.stderr)
                .unwrap()
                .contains("--threads"),
            "{argument} did not identify the invalid option"
        );
    }
}

#[test]
fn threads_option_does_not_change_a_positional_rating() {
    let default = run_rater(&[SOLVED], "");
    let threaded = run_rater(&["--threads=4", SOLVED], "");

    assert!(default.status.success());
    assert!(threaded.status.success());
    assert_eq!(threaded.stdout, default.stdout);
    assert_eq!(threaded.stderr, default.stderr);
}

#[test]
fn threaded_trace_exactly_matches_one_worker_and_keeps_puzzles_grouped() {
    let input = format!("{SOLVED}\n{UNIQUE_RECTANGLE_TYPE_3_FIX}\n{EASY}\n");
    let one_thread = run_rater(&["--trace", "--allow-uniqueness", "--threads=1"], &input);
    let three_threads = run_rater(&["--trace", "--allow-uniqueness", "--threads=3"], &input);

    assert!(
        one_thread.status.success(),
        "one-worker trace failed: {}",
        String::from_utf8_lossy(&one_thread.stderr)
    );
    assert!(
        three_threads.status.success(),
        "parallel trace failed: {}",
        String::from_utf8_lossy(&three_threads.stderr)
    );
    assert_eq!(three_threads.stdout, one_thread.stdout);

    let output = String::from_utf8(one_thread.stdout).unwrap();
    let results = output
        .lines()
        .filter(|line| line.starts_with("RESULT\t"))
        .collect::<Vec<_>>();
    assert_eq!(
        results,
        vec![
            "RESULT\t0.0\t0.0\t0.0\tNo solution\tNo solution\tNo solution",
            "RESULT\t7.3\t1.2\t1.2\tForcing Chain\tHidden Single\tHidden Single",
            "RESULT\t1.2\t1.2\t1.2\tHidden Single\tHidden Single\tHidden Single",
        ]
    );

    let legacy_one = run_rater(&["--trace", "--legacy-uniqueness", "--threads=1"], &input);
    let legacy_three = run_rater(&["--trace", "--legacy-uniqueness", "--threads=3"], &input);
    assert!(legacy_one.status.success());
    assert!(legacy_three.status.success());
    assert_eq!(legacy_three.stdout, legacy_one.stdout);
    assert!(
        String::from_utf8(legacy_one.stdout)
            .unwrap()
            .contains("RESULT\t8.3\t1.2\t1.2\tCell Forcing Chains")
    );
}

#[test]
fn threaded_trace_writes_only_the_successful_prefix_before_an_error() {
    let invalid = ".".repeat(80);
    let input = format!("{SOLVED}\n{invalid}\n{EASY}\n");
    let output = run_rater(&["--trace", "--threads=3"], &input);

    assert!(!output.status.success());
    assert_eq!(
        String::from_utf8(output.stdout).unwrap(),
        "RESULT\t0.0\t0.0\t0.0\tNo solution\tNo solution\tNo solution\n"
    );
    let error = String::from_utf8(output.stderr).unwrap();
    assert!(error.contains("puzzle on input line 2"));
    assert!(error.contains("got 80"));
    assert!(!error.contains("input line 3"));
}
