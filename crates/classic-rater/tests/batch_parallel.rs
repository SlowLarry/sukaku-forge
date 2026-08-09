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
