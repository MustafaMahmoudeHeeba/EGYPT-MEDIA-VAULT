from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text

from pipeline.egypt_media_vault.domain.raw_article import RawArticle
from pipeline.egypt_media_vault.domain.validation_issue import ValidationIssue

from pipeline.egypt_media_vault.warehouse.article_repository import (
    insert_raw_articles,
    insert_validation_issues,
    update_processing_metadata,
    get_article_by_staging_id,
    get_story_ids_by_staging_ids,
)

from pipeline.egypt_media_vault.warehouse.database import engine


def main():
    run_id = f"TEST_ISSUES_{uuid4().hex}"
    expected_story_id = f"TEST_STORY_{uuid4().hex}"

    article = RawArticle(
        title="Repository Validation Test Article",
        source="youm7",
        url=f"https://example.com/repository-validation-test/{uuid4().hex}",
        publication_date=None,
        raw_publication_text="Invalid publication date",
        category="Test",
        description="Test article for repository integration.",
        content="Test content.",
        scraped_at=datetime.now(timezone.utc),
    )

    staging_record_id = None

    try:
        # 1. Insert raw article
        inserted_ids = insert_raw_articles([article], run_id)
        staging_record_id = inserted_ids[0]

        print("PASS: Raw article inserted")
        print("Staging Record ID:", staging_record_id)

        # 2. Create validation issues
        issues = [
            ValidationIssue(
                field_name="publication_date",
                issue_type="INVALID_TIMESTAMP",
                message="Publication date could not be parsed.",
                severity="warning",
                article_url=article.url,
                detected_at=datetime.now(timezone.utc),
            ),
            ValidationIssue(
                field_name="title",
                issue_type="MISSING_REQUIRED_FIELD",
                message="Required title validation test.",
                severity="error",
                article_url=article.url,
                detected_at=datetime.now(timezone.utc),
            ),
        ]

        insert_validation_issues(staging_record_id, issues)

        print("PASS: Validation issues inserted")

        # 3. Update processing metadata
        update_processing_metadata(
            staging_record_id,
            processing_status="Rejected",
        )

        print("PASS: Processing metadata updated")

        # 4. Retrieve and verify article metadata
        record = get_article_by_staging_id(staging_record_id)

        assert record is not None
        assert record["processing_status"] == "Rejected"
        assert record["timestamp_validity"] == "Invalid"

        print("PASS: Processing status is Rejected")
        print("PASS: Timestamp validity is Invalid")

        # 5. Verify issue records directly
        with engine.connect() as connection:
            rows = connection.execute(
                text("""
                    SELECT
                        issue_seq,
                        issue_type,
                        field_name,
                        issue_description,
                        is_rejecting
                    FROM dbo.raw_article_issues
                    WHERE staging_record_id = :staging_record_id
                    ORDER BY issue_seq
                """),
                {"staging_record_id": staging_record_id},
            ).mappings().all()

        assert len(rows) == 2
        assert rows[0]["is_rejecting"] is False
        assert rows[1]["is_rejecting"] is True

        print("PASS: Both validation issues retrieved")
        print("PASS: Warning is non-rejecting")
        print("PASS: Error is rejecting")

        # 6. Persist Story ID
        update_processing_metadata(
            staging_record_id,
            story_id=expected_story_id,
        )

        print("PASS: Story ID update executed")

        # 7. Read Story ID back from SQL
        persisted_story_ids = get_story_ids_by_staging_ids(
            [staging_record_id]
        )

        assert staging_record_id in persisted_story_ids
        assert persisted_story_ids[staging_record_id] == expected_story_id

        print("PASS: Story ID persisted and verified by SQL read-back")

        # 8. Verify explicit SQL NULL handling
        update_processing_metadata(
            staging_record_id,
            story_id=None,
        )

        null_story_ids = get_story_ids_by_staging_ids(
            [staging_record_id]
        )

        assert staging_record_id in null_story_ids
        assert null_story_ids[staging_record_id] is None

        print("PASS: SQL NULL Story ID retrieved correctly")

        # 9. Verify empty input
        assert get_story_ids_by_staging_ids([]) == {}

        print("PASS: Empty staging ID input handled correctly")

        print("\nALL REPOSITORY VALIDATION TESTS PASSED")

    finally:
        # 10. Clean up only this test run
        if staging_record_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("""
                        DELETE FROM dbo.raw_article_issues
                        WHERE staging_record_id = :staging_record_id
                    """),
                    {"staging_record_id": staging_record_id},
                )

                connection.execute(
                    text("""
                        DELETE FROM dbo.raw_articles
                        WHERE staging_record_id = :staging_record_id
                          AND run_id = :run_id
                    """),
                    {
                        "staging_record_id": staging_record_id,
                        "run_id": run_id,
                    },
                )

            print("TEST CLEANUP COMPLETED")


if __name__ == "__main__":
    main()