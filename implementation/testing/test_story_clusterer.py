
from datetime import datetime, timezone

from pipeline.egypt_media_vault.domain.article import Article
from pipeline.egypt_media_vault.processing.story_clusterer import StoryClusterer


def create_article(
    title,
    source,
    url,
    description=None,
    content=None,
):
    return Article(
        title=title,
        source=source,
        url=url,
        publication_date=datetime.now(timezone.utc),
        description=description,
        content=content,
    )


# --------------------------------------------------
# TEST DATA
# --------------------------------------------------

articles = [

    create_article(
        "من أوكرانيا إلى تايوان وإيران.. هل تعيد قمة ترامب وشي وبوتين تقسيم العالم؟",
        "almasryalyoum",
        "https://example.com/article1",
        "قمة ثلاثية تجمع ترامب وشي جين بينج وبوتين لمناقشة التوازنات الدولية.",
        "اجتمع قادة الولايات المتحدة والصين وروسيا لمناقشة العلاقات الدولية "
        "والأزمات السياسية وتوازن القوى العالمية.",
    ),

    create_article(
        "لقاء تاريخي.. بوتين وترامب وشي جين بينج يجتمعون في أول قمة ثلاثية",
        "masrawy",
        "https://example.com/article2",
        "اجتماع تاريخي بين قادة روسيا والولايات المتحدة والصين.",
        "عقد بوتين وترامب وشي جين بينج قمة ثلاثية لمناقشة العلاقات بين الدول "
        "والقضايا السياسية الدولية.",
    ),

    create_article(
        "حمزة عبد الكريم ينتظم في تدريبات برشلونة قبل مواجهة فياريال",
        "youm7",
        "https://example.com/article3",
        "اللاعب المصري يشارك في تدريبات فريق برشلونة استعدادا للمباراة القادمة.",
        "يستعد برشلونة لمواجهة فياريال بمشاركة اللاعب حمزة عبد الكريم.",
    ),

    create_article(
        "إصابة 37 طالبة باختناق في عين شمس.. تفاصيل الواقعة",
        "almasryalyoum",
        "https://example.com/article4",
        "إصابة طالبات داخل معهد في منطقة عين شمس.",
        "شهد أحد المعاهد واقعة إصابة عدد من الطالبات باختناق "
        "وتم نقل المصابات لتلقي الرعاية الطبية.",
    ),

    create_article(
        "الحرس الثوري الإيراني: لن يتم إعادة فتح مضيق هرمز",
        "youm7",
        "https://example.com/article5",
        "تصريحات إيرانية بشأن حركة الملاحة في مضيق هرمز.",
        "أعلن الحرس الثوري الإيراني موقفه من إعادة فتح مضيق هرمز "
        "وشروط استئناف حركة الملاحة.",
    ),

    create_article(
        "قمة ترامب وشي وبوتين تبحث مستقبل النظام العالمي",
        "masrawy",
        "https://example.com/article6",
        "اجتماع قادة الولايات المتحدة والصين وروسيا.",
        "ناقش القادة العلاقات الدولية والتوازنات السياسية "
        "والتعاون بين القوى الكبرى.",
    ),

    create_article(
        "فيلم نازا يكشف استهداف المدنيين في غزة",
        "almasryalyoum",
        "https://example.com/article7",
        "فيلم وثائقي يتناول شهادات جنود إسرائيليين.",
        "يتناول الفيلم شهادات حول العمليات العسكرية واستهداف المدنيين "
        "في قطاع غزة.",
    ),

    create_article(
        "هجوم صاروخي يستهدف برج صندوق الاستثمارات العامة في الرياض",
        "masrawy",
        "https://example.com/article8",
        "أنباء عن هجوم صاروخي استهدف موقعا في العاصمة السعودية.",
        "استهدف هجوم صاروخي برج صندوق الاستثمارات العامة في الرياض.",
    ),
]


# --------------------------------------------------
# SIMILARITY DIAGNOSTICS
# --------------------------------------------------

def run_similarity_diagnostics(clusterer, articles):

    print("\n" + "=" * 65)
    print("SUMMIT SIMILARITY DIAGNOSTICS")
    print("=" * 65)

    title_matrix, context_matrix = (
        clusterer._calculate_article_similarities(articles)
    )

    # Article 1 and Article 2 are the summit articles.
    summit_indices = [0, 1, 5]

    for position, i in enumerate(summit_indices):

        for j in summit_indices[position + 1:]:

            score = clusterer._calculate_pair_score(
                articles[i],
                articles[j],
                title_matrix,
                context_matrix,
                i,
                j,
            )

            title_similarity = float(
                title_matrix[i, j]
            )

            context_similarity = None

            if context_matrix is not None:
                context_similarity = context_matrix.get(
                    (i, j)
                )

            keyword_similarity = (
                clusterer._calculate_keyword_overlap(
                    articles[i].title,
                    articles[j].title,
                )
            )

            print(
                f"\nArticle {i + 1} vs Article {j + 1}"
            )

            print(
                f"Source A: {articles[i].source}"
            )

            print(
                f"Title A: {articles[i].title}"
            )

            print(
                f"Source B: {articles[j].source}"
            )

            print(
                f"Title B: {articles[j].title}"
            )

            print(
                "Title similarity:",
                round(title_similarity, 4),
            )

            print(
                "Keyword overlap:",
                round(keyword_similarity, 4),
            )

            print(
                "Context similarity:",
                (
                    round(context_similarity, 4)
                    if context_similarity is not None
                    else "Unavailable"
                ),
            )

            print(
                "Final pair score:",
                round(score, 4),
            )

    return title_matrix, context_matrix


# --------------------------------------------------
# CLUSTERING RESULTS
# --------------------------------------------------

def print_clustering_results(articles, clusters):

    print("\n" + "=" * 65)
    print("STORY CLUSTERING RESULTS")
    print("=" * 65)

    for index, cluster in enumerate(clusters, start=1):

        cluster_articles = [
            article
            for article in articles
            if article.story_cluster_id == cluster.cluster_id
        ]

        print(f"\nCluster {index}")

        print(
            "Representative:",
            cluster.representative_title,
        )

        print(
            "Articles:",
            len(cluster_articles),
        )

        for article in cluster_articles:

            print(
                f"  - [{article.source}] {article.title}"
            )


# --------------------------------------------------
# FINAL SUMMARY
# --------------------------------------------------

def print_summary(articles, clusters):

    multi_source_clusters = [
        cluster
        for cluster in clusters
        if len({
            article.source
            for article in articles
            if article.story_cluster_id == cluster.cluster_id
        }) > 1
    ]

    print("\n" + "=" * 65)
    print("FINAL SUMMARY")
    print("=" * 65)

    print("Total articles:", len(articles))
    print("Total clusters:", len(clusters))

    print(
        "Multi-source clusters:",
        len(multi_source_clusters),
    )

    print("\nMulti-source cluster details:")

    for cluster in multi_source_clusters:

        print(
            "\n",
            cluster.representative_title,
        )

        for article in articles:

            if article.story_cluster_id == cluster.cluster_id:

                print(
                    f"  - [{article.source}] {article.title}"
                )


# --------------------------------------------------
# MAIN
# --------------------------------------------------

if __name__ == "__main__":

    print("=" * 65)
    print("STORY CLUSTERING INTEGRATION TEST")
    print("=" * 65)

    clusterer = StoryClusterer()

    # Step 1: Inspect similarity scores before clustering.
    run_similarity_diagnostics(
        clusterer,
        articles,
    )

    # Step 2: Run clustering.
    clusters = clusterer.cluster(articles)

    # Step 3: Display clusters.
    print_clustering_results(
        articles,
        clusters,
    )

    # Step 4: Display summary.
    print_summary(
        articles,
        clusters,
    )

    print("\nTest completed successfully.")
