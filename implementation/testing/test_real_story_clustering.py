
from itertools import combinations
from datetime import datetime, timezone

from pipeline.egypt_media_vault.domain.article import Article

from pipeline.egypt_media_vault.scrapers.source_registry import (
    create_scrapers,
)

from pipeline.egypt_media_vault.processing.article_normalizer import (
    ArticleNormalizer,
)
from pipeline.egypt_media_vault.processing.article_deduplicator import (
    ArticleDeduplicator,
)
from pipeline.egypt_media_vault.processing.story_clusterer import (
    StoryClusterer,
)


# ==================================================
# CONFIGURATION
# ==================================================

SIMILARITY_THRESHOLD = 0.60
TOP_PAIRS_LIMIT = 10

SCRAPERS = create_scrapers()


# ==================================================
# DISPLAY HELPERS
# ==================================================

def print_section(title: str) -> None:
    print("\n" + "=" * 75)
    print(title)
    print("=" * 75)


def get_context_score(context_matrix, i: int, j: int):
    if context_matrix is None:
        return None

    return context_matrix.get((i, j))


def calculate_diagnostics(
    clusterer,
    article_a,
    article_b,
    title_matrix,
    context_matrix,
    index_a,
    index_b,
):
    """
    Calculate pair diagnostics using StoryClusterer's
    own similarity matrices and matching rules.
    """

    title_similarity = float(
        title_matrix[index_a, index_b]
    )

    context_similarity = get_context_score(
        context_matrix,
        index_a,
        index_b,
    )

    matching_text_a = clusterer._build_matching_text(
        article_a
    )

    matching_text_b = clusterer._build_matching_text(
        article_b
    )

    keyword_similarity = (
        clusterer._calculate_keyword_overlap(
            matching_text_a,
            matching_text_b,
        )
    )

    time_compatible = clusterer._is_time_compatible(
        article_a,
        article_b,
    )

    final_score = clusterer._calculate_pair_score(
        article_a,
        article_b,
        title_matrix,
        context_matrix,
        index_a,
        index_b,
    )

    # Explain why the pair was accepted or rejected.
    if not time_compatible:
        rejection_reason = "TIME_INCOMPATIBLE"

    elif title_similarity < clusterer.MIN_TITLE_SIMILARITY:
        rejection_reason = "TITLE_SIMILARITY_TOO_LOW"

    else:
        has_keyword_evidence = (
            keyword_similarity
            >= clusterer.MIN_KEYWORD_OVERLAP
        )

        has_context_evidence = (
            context_similarity is not None
            and context_similarity
            >= clusterer.MIN_CONTEXT_SIMILARITY
        )

        if not (
            has_keyword_evidence
            or has_context_evidence
        ):
            rejection_reason = "INSUFFICIENT_EVIDENCE"

        elif final_score < clusterer.similarity_threshold:
            rejection_reason = "BELOW_CLUSTER_THRESHOLD"

        else:
            rejection_reason = "MATCH"

    return {
        "score": final_score,
        "title": title_similarity,
        "context": context_similarity,
        "keywords": keyword_similarity,
        "time_compatible": time_compatible,
        "eligible": rejection_reason == "MATCH",
        "reason": rejection_reason,
        "article_a": article_a,
        "article_b": article_b,
        "index_a": index_a,
        "index_b": index_b,
    }


def print_pair_diagnostics(pair, rank=None):
    article_a = pair["article_a"]
    article_b = pair["article_b"]

    heading = (
        f"PAIR {rank}"
        if rank is not None
        else "PAIR"
    )

    print(f"\n{heading}")
    print("-" * 75)

    print(f"Final score: {pair['score']:.4f}")
    print(f"Title similarity: {pair['title']:.4f}")

    context_score = pair["context"]

    print(
        "Context similarity: "
        + (
            f"{context_score:.4f}"
            if context_score is not None
            else "Unavailable"
        )
    )

    print(f"Keyword overlap: {pair['keywords']:.4f}")
    print(f"Time compatible: {pair['time_compatible']}")
    print(f"Decision: {pair['reason']}")
    print(f"Meets threshold: {pair['eligible']}")

    print(f"\nSource A: {article_a.source}")
    print(f"Title A: {article_a.title}")

    print(f"\nSource B: {article_b.source}")
    print(f"Title B: {article_b.title}")


# ==================================================
# CONTROLLED CLUSTERING TEST
# ==================================================

def run_controlled_clustering_test(clusterer):
    """
    Test the clustering algorithm with controlled data.

    Expected result:
    - Article A and Article B describe the same specific event.
    - Article C describes an unrelated event.
    - A and B should belong to the same cluster.
    - C should belong to a separate cluster.

    This test does not depend on live website content.
    """

    print_section(
        "CONTROLLED STORY CLUSTERING TEST"
    )

    test_date = datetime(
        2026, 11, 19, 12, 0,
        tzinfo=timezone.utc,
    )

    article_a = Article(
        title=(
            "وزارة الصحة تعلن إصابة 12 شخصا "
            "في حادث تصادم على طريق القاهرة الإسكندرية"
        ),
        source="youm7",
        url="https://example.com/youm7/story-001",
        publication_date=test_date,
        content=(
            "أعلنت وزارة الصحة إصابة 12 شخصا في حادث تصادم "
            "وقع على طريق القاهرة الإسكندرية الصحراوي. "
            "وتم نقل المصابين إلى المستشفى لتلقي العلاج، "
            "كما دفعت الجهات المختصة بسيارات الإسعاف إلى موقع الحادث. "
            "وتتابع وزارة الصحة الحالة الصحية للمصابين "
            "وتقدم الرعاية الطبية اللازمة لهم."
        ),
    )

    article_b = Article(
        title=(
            "إصابة 12 شخصا في حادث تصادم بطريق القاهرة "
            "الإسكندرية والصحة توضح التفاصيل"
        ),
        source="masrawy",
        url="https://example.com/masrawy/story-001",
        publication_date=test_date,
        content=(
            "كشفت وزارة الصحة عن إصابة 12 شخصا إثر حادث تصادم "
            "على طريق القاهرة الإسكندرية الصحراوي. "
            "وجرى نقل المصابين إلى المستشفى لتلقي الرعاية الطبية، "
            "بينما وصلت سيارات الإسعاف إلى مكان الحادث. "
            "وتتابع الوزارة تقديم الخدمات الطبية للمصابين "
            "والاطمئنان على حالتهم الصحية."
        ),
    )

    article_c = Article(
        title=(
            "الأهلي يستعد لمواجهة الزمالك "
            "في الدوري المصري الممتاز"
        ),
        source="almasryalyoum",
        url="https://example.com/almasryalyoum/story-001",
        publication_date=test_date,
        content=(
            "يواصل الفريق الأول لكرة القدم بالنادي الأهلي "
            "استعداداته لمواجهة الزمالك في الدوري المصري الممتاز. "
            "ويخوض اللاعبون تدريبات فنية وبدنية استعدادا للمباراة، "
            "وسط متابعة الجهاز الفني للحالة البدنية للاعبين."
        ),
    )

    test_articles = [
        article_a,
        article_b,
        article_c,
    ]

    # Calculate pairwise similarity diagnostics.
    title_matrix, context_matrix = (
        clusterer._calculate_article_similarities(
            test_articles
        )
    )

    print("\nEXPECTED SAME-STORY PAIR")
    print("-" * 75)

    same_story_pair = calculate_diagnostics(
        clusterer,
        article_a,
        article_b,
        title_matrix,
        context_matrix,
        0,
        1,
    )

    print_pair_diagnostics(same_story_pair)

    print("\nEXPECTED UNRELATED PAIR")
    print("-" * 75)

    unrelated_pair = calculate_diagnostics(
        clusterer,
        article_a,
        article_c,
        title_matrix,
        context_matrix,
        0,
        2,
    )

    print_pair_diagnostics(unrelated_pair)

    # Run the actual clustering algorithm.
    print_section(
        "CONTROLLED TEST - CLUSTERING RESULT"
    )

    clusters = clusterer.cluster(test_articles)

    article_to_cluster = {}

    for cluster in clusters:
        for article_id in cluster.articles:
            article_to_cluster[article_id] = cluster.cluster_id

    id_a = clusterer._get_article_id(article_a)
    id_b = clusterer._get_article_id(article_b)
    id_c = clusterer._get_article_id(article_c)

    cluster_a = article_to_cluster.get(id_a)
    cluster_b = article_to_cluster.get(id_b)
    cluster_c = article_to_cluster.get(id_c)

    same_story_grouped = (
        cluster_a is not None
        and cluster_a == cluster_b
    )

    unrelated_separated = (
        cluster_c is not None
        and cluster_c != cluster_a
    )

    print(f"Article A cluster: {cluster_a}")
    print(f"Article B cluster: {cluster_b}")
    print(f"Article C cluster: {cluster_c}")

    print(f"\nTotal controlled articles: {len(test_articles)}")
    print(f"Clusters created: {len(clusters)}")

    print("\nCONTROLLED TEST ASSERTIONS")
    print("-" * 75)

    print(
        "Same-story articles grouped together: "
        f"{same_story_grouped}"
    )

    print(
        "Unrelated article kept separate: "
        f"{unrelated_separated}"
    )

    if same_story_grouped and unrelated_separated:
        print("\nCONTROLLED TEST: PASSED")

    else:
        print("\nCONTROLLED TEST: FAILED")

        if not same_story_grouped:
            print(
                "- The two articles about the same event "
                "were not grouped together."
            )

        if not unrelated_separated:
            print(
                "- The unrelated article was grouped "
                "with the same-story articles."
            )

    return {
        "passed": (
            same_story_grouped
            and unrelated_separated
        ),
        "same_story_grouped": same_story_grouped,
        "unrelated_separated": unrelated_separated,
        "clusters": clusters,
    }


# ==================================================
# AVERAGE VS MAXIMUM DIAGNOSTICS
# ==================================================

def compare_average_and_maximum(
    clusterer,
    articles,
    title_matrix,
    context_matrix,
    clusters,
):
    """
    Compare average and maximum pair scoring.

    Diagnostic only. Does not modify the algorithm
    or the generated clusters.
    """

    print_section(
        "AVERAGE VS MAXIMUM SCORING DIAGNOSTICS"
    )

    articles_by_id = {
        clusterer._get_article_id(article): article
        for article in articles
    }

    examined_clusters = 0

    for cluster_number, cluster in enumerate(
        clusters,
        start=1,
    ):

        member_articles = [
            articles_by_id[article_id]
            for article_id in cluster.articles
            if article_id in articles_by_id
        ]

        if len(member_articles) < 2:
            continue

        examined_clusters += 1

        print(f"\nCLUSTER {cluster_number}")
        print("-" * 75)

        print(
            f"Representative: {cluster.representative_title}"
        )

        print(f"Members: {len(member_articles)}")

        for article in member_articles:

            article_index = next(
                index
                for index, candidate in enumerate(articles)
                if candidate is article
            )

            pair_scores = []

            for other in member_articles:

                if other is article:
                    continue

                other_index = next(
                    index
                    for index, candidate in enumerate(articles)
                    if candidate is other
                )

                score = clusterer._calculate_pair_score(
                    article,
                    other,
                    title_matrix,
                    context_matrix,
                    article_index,
                    other_index,
                )

                pair_scores.append(score)

            if not pair_scores:
                continue

            average_score = (
                sum(pair_scores) / len(pair_scores)
            )

            maximum_score = max(pair_scores)

            print(f"\nArticle: {article.title}")
            print(f"Average pair score: {average_score:.4f}")
            print(f"Maximum pair score: {maximum_score:.4f}")

    if examined_clusters == 0:
        print(
            "No clusters with two or more articles were found."
        )

        print(
            "This is expected when every article is assigned "
            "to its own cluster."
        )


# ==================================================
# LIVE NEWS INTEGRATION TEST
# ==================================================

def run_live_integration_test(clusterer):
    print_section(
        "REAL NEWS STORY CLUSTERING - INTEGRATION TEST"
    )

    normalizer = ArticleNormalizer()
    deduplicator = ArticleDeduplicator()

    # --------------------------------------------------
    # 1. SCRAPING
    # --------------------------------------------------

    print_section("STEP 1: SCRAPING")

    raw_articles = []
    source_counts = {}

    for source_name, scraper in SCRAPERS:

        try:
            scraped_articles = scraper.scrape()

            raw_articles.extend(scraped_articles)

            source_counts[source_name] = len(
                scraped_articles
            )

            print(
                f"{source_name}: "
                f"{len(scraped_articles)} articles scraped"
            )

        except Exception as error:

            source_counts[source_name] = 0

            print(
                f"{source_name}: "
                f"SCRAPING FAILED - {error}"
            )

    print(f"\nTotal raw articles: {len(raw_articles)}")

    if not raw_articles:
        print("\nNo articles were scraped. Test stopped.")
        return

    # --------------------------------------------------
    # 2. NORMALIZATION
    # --------------------------------------------------

    print_section("STEP 2: NORMALIZATION")

    normalized_articles = []
    normalization_errors = []

    for raw_article in raw_articles:

        try:
            article = normalizer.normalize(raw_article)
            normalized_articles.append(article)

        except Exception as error:

            normalization_errors.append(
                (
                    raw_article.source,
                    raw_article.url,
                    str(error),
                )
            )

    print(
        f"Successfully normalized: "
        f"{len(normalized_articles)}"
    )

    print(
        f"Normalization failures: "
        f"{len(normalization_errors)}"
    )

    for source, url, error in normalization_errors:
        print(f"\nSource: {source}")
        print(f"URL: {url}")
        print(f"Error: {error}")

    if not normalized_articles:
        print("\nNo normalized articles. Test stopped.")
        return

    # --------------------------------------------------
    # 3. DEDUPLICATION
    # --------------------------------------------------

    print_section("STEP 3: DEDUPLICATION")

    unique_articles, duplicate_articles = (
        deduplicator.deduplicate(normalized_articles)
    )

    print(
        f"Articles before deduplication: "
        f"{len(normalized_articles)}"
    )

    print(f"Unique articles: {len(unique_articles)}")
    print(f"Duplicate articles: {len(duplicate_articles)}")

    if not unique_articles:
        print("\nNo unique articles. Test stopped.")
        return

    # --------------------------------------------------
    # 4. PAIRWISE SIMILARITY DIAGNOSTICS
    # --------------------------------------------------

    print_section(
        "STEP 4: CROSS-SOURCE MATCHING DIAGNOSTICS"
    )

    title_matrix, context_matrix = (
        clusterer._calculate_article_similarities(
            unique_articles
        )
    )

    similarity_pairs = []

    for i, j in combinations(
        range(len(unique_articles)),
        2,
    ):

        article_a = unique_articles[i]
        article_b = unique_articles[j]

        if article_a.source == article_b.source:
            continue

        pair = calculate_diagnostics(
            clusterer,
            article_a,
            article_b,
            title_matrix,
            context_matrix,
            i,
            j,
        )

        similarity_pairs.append(pair)

    similarity_pairs.sort(
        key=lambda item: item["score"],
        reverse=True,
    )

    print(
        f"Cross-source pairs analyzed: "
        f"{len(similarity_pairs)}"
    )

    print(
        f"Configured threshold: "
        f"{clusterer.similarity_threshold}"
    )

    print(
        f"Minimum title similarity: "
        f"{clusterer.MIN_TITLE_SIMILARITY}"
    )

    print(
        f"Minimum keyword overlap: "
        f"{clusterer.MIN_KEYWORD_OVERLAP}"
    )

    print(
        f"Minimum context similarity: "
        f"{clusterer.MIN_CONTEXT_SIMILARITY}"
    )

    print_section(
        f"TOP {TOP_PAIRS_LIMIT} CROSS-SOURCE PAIRS"
    )

    for rank, pair in enumerate(
        similarity_pairs[:TOP_PAIRS_LIMIT],
        start=1,
    ):
        print_pair_diagnostics(pair, rank)

    # --------------------------------------------------
    # 5. RUN STORY CLUSTERING
    # --------------------------------------------------

    print_section("STEP 5: STORY CLUSTERING")

    clusters = clusterer.cluster(unique_articles)

    print(
        f"Similarity threshold: "
        f"{clusterer.similarity_threshold}"
    )

    print(f"Articles clustered: {len(unique_articles)}")
    print(f"Story clusters created: {len(clusters)}")

    # --------------------------------------------------
    # 6. ARTICLE LOOKUP
    # --------------------------------------------------

    articles_by_id = {
        clusterer._get_article_id(article): article
        for article in unique_articles
    }

    # --------------------------------------------------
    # 7. CLUSTER DETAILS
    # --------------------------------------------------

    print_section("STEP 6: STORY CLUSTER DETAILS")

    multi_source_clusters = 0

    for index, cluster in enumerate(
        clusters,
        start=1,
    ):

        cluster_articles = [
            articles_by_id[article_id]
            for article_id in cluster.articles
            if article_id in articles_by_id
        ]

        sources = sorted({
            article.source
            for article in cluster_articles
        })

        if len(sources) > 1:
            multi_source_clusters += 1

        print(f"\nCLUSTER {index}")
        print("-" * 75)

        print(f"Cluster ID: {cluster.cluster_id}")

        print(
            f"Representative title: "
            f"{cluster.representative_title}"
        )

        print(f"Article count: {cluster.article_count}")
        print(f"Source count: {len(sources)}")
        print(f"Sources: {', '.join(sources)}")

        for article in cluster_articles:
            print(f"\n  Source: {article.source}")
            print(f"  Title: {article.title}")
            print(f"  URL: {article.url}")

    # --------------------------------------------------
    # 8. STORY COVERAGE SUMMARY
    # --------------------------------------------------

    print_section("STEP 7: STORY COVERAGE SUMMARY")

    for cluster in clusters:

        cluster_articles = [
            articles_by_id[article_id]
            for article_id in cluster.articles
            if article_id in articles_by_id
        ]

        sources = {
            article.source
            for article in cluster_articles
        }

        print(
            f"{cluster.representative_title} | "
            f"{len(sources)} source(s) | "
            f"{len(cluster_articles)} article(s)"
        )

    # --------------------------------------------------
    # 9. AVERAGE VS MAXIMUM DIAGNOSTICS
    # --------------------------------------------------

    compare_average_and_maximum(
        clusterer,
        unique_articles,
        title_matrix,
        context_matrix,
        clusters,
    )

    # --------------------------------------------------
    # 10. SOURCE SUMMARY
    # --------------------------------------------------

    print_section("STEP 8: SOURCE SUMMARY")

    for source_name, count in source_counts.items():
        print(f"{source_name}: {count} scraped articles")

    # --------------------------------------------------
    # 11. FINAL VALIDATION
    # --------------------------------------------------

    print_section("LIVE INTEGRATION TEST - FINAL VALIDATION")

    all_articles_assigned = all(
        article.story_cluster_id
        for article in unique_articles
    )

    all_articles_accounted_for = (
        sum(
            cluster.article_count
            for cluster in clusters
        )
        == len(unique_articles)
    )

    all_cluster_ids_unique = (
        len({
            cluster.cluster_id
            for cluster in clusters
        })
        == len(clusters)
    )

    all_cluster_articles_exist = all(
        article_id in articles_by_id
        for cluster in clusters
        for article_id in cluster.articles
    )

    print(
        f"All unique articles assigned: "
        f"{all_articles_assigned}"
    )

    print(
        f"All articles accounted for: "
        f"{all_articles_accounted_for}"
    )

    print(
        f"Cluster IDs are unique: "
        f"{all_cluster_ids_unique}"
    )

    print(
        f"All cluster article IDs exist: "
        f"{all_cluster_articles_exist}"
    )

    print(
        f"Multi-source story clusters: "
        f"{multi_source_clusters}"
    )

    integrity_passed = all([
        all_articles_assigned,
        all_articles_accounted_for,
        all_cluster_ids_unique,
        all_cluster_articles_exist,
    ])

    print(
        "\nLIVE INTEGRATION TEST: "
        f"{'PASSED' if integrity_passed else 'FAILED'}"
    )


# ==================================================
# MAIN
# ==================================================

def main():

    print_section(
        "EGYPT-MEDIA-VAULT - STORY CLUSTERING TESTS"
    )

    clusterer = StoryClusterer(
        similarity_threshold=SIMILARITY_THRESHOLD
    )

    print(
        f"Similarity threshold: "
        f"{clusterer.similarity_threshold}"
    )

    # --------------------------------------------------
    # TEST 1: CONTROLLED DATA
    # --------------------------------------------------

    controlled_result = run_controlled_clustering_test(
        clusterer
    )

    # --------------------------------------------------
    # TEST 2: REAL SCRAPED NEWS
    # --------------------------------------------------

    run_live_integration_test(clusterer)

    # --------------------------------------------------
    # FINAL SUMMARY
    # --------------------------------------------------

    print_section("OVERALL TEST SUMMARY")

    print(
        "Controlled clustering test: "
        f"{'PASSED' if controlled_result['passed'] else 'FAILED'}"
    )

    print(
        "Expected same-story grouping: "
        f"{controlled_result['same_story_grouped']}"
    )

    print(
        "Expected unrelated-story separation: "
        f"{controlled_result['unrelated_separated']}"
    )

    print_section("ALL TESTS COMPLETED")


if __name__ == "__main__":
    main()
