
from datetime import datetime, timezone, timedelta

from pipeline.egypt_media_vault.domain.raw_article import RawArticle
from pipeline.egypt_media_vault.processing.article_normalizer import (
    ArticleNormalizer,
)


normalizer = ArticleNormalizer()

raw_article = RawArticle(
    title="  Breaking   News   in Egypt  ",
    source="  Youm7  ",
    url="https://www.youm7.com/story/test?utm_source=facebook&fbclid=123",
    publication_date=datetime.now(timezone(timedelta(hours=2))),
    category="  Politics  ",
    author="  Ahmed Ali  ",
    description="  Important   news   update ",
    content="First paragraph.  \n\nSecond paragraph.",
    scraped_at=datetime.now(timezone(timedelta(hours=2))),
)

article = normalizer.normalize(raw_article)

print("NORMALIZATION TEST")
print("Title:", article.title)
print("Source:", article.source)
print("URL:", article.url)
print("Category:", article.category)
print("Author:", article.author)
print("Content:", repr(article.content))
print("Publication Date:", article.publication_date)
print("Ingestion Date:", article.ingestion_date)

print("\nCHECKS")
print("Tracking parameters removed:", "utm_source" not in article.url)
print("Source normalized:", article.source == "youm7")
print("Timezone normalized:", article.publication_date.utcoffset().total_seconds() == 0)
print("Content preserved:", "\n\n" in article.content)
