#!/usr/bin/env python3
"""Focused tests for the SE 1.2.1 differential verifier's corpus schema."""

from __future__ import annotations

from contextlib import redirect_stdout
import importlib.util
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("verify-se121-oracle.py")
SPEC = importlib.util.spec_from_file_location("verify_se121_oracle", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
VERIFIER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFIER)


def corpus_document() -> dict:
    return {
        "schema_version": 2,
        "protected_cases_included": False,
        "format": "%r/%p/%d",
        "cases": [
            {
                "id": "schema-test",
                "puzzle": "." * 81,
                "expected_rating": "1.2/1.2/1.2",
            }
        ],
    }


class CorpusSchemaTests(unittest.TestCase):
    def test_schema_version_two_is_accepted(self) -> None:
        cases = VERIFIER.validate_corpus(corpus_document())
        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["id"], "schema-test")
        self.assertNotIn("expected_legacy_uniqueness_rating", cases[0])

    def test_explicit_legacy_uniqueness_rating_is_accepted(self) -> None:
        document = corpus_document()
        document["cases"][0]["expected_legacy_uniqueness_rating"] = (
            "8.3/1.2/1.2"
        )
        cases = VERIFIER.validate_corpus(document)
        self.assertEqual(
            cases[0]["expected_legacy_uniqueness_rating"],
            "8.3/1.2/1.2",
        )

    def test_invalid_legacy_uniqueness_rating_is_rejected(self) -> None:
        for invalid in (None, True, 8.3, "8.3", "8.3/1.2/1"):
            with self.subTest(expected_legacy_uniqueness_rating=invalid):
                document = corpus_document()
                document["cases"][0][
                    "expected_legacy_uniqueness_rating"
                ] = invalid
                with self.assertRaisesRegex(
                    VERIFIER.VerificationError,
                    r"invalid expected legacy uniqueness rating",
                ):
                    VERIFIER.validate_corpus(document)

    def test_missing_schema_version_is_rejected_clearly(self) -> None:
        document = corpus_document()
        del document["schema_version"]
        with self.assertRaisesRegex(
            VERIFIER.VerificationError,
            r"missing schema_version; expected 2",
        ):
            VERIFIER.validate_corpus(document)

    def test_unsupported_schema_versions_are_rejected_clearly(self) -> None:
        for unsupported in (1, 3, "2", 2.0, None):
            with self.subTest(schema_version=unsupported):
                document = corpus_document()
                document["schema_version"] = unsupported
                with self.assertRaisesRegex(
                    VERIFIER.VerificationError,
                    r"unsupported corpus schema_version .*; expected 2",
                ):
                    VERIFIER.validate_corpus(document)


class LegacyUniquenessVerificationTests(unittest.TestCase):
    def test_main_checks_only_explicit_legacy_uniqueness_cases(self) -> None:
        document = corpus_document()
        document["cases"] = [
            {
                "id": "unrelated-correction",
                "puzzle": "." * 81,
                "expected_rating": "7.3/1.2/1.2",
                "expected_oracle_rating": "8.0/1.2/1.2",
            },
            {
                "id": "legacy-uniqueness-case",
                "puzzle": "1" + "." * 80,
                "expected_rating": "7.3/1.2/1.2",
                "expected_oracle_rating": "8.3/1.2/1.2",
                "expected_legacy_uniqueness_rating": "8.3/1.2/1.2",
            },
        ]
        metadata = {
            "main_class": "diuf.sudoku.serate",
            "jar_sha256": "test-sha256",
        }
        arguments = SimpleNamespace(
            classic_rater=Path("sukaku-forge-rate"),
            oracle_jar=Path("serate.jar"),
            metadata=Path("metadata.json"),
            corpus=Path("corpus.json"),
            java="java",
            timeout=30.0,
        )
        calls = []
        oracle_results = iter(
            (["8.0/1.2/1.2"], ["8.3/1.2/1.2"])
        )

        def fake_run_rater(command, payload, expected_lines, timeout, label):
            calls.append((command, payload, expected_lines, timeout, label))
            if label.startswith("SE 1.2.1 oracle"):
                return next(oracle_results)
            if label == "Classic rater":
                return ["7.3/1.2/1.2", "7.3/1.2/1.2"]
            if label == "Classic rater (legacy uniqueness)":
                return ["8.3/1.2/1.2"]
            self.fail(f"unexpected rater label: {label}")

        output = StringIO()
        with (
            mock.patch.object(VERIFIER, "parse_args", return_value=arguments),
            mock.patch.object(
                VERIFIER, "load_document", side_effect=(metadata, document)
            ),
            mock.patch.object(VERIFIER, "verify_oracle_artifact"),
            mock.patch.object(VERIFIER, "verify_java_runtime"),
            mock.patch.object(VERIFIER, "run_rater", side_effect=fake_run_rater),
            redirect_stdout(output),
        ):
            self.assertEqual(VERIFIER.main(), 0)

        legacy_calls = [
            call
            for call in calls
            if call[4] == "Classic rater (legacy uniqueness)"
        ]
        self.assertEqual(len(legacy_calls), 1)
        command, payload, expected_lines, _, _ = legacy_calls[0]
        self.assertIn("--legacy-uniqueness", command)
        self.assertNotIn("--allow-uniqueness", command)
        self.assertEqual(payload, "1" + "." * 80 + "\n")
        self.assertEqual(expected_lines, 1)
        self.assertIn("legacy-uniqueness checks: 1", output.getvalue())
        self.assertIn("documented bug-fix deltas: 2", output.getvalue())


if __name__ == "__main__":
    unittest.main()
