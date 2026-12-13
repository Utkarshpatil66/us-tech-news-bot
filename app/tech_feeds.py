"""US tech and AI discovery sources."""
from urllib.parse import urlencode

from app.config import Feed

OFFICIAL = {
    "openai.com": "https://openai.com/news/rss.xml",
    "deepmind.google": "https://deepmind.google/blog/rss.xml",
    "blog.google": "https://blog.google/technology/ai/rss/",
    "blogs.nvidia.com": "https://blogs.nvidia.com/feed/",
    "blogs.microsoft.com": "https://blogs.microsoft.com/feed/",
    "apple.com": "https://www.apple.com/newsroom/rss-feed.rss",
    "about.fb.com": "https://about.fb.com/news/feed/",
}
TOPICS = {
    "AI labs": 'OpenAI OR Anthropic OR DeepMind OR "AI research" OR "foundation model"',
    "Chips": "NVIDIA OR AMD OR Intel OR AI chips",
    "Platforms": '(Microsoft OR Apple OR Meta OR Google) ("product launch" OR announces)',
    "Startups": '"technology startup funding" OR "technology acquisition" OR robotics',
    "Tools and research": '("AI agent" OR "open-source AI" OR humanoid OR "AI benchmark") (releases OR research OR demo OR launches)',
    "Industry": '("technology industry" OR "semiconductor industry" OR "AI adoption") (statistics OR CEO OR survey OR growth)',
}
FEEDS = [Feed(host, url, "tech", 1) for host, url in OFFICIAL.items()]
FEEDS.append(Feed("TechCrunch", "https://techcrunch.com/feed/", "tech", 2))
FEEDS.append(Feed("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "tech", 2))
for name, query in TOPICS.items():
    params = urlencode({
        "q": f"({query}) when:1d",
        "hl": "en-US", "gl": "US", "ceid": "US:en",
    })
    FEEDS.append(Feed(f"Google News | {name}", f"https://news.google.com/rss/search?{params}", "tech", 3))
