
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text

from pipeline.egypt_media_vault.domain.raw_article import RawArticle
from pipeline.egypt_media_vault.domain.validation_issue import ValidationIssue
from pipeline.egypt_media_vault.warehouse.article_repository import (
    insert_raw_articles,
    insert_validation_issues,
)
from pipeline.egypt_media_vault.warehouse.database import engine


def main():
    run_id = f"TEST_ISSUE_SEQUENCE_{uuid4().hex}"
    staging_record_id = None

    article = RawArticle(
        title="Issue Sequence Test",
        source="youm7",
        url="https://example.com/issue-sequence-test",
        publication_date=None,
        raw_publication_text=None,
        category="Test",
        description="Issue sequence integration test.",
        content="Test content.",
        scraped_at=datetime.now(timezone.utc),
    )

    try:
        # 1. Insert test article
        staging_record_id = insert_raw_articles(
            [article],
            run_id,
        )[0]

        print("PASS: Test article inserted")
        print("Staging Record ID:", staging_record_id)

        # 2. First insertion
        first_issue = ValidationIssue(
            field_name="publication_date",
            issue_type="MISSING_PUBLICATION_DATE",
            message="Publication date is missing.",
            severity="warning",
            article_url=article.url,
            detected_at=datetime.now(timezone.utc),
        )

        first_count = insert_validation_issues(
            staging_record_id,
            [first_issue],
        )

        assert first_count == 1
        print("PASS: First issue inserted")

        # 3. Second insertion for the same article
        second_issue = ValidationIssue(
            field_name="content",
            issue_type="CONTENT_VALIDATION_ERROR",
            message="Content validation test issue.",
            severity="error",
            article_url=article.url,
            detected_at=datetime.now(timezone.utc),
        )

        second_count = insert_validation_issues(
            staging_record_id,
            [second_issue],
        )

        assert second_count == 1
        print("PASS: Second issue inserted")

        # 4. Verify sequence and issue details
        with engine.connect() as connection:
            rows = connection.execute(
                text("""
                    SELECT
                        issue_seq,
                        issue_type,
                        is_rejecting
                    FROM dbo.raw_article_issues
                    WHERE staging_record_id = :staging_record_id
                    ORDER BY issue_seq
                """),
                {"staging_record_id": staging_record_id},
            ).mappings().all()

        assert len(rows) == 2
        assert rows[0]["issue_seq"] == 1
        assert rows[1]["issue_seq"] == 2

        assert rows[0]["is_rejecting"] is False
        assert rows[1]["is_rejecting"] is True

        print("PASS: First issue sequence is 1")
        print("PASS: Second issue sequence is 2")
        print("PASS: Warning and Error flags are correct")

        print("\nALL ISSUE SEQUENCE TESTS PASSED")

    finally:
        # 5. Clean up only this test record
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
