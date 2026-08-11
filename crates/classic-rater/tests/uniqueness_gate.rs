use std::process::Command;

const BUG_DEPENDENT_CLASSIC: &str =
    "1.3.5..8...67.9.2.............3....7.6.......8...14..55316...7......8....7....6..";
const SOLVED: &str =
    "123456789456789123789123456214365897365897214897214365531642978642978531978531642";
const NO_CANDIDATE: &str = concat!(
    ".12345678",
    "999999999",
    "999999999",
    "999999999",
    "999999999",
    "999999999",
    "999999999",
    "999999999",
    "999999999",
);
const UNIQUE_RECTANGLE_TYPE_3_FIX: &str =
    "1........4.6.891...89.3...4.....5..1..7....2.6.....37..7..6......2...9.....843.5.";

fn run_cli(arguments: &[&str], puzzle: &str) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_sukaku-forge-rate"))
        .args(arguments)
        .arg(puzzle)
        .output()
        .expect("run sukaku-forge-rate")
}

fn rate_with_cli(arguments: &[&str], puzzle: &str) -> String {
    let output = run_cli(arguments, puzzle);
    assert!(
        output.status.success(),
        "CLI failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout).expect("CLI output must be UTF-8")
}

#[test]
fn allow_uniqueness_flag_restores_the_bug_dependent_path() {
    assert_eq!(rate_with_cli(&[], BUG_DEPENDENT_CLASSIC), "7.1/1.2/1.2\n");
    assert_eq!(
        rate_with_cli(&["--allow-uniqueness"], BUG_DEPENDENT_CLASSIC),
        "5.7/1.2/1.2\n"
    );
}

#[test]
fn legacy_uniqueness_reproduces_the_confirmed_unique_rectangle_defect() {
    assert_eq!(
        rate_with_cli(&["--allow-uniqueness"], UNIQUE_RECTANGLE_TYPE_3_FIX),
        "7.3/1.2/1.2\n"
    );
    assert_eq!(
        rate_with_cli(&["--legacy-uniqueness"], UNIQUE_RECTANGLE_TYPE_3_FIX),
        "8.3/1.2/1.2\n"
    );
}

#[test]
fn uniqueness_modes_are_mutually_exclusive() {
    let output = run_cli(
        &["--allow-uniqueness", "--legacy-uniqueness"],
        UNIQUE_RECTANGLE_TYPE_3_FIX,
    );
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    let error = String::from_utf8(output.stderr).unwrap();
    assert!(error.contains("mutually exclusive"));
    assert!(error.contains("--allow-uniqueness"));
    assert!(error.contains("--legacy-uniqueness"));
}

#[test]
fn specialized_trace_exposes_the_corrected_and_legacy_divergence() {
    let corrected = run_cli(
        &["--trace", "--allow-uniqueness"],
        UNIQUE_RECTANGLE_TYPE_3_FIX,
    );
    assert!(
        corrected.status.success(),
        "corrected trace failed: {}",
        String::from_utf8_lossy(&corrected.stderr)
    );
    let corrected = String::from_utf8(corrected.stdout).unwrap();
    let corrected_lines = corrected.lines().collect::<Vec<_>>();
    assert_eq!(corrected_lines.len(), 72);
    assert!(corrected_lines[..71].iter().all(|line| {
        let fields = line.split('\t').collect::<Vec<_>>();
        fields.len() == 5 && fields[0] == "STEP"
    }));
    assert!(
        corrected
            .contains("STEP\t4.5\tUnique Rectangle type 3: Cells r1c4,r1c6,r5c6,r5c4 on 4, 6\t")
    );
    assert!(!corrected.contains("STEP\t8.3\tCell Forcing Chains:"));
    assert_eq!(
        corrected_lines[71],
        "RESULT\t7.3\t1.2\t1.2\tForcing Chain\tHidden Single\tHidden Single"
    );

    let legacy = run_cli(
        &["--trace", "--legacy-uniqueness"],
        UNIQUE_RECTANGLE_TYPE_3_FIX,
    );
    assert!(
        legacy.status.success(),
        "legacy trace failed: {}",
        String::from_utf8_lossy(&legacy.stderr)
    );
    let legacy = String::from_utf8(legacy.stdout).unwrap();
    let chain = legacy
        .find("STEP\t8.3\tCell Forcing Chains: r6c9 ==> r6c4.4 off\t")
        .expect("legacy path reaches the 8.3 chain");
    let rectangle = legacy
        .find("STEP\t4.5\tUnique Rectangle type 3: Cells r1c4,r1c6,r5c6,r5c4 on 4, 6\t")
        .expect("legacy path eventually reaches the rectangle");
    assert!(chain < rectangle);
    assert_eq!(
        legacy.lines().last().unwrap(),
        "RESULT\t8.3\t1.2\t1.2\tCell Forcing Chains\tHidden Single\tHidden Single"
    );
}

#[test]
fn trace_rejects_an_explicit_format() {
    let output = run_cli(
        &["--trace", "--format=%r/%p/%d"],
        UNIQUE_RECTANGLE_TYPE_3_FIX,
    );
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    let error = String::from_utf8(output.stderr).unwrap();
    assert!(error.contains("--format cannot be used with --trace"));
}

#[test]
fn trace_labels_no_step_results_for_solved_and_beyond_solver_grids() {
    let solved = run_cli(&["--trace"], SOLVED);
    assert!(solved.status.success());
    assert_eq!(
        String::from_utf8(solved.stdout).unwrap(),
        "RESULT\t0.0\t0.0\t0.0\tNo solution\tNo solution\tNo solution\n"
    );

    let beyond = run_cli(&["--trace"], NO_CANDIDATE);
    assert!(beyond.status.success());
    assert_eq!(
        String::from_utf8(beyond.stdout).unwrap(),
        "RESULT\t20.0\t0.0\t0.0\tBeyond solver\tNo solution\tNo solution\n"
    );
}
