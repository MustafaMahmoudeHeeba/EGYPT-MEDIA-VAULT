
from datetime import datetime, timezone

from pipeline.egypt_media_vault.domain.raw_article import RawArticle
from pipeline.egypt_media_vault.processing.article_validator import ArticleValidator


validator = ArticleValidator()

# Test 1: Valid article
valid_article = RawArticle(
    title="Test Egyptian News Article",
    source="youm7",
    url="https://www.youm7.com/story/test",
    publication_date=datetime.now(timezone.utc),
)

issues = validator.validate(valid_article)

print("TEST 1: Valid Article")
print("Valid:", validator.is_valid(issues))
print("Issues:", len(issues))


# Test 2: Missing required title
invalid_article = RawArticle(
    title="",
    source="youm7",
    url="https://www.youm7.com/story/test",
    publication_date=datetime.now(timezone.utc),
)

issues = validator.validate(invalid_article)

print("\nTEST 2: Missing Title")
print("Valid:", validator.is_valid(issues))

for issue in issues:
    print(f"{issue.severity.upper()} | {issue.field_name} | {issue.message}")
