
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import text

from pipeline.egypt_media_vault.warehouse.database import engine
from pipeline.egypt_media_vault.warehouse.article_repository import (
    insert_raw_articles,
    update_processing_metadata,
    get_article_by_staging_id,
)


def run_test():
    run_id = f"metadata_null_test_{uuid4().hex}"

    staging_record_id = None

    try:
        # -------------------------------------------------
        # 1. Insert test article
        # -------------------------------------------------

        test_article = SimpleNamespace(
            title="Metadata NULL Update Test",
            source="youm7",
            url=f"https://example.com/test/{uuid4().hex}",
            publication_date=None,
            raw_publication_text=None,
            raw_update_text=None,
            category="Test",
            author=None,
            description="Test description",
            content="Test content",
        )

        staging_ids = insert_raw_articles(
            [test_article],
            run_id,
        )

        staging_record_id = staging_ids[0]

        print("PASS: Test article inserted")
        print("Staging Record ID:", staging_record_id)

        # -------------------------------------------------
        # 2. Set initial article_id
        # -------------------------------------------------

        update_processing_metadata(
            staging_record_id,
            article_id="TEMP_ARTICLE_ID",
        )

        record = get_article_by_staging_id(staging_record_id)

        assert record["article_id"] == "TEMP_ARTICLE_ID"

        print("PASS: Initial article_id assigned")

        # -------------------------------------------------
        # 3. Omitted field must preserve its old value
        # -------------------------------------------------

        update_processing_metadata(
            staging_record_id,
            standardized_category_name="Test Category",
        )

        record = get_article_by_staging_id(staging_record_id)

        assert record["article_id"] == "TEMP_ARTICLE_ID"
        assert (
            record["standardized_category_name"]
            == "Test Category"
        )

        print("PASS: Omitted article_id preserved its value")

        # -------------------------------------------------
        # 4. Explicit None must set SQL NULL
        # -------------------------------------------------

        update_processing_metadata(
            staging_record_id,
            article_id=None,
        )

        record = get_article_by_staging_id(staging_record_id)

        assert record["article_id"] is None

        print("PASS: Explicit None stored as SQL NULL")

        # -------------------------------------------------
        # 5. A new value must replace SQL NULL
        # -------------------------------------------------

        update_processing_metadata(
            staging_record_id,
            article_id="FINAL_TEST_ARTICLE_ID",
        )

        record = get_article_by_staging_id(staging_record_id)

        assert record["article_id"] == "FINAL_TEST_ARTICLE_ID"

        print("PASS: New article_id assigned successfully")

        print("\nALL METADATA NULL UPDATE TESTS PASSED")

    finally:
        # -------------------------------------------------
        # 6. Clean up test records
        # -------------------------------------------------

        if staging_record_id is not None:
            with engine.begin() as connection:

                connection.execute(
                    text("""
                        DELETE FROM dbo.raw_article_issues
                        WHERE staging_record_id = :staging_record_id;
                    """),
                    {
                        "staging_record_id": staging_record_id
                    },
                )

                connection.execute(
                    text("""
                        DELETE FROM dbo.raw_articles
                        WHERE staging_record_id = :staging_record_id
                          AND run_id = :run_id;
                    """),
                    {
                        "staging_record_id": staging_record_id,
                        "run_id": run_id,
                    },
                )

            print("TEST CLEANUP COMPLETED")


if __name__ == "__main__":
    run_test()
