"""
Unit tests for the operational facts (fact_pipeline_run and
fact_source_collection).

No database, ADLS or network is used. The warehouse loader is exercised
against an in-memory fake SQLAlchemy connection that simulates the real
dimensions, both primary keys and the run_id foreign key.

Run from the project root:

    python -m unittest test_operational_facts -v
    python -m pytest test_operational_facts.py -v
"""

import contextlib
import io
import re
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from pipeline.egypt_media_vault.orchestration import (
    operational_facts,
    pipeline as pipeline_module,
)
from pipeline.egypt_media_vault.orchestration.ingestion import run_scraping
from pipeline.egypt_media_vault.orchestration.models import (
    PipelineResults,
    SourceStats,
)
from pipeline.egypt_media_vault.orchestration.operational_facts import (
    build_operational_facts,
    derive_run_status,
    run_operational_fact_loading,
)
from pipeline.egypt_media_vault.orchestration.run_context import (
    create_pipeline_results,
)
from pipeline.egypt_media_vault.warehouse.operational_fact_loader import (
    OUTCOME_FAILED_SCRAPING,
    OUTCOME_SUCCEEDED,
    PipelineRunFact,
    SourceCollectionFact,
    load_operational_facts,
)


UTC = timezone.utc
START = datetime(2026, 11, 21, 10, 0, 0, tzinfo=UTC)
END = datetime(2026, 11, 21, 10, 5, 30, tzinfo=UTC)

SOURCE_IDS = ["youm7", "almasryalyoum", "masrawy"]


def quiet():
    """Silence the stages' progress printing."""
    return contextlib.redirect_stdout(io.StringIO())


# =====================================================================
# Helpers
# =====================================================================


def make_results(**overrides) -> PipelineResults:
    results = PipelineResults()
    results.run_id = "20261121T100000_000000Z_abcd1234"
    results.started_at = START
    results.finished_at = END
    results.configured_sources = list(SOURCE_IDS)

    for name, value in overrides.items():
        setattr(results, name, value)

    return results


def succeeded_stats(scraped=5, rejected=0, duplicates=0) -> SourceStats:
    return SourceStats(
        scraped=scraped,
        rejected=rejected,
        duplicates=duplicates,
        attempt_count=1,
        scrape_succeeded=True,
    )


def failed_stats(error="youm7: TimeoutError: boom") -> SourceStats:
    return SourceStats(
        attempt_count=1,
        scrape_succeeded=False,
        scrape_error=error,
        errors=[error],
    )


class FakeConnection:
    """
    In-memory stand-in for a SQLAlchemy connection.

    Dispatches on the SQL text. It simulates the dimensions, the primary
    keys of both fact tables and the fact_source_collection.run_id foreign
    key. Every write is appended to self.writes in order.
    """

    def __init__(self):
        self.dates = {
            date(2026, 11, 20): 20261120,
            date(2026, 11, 21): 20261121,
            date(2026, 11, 22): 20261122,
        }
        self.source_keys = {
            "youm7": 11,
            "almasryalyoum": 12,
            "masrawy": 13,
        }
        self.run_statuses = {
            "Success": 1,
            "Partial": 2,
            "Failed": 3,
            "Missed": 4,
        }
        self.outcomes = {
            ("Succeeded", "Not applicable"): 1,
            ("Failed", "Scraping"): 2,
            ("Failed", "Validation"): 3,
        }
        self.runs = {}
        self.sources = {}
        self.writes = []

    @staticmethod
    def _rows(row):
        return SimpleNamespace(fetchone=lambda: row)

    def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        params = params or {}

        # Every :placeholder must be bound, and every bound name used.
        placeholders = set(re.findall(r"(?<![:\w]):(\w+)", sql))
        assert placeholders == set(params), (
            f"Bind parameter mismatch: SQL uses {sorted(placeholders)}, "
            f"parameters are {sorted(params)}"
        )

        if sql.startswith("SELECT"):
            return self._select(sql, params)

        if sql.startswith("INSERT INTO dbo.fact_pipeline_run"):
            run_id = params["run_id"]
            assert run_id not in self.runs, "PK violation: fact_pipeline_run"
            self.runs[run_id] = dict(params)
            self.writes.append(("insert_run", run_id))
            return self._rows(None)

        if sql.startswith("UPDATE dbo.fact_pipeline_run"):
            self.runs[params["run_id"]].update(params)
            self.writes.append(("update_run", params["run_id"]))
            return self._rows(None)

        if sql.startswith("INSERT INTO dbo.fact_source_collection"):
            key = (params["run_id"], params["source_key"])
            assert params["run_id"] in self.runs, (
                "FK violation: fact_source_collection.run_id"
            )
            assert key not in self.sources, (
                "PK violation: fact_source_collection"
            )
            self.sources[key] = dict(params)
            self.writes.append(("insert_source", key))
            return self._rows(None)

        if sql.startswith("UPDATE dbo.fact_source_collection"):
            key = (params["run_id"], params["source_key"])
            self.sources[key].update(params)
            self.writes.append(("update_source", key))
            return self._rows(None)

        raise AssertionError(f"Unexpected SQL: {sql}")

    def _select(self, sql, params):
        if "FROM dbo.dim_date" in sql:
            key = self.dates.get(params["timestamp"].date())
            return self._rows(
                None if key is None else SimpleNamespace(date_key=key)
            )

        if "FROM dbo.dim_source" in sql:
            key = self.source_keys.get(params["source_id"])
            return self._rows(
                None if key is None else SimpleNamespace(source_key=key)
            )

        if "FROM dbo.dim_run_status" in sql:
            key = self.run_statuses.get(params["run_status"])
            return self._rows(
                None if key is None else SimpleNamespace(run_status_key=key)
            )

        if "FROM dbo.dim_collection_outcome" in sql:
            key = self.outcomes.get(
                (params["collection_outcome"], params["failed_step"])
            )
            return self._rows(
                None
                if key is None
                else SimpleNamespace(collection_outcome_key=key)
            )

        if "FROM dbo.fact_pipeline_run" in sql:
            run_id = params["run_id"]
            return self._rows(
                SimpleNamespace(run_id=run_id) if run_id in self.runs else None
            )

        if "FROM dbo.fact_source_collection" in sql:
            key = (params["run_id"], params["source_key"])
            return self._rows(
                SimpleNamespace(run_id=key[0]) if key in self.sources else None
            )

        raise AssertionError(f"Unexpected SELECT: {sql}")


def run_fact(**overrides) -> PipelineRunFact:
    values = dict(
        run_id="RUN-1",
        run_status="Success",
        start_timestamp=START,
        end_timestamp=END,
    )
    values.update(overrides)

    return PipelineRunFact(**values)


def source_fact(source_id="youm7", **overrides) -> SourceCollectionFact:
    values = dict(
        source_id=source_id,
        collection_outcome=OUTCOME_SUCCEEDED[0],
        failed_step=OUTCOME_SUCCEEDED[1],
        attempt_count=1,
        articles_collected_count=3,
    )
    values.update(overrides)

    return SourceCollectionFact(**values)


# =====================================================================
# Run status derivation
# =====================================================================


class DeriveRunStatusTests(unittest.TestCase):
    def facts(self, *outcomes):
        return [
            source_fact(
                f"s{index}",
                collection_outcome=outcome[0],
                failed_step=outcome[1],
            )
            for index, outcome in enumerate(outcomes)
        ]

    def test_all_succeeded_is_success(self):
        sources = self.facts(OUTCOME_SUCCEEDED, OUTCOME_SUCCEEDED)
        self.assertEqual(derive_run_status(sources), "Success")

    def test_some_failed_is_partial(self):
        sources = self.facts(
            OUTCOME_SUCCEEDED, OUTCOME_FAILED_SCRAPING, OUTCOME_SUCCEEDED
        )
        self.assertEqual(derive_run_status(sources), "Partial")

    def test_all_failed_is_failed(self):
        sources = self.facts(OUTCOME_FAILED_SCRAPING, OUTCOME_FAILED_SCRAPING)
        self.assertEqual(derive_run_status(sources), "Failed")

    def test_single_source_cases(self):
        self.assertEqual(
            derive_run_status(self.facts(OUTCOME_SUCCEEDED)), "Success"
        )
        self.assertEqual(
            derive_run_status(self.facts(OUTCOME_FAILED_SCRAPING)), "Failed"
        )

    def test_no_sources_raises(self):
        with self.assertRaises(ValueError):
            derive_run_status([])


# =====================================================================
# Building facts from PipelineResults
# =====================================================================


class BuildOperationalFactsTests(unittest.TestCase):
    def test_all_sources_succeed_including_zero_articles(self):
        results = make_results()
        results.source_stats = {
            "youm7": succeeded_stats(scraped=7),
            "almasryalyoum": succeeded_stats(scraped=0),
            "masrawy": succeeded_stats(scraped=2),
        }

        run, sources = build_operational_facts(results)

        self.assertEqual(run.run_status, "Success")
        self.assertEqual([s.source_id for s in sources], SOURCE_IDS)

        zero_source = sources[1]
        self.assertEqual(zero_source.articles_collected_count, 0)
        self.assertEqual(
            (zero_source.collection_outcome, zero_source.failed_step),
            OUTCOME_SUCCEEDED,
        )
        self.assertIsNone(zero_source.error_description)

    def test_failed_scraper_has_null_collected_count(self):
        results = make_results()
        results.source_stats = {
            "youm7": failed_stats("youm7: TimeoutError: boom"),
            "almasryalyoum": succeeded_stats(scraped=4),
            "masrawy": succeeded_stats(scraped=1),
        }

        run, sources = build_operational_facts(results)
        failed = sources[0]

        self.assertEqual(run.run_status, "Partial")
        self.assertIsNone(failed.articles_collected_count)
        self.assertEqual(
            (failed.collection_outcome, failed.failed_step),
            OUTCOME_FAILED_SCRAPING,
        )
        self.assertEqual(failed.attempt_count, 1)
        self.assertEqual(failed.error_description, "youm7: TimeoutError: boom")

    def test_all_sources_failed_is_failed(self):
        results = make_results()
        results.source_stats = {name: failed_stats() for name in SOURCE_IDS}

        run, sources = build_operational_facts(results)

        self.assertEqual(run.run_status, "Failed")
        self.assertTrue(all(s.articles_collected_count is None for s in sources))

    def test_rejected_and_duplicate_counts_come_from_stats(self):
        results = make_results(configured_sources=["youm7"])
        stats = succeeded_stats(scraped=10, rejected=3, duplicates=2)
        stats.normalization_failed = 4  # must NOT count as rejected
        results.source_stats = {"youm7": stats}

        _, sources = build_operational_facts(results)

        self.assertEqual(sources[0].articles_rejected_count, 3)
        self.assertEqual(sources[0].duplicate_record_count, 2)

    def test_counts_default_to_zero(self):
        results = make_results(configured_sources=["youm7"])
        results.source_stats = {"youm7": succeeded_stats(scraped=1)}

        _, sources = build_operational_facts(results)

        self.assertEqual(sources[0].articles_rejected_count, 0)
        self.assertEqual(sources[0].duplicate_record_count, 0)

    def test_downstream_errors_do_not_change_source_outcome(self):
        results = make_results(configured_sources=["youm7"])
        results.source_stats = {"youm7": succeeded_stats(scraped=5)}
        results.database_errors.append("DWH star schema loading failed")
        results.storage_errors.append("Bronze upload failed")
        results.dwh_articles_failed = 5

        run, sources = build_operational_facts(results)

        self.assertEqual(run.run_status, "Success")
        self.assertEqual(
            (sources[0].collection_outcome, sources[0].failed_step),
            OUTCOME_SUCCEEDED,
        )

    def test_never_invoked_sources_use_registry_fallback(self):
        # run_scraping() never completed: no configured list, no stats.
        results = make_results(
            configured_sources=[],
            run_error="ValueError: Source registry mismatch",
        )

        run, sources = build_operational_facts(results)

        self.assertEqual(run.run_status, "Failed")
        self.assertEqual(
            [s.source_id for s in sources],
            list(operational_facts.SCRAPER_REGISTRY),
        )

        for source in sources:
            self.assertEqual(source.attempt_count, 0)
            self.assertIsNone(source.articles_collected_count)
            self.assertEqual(
                (source.collection_outcome, source.failed_step),
                OUTCOME_FAILED_SCRAPING,
            )
            self.assertIn("not invoked", source.error_description)
            self.assertIn("Source registry mismatch", source.error_description)

    def test_partially_invoked_run_aborted_mid_loop(self):
        results = make_results(run_error="KeyboardInterrupt: ")
        results.source_stats = {
            "youm7": succeeded_stats(scraped=3),
            # masrawy's scraper was interrupted mid-call.
            "almasryalyoum": SourceStats(attempt_count=1),
        }

        run, sources = build_operational_facts(results)
        by_id = {s.source_id: s for s in sources}

        self.assertEqual(run.run_status, "Partial")
        self.assertEqual(by_id["youm7"].articles_collected_count, 3)

        interrupted = by_id["almasryalyoum"]
        self.assertEqual(interrupted.attempt_count, 1)
        self.assertIsNone(interrupted.articles_collected_count)
        self.assertIn("did not complete", interrupted.error_description)

        never_invoked = by_id["masrawy"]
        self.assertEqual(never_invoked.attempt_count, 0)
        self.assertIn("not invoked", never_invoked.error_description)

    def test_unconfigured_stats_key_is_ignored(self):
        results = make_results(configured_sources=["youm7"])
        results.source_stats = {
            "youm7": succeeded_stats(),
            "some-other-source": succeeded_stats(),
        }

        _, sources = build_operational_facts(results)

        self.assertEqual([s.source_id for s in sources], ["youm7"])

    def test_duplicate_configured_sources_are_collapsed(self):
        results = make_results(configured_sources=["youm7", "youm7"])
        results.source_stats = {"youm7": succeeded_stats()}

        _, sources = build_operational_facts(results)

        self.assertEqual(len(sources), 1)

    def test_run_fact_fields_for_manual_local_run(self):
        results = make_results(configured_sources=["youm7"])
        results.source_stats = {"youm7": succeeded_stats()}

        run, _ = build_operational_facts(results)

        self.assertEqual(run.run_id, results.run_id)
        self.assertEqual(run.run_count, 1)
        self.assertIsNone(run.scheduled_timestamp)
        self.assertIsNone(run.missed_reason)
        self.assertEqual(run.start_timestamp, START)
        self.assertEqual(run.end_timestamp, END)

    def test_missing_started_at_raises(self):
        results = make_results(started_at=None)

        with self.assertRaises(RuntimeError):
            build_operational_facts(results)

    def test_missing_run_id_raises(self):
        results = make_results(run_id=None)

        with self.assertRaises(RuntimeError):
            build_operational_facts(results)


# =====================================================================
# Stage error handling
# =====================================================================


class RunOperationalFactLoadingTests(unittest.TestCase):
    def setUp(self):
        self.results = make_results(configured_sources=["youm7"])
        self.results.source_stats = {"youm7": succeeded_stats()}

    def test_success_calls_loader_once_with_built_facts(self):
        with mock.patch.object(
            operational_facts,
            "load_operational_facts",
            return_value={"pipeline_run_rows": 1, "source_collection_rows": 1},
        ) as loader, quiet():
            loaded = run_operational_fact_loading(self.results)

        self.assertTrue(loaded)
        loader.assert_called_once()

        run, sources = loader.call_args.args
        self.assertEqual(run.run_id, self.results.run_id)
        self.assertEqual([s.source_id for s in sources], ["youm7"])

    def test_loader_failure_is_recorded_and_never_raised(self):
        error = RuntimeError("No current dim_source row")

        with mock.patch.object(
            operational_facts, "load_operational_facts", side_effect=error
        ), mock.patch.object(
            operational_facts, "record_database_error"
        ) as record, quiet():
            loaded = run_operational_fact_loading(self.results)

        self.assertFalse(loaded)
        record.assert_called_once_with(
            self.results, "Operational fact loading failed", error
        )

    def test_failure_does_not_touch_article_dwh_results(self):
        self.results.dwh_articles_loaded = 12
        self.results.dwh_articles_failed = 0

        with mock.patch.object(
            operational_facts,
            "load_operational_facts",
            side_effect=RuntimeError("db down"),
        ), mock.patch.object(operational_facts, "record_database_error"), quiet():
            run_operational_fact_loading(self.results)

        self.assertEqual(self.results.dwh_articles_loaded, 12)
        self.assertEqual(self.results.dwh_articles_failed, 0)

    def test_build_failure_is_recorded_and_never_raised(self):
        self.results.started_at = None

        with mock.patch.object(
            operational_facts, "load_operational_facts"
        ) as loader, mock.patch.object(
            operational_facts, "record_database_error"
        ) as record, quiet():
            loaded = run_operational_fact_loading(self.results)

        self.assertFalse(loaded)
        loader.assert_not_called()
        record.assert_called_once()

    def test_error_recording_failure_is_swallowed(self):
        with mock.patch.object(
            operational_facts,
            "load_operational_facts",
            side_effect=RuntimeError("db down"),
        ), mock.patch.object(
            operational_facts,
            "record_database_error",
            side_effect=RuntimeError("cannot record"),
        ), quiet():
            loaded = run_operational_fact_loading(self.results)

        self.assertFalse(loaded)


# =====================================================================
# Scraping stage tracking
# =====================================================================


class FakeScraper:
    def __init__(self, outcome):
        self.outcome = outcome

    def scrape(self):
        if isinstance(self.outcome, Exception):
            raise self.outcome

        return self.outcome


class IngestionTrackingTests(unittest.TestCase):
    def test_scraper_outcomes_are_tracked(self):
        results = create_pipeline_results("RUN-X")

        scrapers = [
            ("with_articles", FakeScraper(["a", "b"])),
            ("zero_articles", FakeScraper([])),
            ("returns_none", FakeScraper(None)),
            ("raises", FakeScraper(TimeoutError("timed out"))),
        ]

        with quiet():
            run_scraping(results, scrapers=scrapers)

        self.assertEqual(
            results.configured_sources,
            ["with_articles", "zero_articles", "returns_none", "raises"],
        )

        stats = results.source_stats

        self.assertEqual(stats["with_articles"].scraped, 2)
        self.assertTrue(stats["with_articles"].scrape_succeeded)

        self.assertEqual(stats["zero_articles"].scraped, 0)
        self.assertTrue(stats["zero_articles"].scrape_succeeded)

        self.assertEqual(stats["returns_none"].scraped, 0)
        self.assertTrue(stats["returns_none"].scrape_succeeded)

        self.assertFalse(stats["raises"].scrape_succeeded)
        self.assertIn("TimeoutError", stats["raises"].scrape_error)

        for name in results.configured_sources:
            self.assertEqual(stats[name].attempt_count, 1)

    def test_tracking_feeds_the_facts_end_to_end(self):
        results = create_pipeline_results("RUN-Y")
        results.finished_at = results.started_at + timedelta(seconds=1)

        with quiet():
            run_scraping(
                results,
                scrapers=[
                    ("youm7", FakeScraper([])),
                    ("masrawy", FakeScraper(RuntimeError("blocked"))),
                ],
            )

        run, sources = build_operational_facts(results)
        by_id = {s.source_id: s for s in sources}

        self.assertEqual(run.run_status, "Partial")
        self.assertEqual(by_id["youm7"].articles_collected_count, 0)
        self.assertIsNone(by_id["masrawy"].articles_collected_count)

    def test_new_stats_defaults(self):
        stats = SourceStats()

        self.assertEqual(stats.attempt_count, 0)
        self.assertIsNone(stats.scrape_succeeded)
        self.assertIsNone(stats.scrape_error)


# =====================================================================
# Run context
# =====================================================================


class RunContextTests(unittest.TestCase):
    def test_started_at_is_utc_aware(self):
        before = datetime.now(UTC)
        results = create_pipeline_results()
        after = datetime.now(UTC)

        self.assertIsNotNone(results.started_at)
        self.assertEqual(results.started_at.utcoffset(), timedelta(0))
        self.assertTrue(before <= results.started_at <= after)

    def test_supplied_run_id_is_preserved(self):
        results = create_pipeline_results("AIRFLOW-RUN-1")

        self.assertEqual(results.run_id, "AIRFLOW-RUN-1")

    def test_generated_run_id_is_unchanged_format(self):
        results = create_pipeline_results()

        self.assertRegex(
            results.run_id, r"^\d{8}T\d{6}_\d{6}Z_[0-9a-f]{8}$"
        )


# =====================================================================
# run_pipeline wrapper
# =====================================================================


class RunPipelineWrapperTests(unittest.TestCase):
    def test_result_is_unchanged_and_facts_loaded_after_stages(self):
        for stage_result in (True, False):
            results = create_pipeline_results("RUN-W")
            order = []

            def fake_stages(_results, value=stage_result):
                order.append("stages")
                return value

            def fake_facts(_results):
                order.append("facts")
                return True

            with mock.patch.object(
                pipeline_module, "_run_stages", side_effect=fake_stages
            ), mock.patch.object(
                pipeline_module,
                "run_operational_fact_loading",
                side_effect=fake_facts,
            ):
                returned = pipeline_module.run_pipeline(results)

            self.assertIs(returned, stage_result)
            self.assertEqual(order, ["stages", "facts"])
            self.assertIsNotNone(results.finished_at)
            self.assertGreaterEqual(results.finished_at, results.started_at)

    def test_fact_loading_failure_does_not_change_result(self):
        results = create_pipeline_results("RUN-W2")

        with mock.patch.object(
            pipeline_module, "_run_stages", return_value=True
        ), mock.patch.object(
            operational_facts,
            "load_operational_facts",
            side_effect=RuntimeError("db down"),
        ), mock.patch.object(operational_facts, "record_database_error"), quiet():
            returned = pipeline_module.run_pipeline(results)

        self.assertTrue(returned)

    def test_exception_is_reraised_and_facts_still_loaded(self):
        results = create_pipeline_results("RUN-W3")

        with mock.patch.object(
            pipeline_module,
            "_run_stages",
            side_effect=ValueError("registry mismatch"),
        ), mock.patch.object(
            pipeline_module, "run_operational_fact_loading"
        ) as facts:
            with self.assertRaises(ValueError):
                pipeline_module.run_pipeline(results)

        facts.assert_called_once_with(results)
        self.assertEqual(results.run_error, "ValueError: registry mismatch")
        self.assertIsNotNone(results.finished_at)

    def test_started_at_is_set_when_missing(self):
        results = PipelineResults()
        results.run_id = "RUN-W4"

        with mock.patch.object(
            pipeline_module, "_run_stages", return_value=True
        ), mock.patch.object(pipeline_module, "run_operational_fact_loading"):
            pipeline_module.run_pipeline(results)

        self.assertIsNotNone(results.started_at)
        self.assertEqual(results.started_at.utcoffset(), timedelta(0))

    def test_existing_started_at_is_not_overwritten(self):
        results = create_pipeline_results("RUN-W5")
        original = results.started_at

        with mock.patch.object(
            pipeline_module, "_run_stages", return_value=True
        ), mock.patch.object(pipeline_module, "run_operational_fact_loading"):
            pipeline_module.run_pipeline(results)

        self.assertEqual(results.started_at, original)


# =====================================================================
# Warehouse loader (fake connection)
# =====================================================================


class LoadOperationalFactsTests(unittest.TestCase):
    def setUp(self):
        self.conn = FakeConnection()

    def load(self, run=None, sources=None):
        return load_operational_facts(
            run or run_fact(),
            sources if sources is not None else [source_fact()],
            connection=self.conn,
        )

    def test_writes_run_and_source_rows_with_resolved_keys(self):
        summary = self.load(
            run_fact(run_status="Partial"),
            [
                source_fact("youm7", articles_collected_count=0),
                source_fact(
                    "masrawy",
                    collection_outcome=OUTCOME_FAILED_SCRAPING[0],
                    failed_step=OUTCOME_FAILED_SCRAPING[1],
                    articles_collected_count=None,
                    error_description="masrawy: boom",
                ),
            ],
        )

        self.assertEqual(
            summary, {"pipeline_run_rows": 1, "source_collection_rows": 2}
        )

        run_row = self.conn.runs["RUN-1"]
        self.assertEqual(run_row["run_date_key"], 20261121)
        self.assertEqual(run_row["run_status_key"], 2)
        self.assertEqual(run_row["run_count"], 1)
        self.assertIsNone(run_row["scheduled_timestamp"])
        self.assertIsNone(run_row["missed_reason"])
        self.assertEqual(run_row["start_timestamp"], datetime(2026, 11, 21, 10, 0))
        self.assertEqual(run_row["end_timestamp"], datetime(2026, 11, 21, 10, 5, 30))

        success_row = self.conn.sources[("RUN-1", 11)]
        self.assertEqual(success_row["collection_outcome_key"], 1)
        self.assertEqual(success_row["run_date_key"], 20261121)
        self.assertEqual(success_row["articles_collected_count"], 0)
        self.assertIsNone(success_row["error_description"])

        failed_row = self.conn.sources[("RUN-1", 13)]
        self.assertEqual(failed_row["collection_outcome_key"], 2)
        self.assertIsNone(failed_row["articles_collected_count"])
        self.assertEqual(failed_row["error_description"], "masrawy: boom")

    def test_counts_are_written(self):
        self.load(
            sources=[
                source_fact(
                    articles_collected_count=9,
                    articles_rejected_count=3,
                    duplicate_record_count=2,
                    attempt_count=1,
                )
            ]
        )

        row = self.conn.sources[("RUN-1", 11)]
        self.assertEqual(row["attempt_count"], 1)
        self.assertEqual(row["articles_collected_count"], 9)
        self.assertEqual(row["articles_rejected_count"], 3)
        self.assertEqual(row["duplicate_record_count"], 2)

    def test_parent_row_is_written_before_children(self):
        self.load(sources=[source_fact("youm7"), source_fact("masrawy")])

        kinds = [kind for kind, _ in self.conn.writes]
        self.assertEqual(
            kinds, ["insert_run", "insert_source", "insert_source"]
        )

    def test_run_date_key_uses_utc_date_of_start(self):
        # 00:30 on 22 Nov in Cairo (UTC+2) is 22:30 on 21 Nov in UTC.
        cairo = timezone(timedelta(hours=2))
        start = datetime(2026, 11, 22, 0, 30, tzinfo=cairo)

        self.load(run_fact(start_timestamp=start, end_timestamp=None))

        self.assertEqual(self.conn.runs["RUN-1"]["run_date_key"], 20261121)
        self.assertEqual(
            self.conn.runs["RUN-1"]["start_timestamp"],
            datetime(2026, 11, 21, 22, 30),
        )
        self.assertIsNone(self.conn.runs["RUN-1"]["end_timestamp"])
        self.assertEqual(
            self.conn.sources[("RUN-1", 11)]["run_date_key"], 20261121
        )

    def test_rerun_updates_instead_of_duplicating(self):
        self.load(run_fact(run_status="Failed"), [source_fact(articles_collected_count=1)])
        self.load(run_fact(run_status="Success"), [source_fact(articles_collected_count=8)])

        self.assertEqual(len(self.conn.runs), 1)
        self.assertEqual(len(self.conn.sources), 1)
        self.assertEqual(self.conn.runs["RUN-1"]["run_status_key"], 1)
        self.assertEqual(
            self.conn.sources[("RUN-1", 11)]["articles_collected_count"], 8
        )
        self.assertEqual(
            [kind for kind, _ in self.conn.writes],
            ["insert_run", "insert_source", "update_run", "update_source"],
        )

    def test_error_description_is_truncated_to_2000(self):
        self.load(
            sources=[
                source_fact(
                    collection_outcome=OUTCOME_FAILED_SCRAPING[0],
                    failed_step=OUTCOME_FAILED_SCRAPING[1],
                    articles_collected_count=None,
                    error_description="x" * 5000,
                )
            ]
        )

        stored = self.conn.sources[("RUN-1", 11)]["error_description"]
        self.assertEqual(len(stored), 2000)
        self.assertTrue(stored.endswith("..."))

    def test_blank_error_description_becomes_null(self):
        self.load(sources=[source_fact(error_description="   ")])

        self.assertIsNone(
            self.conn.sources[("RUN-1", 11)]["error_description"]
        )

    def test_unknown_source_raises_and_writes_nothing(self):
        with self.assertRaisesRegex(RuntimeError, "dim_source"):
            self.load(sources=[source_fact("youm7"), source_fact("unknown")])

        self.assertEqual(self.conn.writes, [])

    def test_unknown_run_status_raises_and_writes_nothing(self):
        with self.assertRaisesRegex(RuntimeError, "dim_run_status"):
            self.load(run_fact(run_status="Nonsense"))

        self.assertEqual(self.conn.writes, [])

    def test_unknown_outcome_raises_and_writes_nothing(self):
        with self.assertRaisesRegex(RuntimeError, "dim_collection_outcome"):
            self.load(
                sources=[
                    source_fact(
                        "youm7", collection_outcome="Failed", failed_step="Nope"
                    )
                ]
            )

        self.assertEqual(self.conn.writes, [])

    def test_missing_dim_date_raises_and_writes_nothing(self):
        far_future = datetime(2099, 1, 1, tzinfo=UTC)

        with self.assertRaisesRegex(RuntimeError, "dim_date"):
            self.load(run_fact(start_timestamp=far_future, end_timestamp=None))

        self.assertEqual(self.conn.writes, [])

    def test_two_sources_with_same_source_key_raise(self):
        self.conn.source_keys["alias"] = 11

        with self.assertRaisesRegex(RuntimeError, "same source_key"):
            self.load(sources=[source_fact("youm7"), source_fact("alias")])

        self.assertEqual(self.conn.writes, [])

    def test_outcome_is_resolved_by_pair_not_by_name(self):
        # "Failed" exists with several failed_step values; only the
        # (Failed, Scraping) pair must be selected for a scraper failure.
        self.load(
            sources=[
                source_fact(
                    collection_outcome="Failed",
                    failed_step="Scraping",
                    articles_collected_count=None,
                )
            ]
        )

        self.assertEqual(
            self.conn.sources[("RUN-1", 11)]["collection_outcome_key"], 2
        )

    def test_zero_sources_still_writes_the_run_row(self):
        summary = self.load(run_fact(run_status="Failed"), [])

        self.assertEqual(summary["source_collection_rows"], 0)
        self.assertIn("RUN-1", self.conn.runs)


class LoadOperationalFactsValidationTests(unittest.TestCase):
    def setUp(self):
        self.conn = FakeConnection()

    def assert_rejected(self, run=None, sources=None):
        with self.assertRaises(RuntimeError):
            load_operational_facts(
                run or run_fact(),
                [source_fact()] if sources is None else sources,
                connection=self.conn,
            )

        self.assertEqual(self.conn.writes, [])

    def test_missing_run_id(self):
        self.assert_rejected(run_fact(run_id=""))
        self.assert_rejected(run_fact(run_id=None))

    def test_run_id_longer_than_100(self):
        self.assert_rejected(run_fact(run_id="r" * 101))

    def test_missing_start_timestamp(self):
        self.assert_rejected(run_fact(start_timestamp=None))

    def test_end_before_start(self):
        self.assert_rejected(
            run_fact(end_timestamp=START - timedelta(seconds=1))
        )

    def test_bad_run_count(self):
        self.assert_rejected(run_fact(run_count=0))

    def test_duplicate_source_ids(self):
        self.assert_rejected(sources=[source_fact("youm7"), source_fact("youm7")])

    def test_negative_or_wrong_type_counts(self):
        self.assert_rejected(sources=[source_fact(attempt_count=-1)])
        self.assert_rejected(sources=[source_fact(articles_collected_count=-1)])
        self.assert_rejected(sources=[source_fact(articles_rejected_count=-1)])
        self.assert_rejected(sources=[source_fact(duplicate_record_count=True)])

    def test_collected_count_may_be_null_or_zero(self):
        for value in (None, 0):
            conn = FakeConnection()
            load_operational_facts(
                run_fact(),
                [source_fact(articles_collected_count=value)],
                connection=conn,
            )
            self.assertEqual(
                conn.sources[("RUN-1", 11)]["articles_collected_count"], value
            )

    def test_attempt_count_zero_is_allowed(self):
        conn = FakeConnection()
        load_operational_facts(
            run_fact(),
            [
                source_fact(
                    attempt_count=0,
                    articles_collected_count=None,
                    collection_outcome=OUTCOME_FAILED_SCRAPING[0],
                    failed_step=OUTCOME_FAILED_SCRAPING[1],
                )
            ],
            connection=conn,
        )
        self.assertEqual(conn.sources[("RUN-1", 11)]["attempt_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
