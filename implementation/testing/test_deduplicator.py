
from datetime import datetime, timezone

from pipeline.egypt_media_vault.domain.article import Article
from pipeline.egypt_media_vault.processing.article_deduplicator import (
    ArticleDeduplicator,
)


def main():
    deduplicator = ArticleDeduplicator()

    publication_date = datetime.now(timezone.utc)

    articles = [
        # First Youm7 article
        Article(
            title="Egypt News",
            source="youm7",
            url="https://www.youm7.com/story/123",
            publication_date=publication_date,
            content="Egypt announces a new development project.",
        ),

        # Same URL, different content: should remain unique
        Article(
            title="Egypt News Updated",
            source="youm7",
            url="https://www.youm7.com/story/123",
            publication_date=publication_date,
            content="Different content.",
        ),

        # Same content, different URL, same source: duplicate
        Article(
            title="Egypt News Copy",
            source="youm7",
            url="https://www.youm7.com/story/456",
            publication_date=publication_date,
            content="Egypt announces a new development project.",
        ),

        # Same content, different source: should remain unique
        Article(
            title="Egypt News",
            source="masrawy",
            url="https://www.masrawy.com/news/123",
            publication_date=publication_date,
            content="Egypt announces a new development project.",
        ),
    ]

    unique_articles, duplicate_articles = deduplicator.deduplicate(articles)

    print("DEDUPLICATION TEST")
    print("Total articles:", len(articles))
    print("Unique articles:", len(unique_articles))
    print("Duplicate articles:", len(duplicate_articles))

    print("\nUNIQUE ARTICLES")

    for article in unique_articles:
        print(
            f"{article.source} | {article.title} | "
            f"{article.canonical_url_hash[:12]}"
        )

    print("\nDUPLICATE ARTICLES")

    for article in duplicate_articles:
        print(f"{article.source} | {article.title}")

    print("\nCHECKS")

    print(
        "Correct unique count:",
        len(unique_articles) == 3,
    )

    print(
        "Correct duplicate count:",
        len(duplicate_articles) == 1,
    )

    print(
        "Updated article with same URL preserved:",
        any(
            article.url == "https://www.youm7.com/story/123"
            and article.content == "Different content."
            for article in unique_articles
        ),
    )

    print(
        "Cross-source article preserved:",
        any(article.source == "masrawy" for article in unique_articles),
    )

    print(
        "URL hash generated:",
        all(article.canonical_url_hash for article in articles),
    )

    print(
        "Duplicate representative mapped:",
        len(deduplicator.duplicate_matches) == len(duplicate_articles),
    )

    if duplicate_articles:
        duplicate = duplicate_articles[0]
        representative = deduplicator.duplicate_matches.get(id(duplicate))

        print(
            "Duplicate linked to correct representative:",
            representative is unique_articles[0],
        )


if __name__ == "__main__":
    main()
