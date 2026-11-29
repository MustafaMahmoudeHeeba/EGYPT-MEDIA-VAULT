
from pipeline.egypt_media_vault.processing.story_clusterer import StoryClusterer


clusterer = StoryClusterer()

title_a = (
    "رئيس إنفيديا السابق يثير أزمة خلال قمة ترامب وبوتين وشي"
)

title_b = (
    "لقاء تاريخي.. بوتين وترامب وشي جين بينج يجتمعون "
    "في أول قمة ثلاثية بين قادة القوى النووية الكبرى"
)

keywords_a = clusterer._extract_keywords(title_a)
keywords_b = clusterer._extract_keywords(title_b)

overlap = clusterer._calculate_keyword_overlap(
    title_a,
    title_b,
)

print("=" * 60)
print("KEYWORD EXTRACTION TEST")
print("=" * 60)

print("\nKeywords A:")
print(sorted(keywords_a))

print("\nKeywords B:")
print(sorted(keywords_b))

print("\nCommon Keywords:")
print(sorted(keywords_a.intersection(keywords_b)))

print("\nJaccard Similarity:")
print(round(overlap, 4))
