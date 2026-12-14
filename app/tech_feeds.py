"""Free feeds for the US technology and national developments desk."""
from urllib.parse import urlencode

from app.config import Feed
from app.breaking import AZURE_HISTORY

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
    "Cloud outages": 'Azure outage OR AWS outage OR Google Cloud outage OR Cloudflare outage',
    "Platform outages": 'Instagram outage OR Facebook outage OR WhatsApp outage',
    "Major security incidents": '"data breach" OR "cyberattack disruption"',
}
STATUS_FEEDS = (
    ("Azure current status", "https://azure.status.microsoft/en-us/status/feed/"),
    ("Azure incident history", AZURE_HISTORY),
    ("AWS Health", "https://status.aws.amazon.com/rss/all.rss"),
    ("Google Cloud status", "https://status.cloud.google.com/feed.atom"),
    ("Cloudflare status", "https://www.cloudflarestatus.com/history.atom"),
    ("OpenAI status", "https://status.openai.com/history.atom"),
    ("Anthropic status", "https://status.claude.com/history.atom"),
)
PUBLIC_FEEDS = (
    ("Federal Register presidential documents", "https://www.federalregister.gov/api/v1/documents.rss?conditions%5Btype%5D%5B%5D=PRESDOCU", "US government"),
    ("Pentagon contracts", "https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=400&Site=945&max=10", "US defence"),
    ("DARPA", "https://www.darpa.mil/rss.xml", "US defence"),
    ("NASA news releases", "https://www.nasa.gov/news-release/feed/", "Space"),
    ("Department of Energy", "https://www.energy.gov/rss.xml", "Energy"),
    ("EIA Today in Energy", "https://www.eia.gov/rss/todayinenergy.xml", "Energy"),
    ("Federal Register transportation rules", "https://www.federalregister.gov/api/v1/documents.rss?conditions%5Bagencies%5D%5B%5D=transportation-department&conditions%5Btype%5D%5B%5D=RULE", "US infrastructure"),
    ("NIST News", "https://www.nist.gov/news-events/news/rss.xml", "Science"),
    ("SEC press releases", "https://www.sec.gov/news/pressreleases.rss", "Technology business"),
    ("US Army", "https://www.army.mil/rss/static/1.xml", "US defence"),
    ("NSF News", "https://www.nsf.gov/rss/rss_www_news.xml", "Science"),
    ("NRC news releases", "https://www.nrc.gov/public-involve/rss?feed=news", "Energy"),
)
NATIONAL_TOPICS = {
    "Technology business": '("tech company" OR semiconductor OR "AI startup") (earnings OR revenue OR valuation OR acquisition OR funding)',
    "US government": '("executive order" OR "federal investment" OR "became law") (technology OR energy OR infrastructure OR manufacturing)',
    "US defence": 'Pentagon OR DARPA OR "military modernization"',
    "US infrastructure": '"semiconductor fab" OR "rail project" OR "infrastructure investment"',
    "Energy": '("nuclear power" OR "electric grid" OR transmission) (investment OR approval OR construction OR "new reactor")',
    "Space": '(NASA OR SpaceX OR aerospace) (launch OR mission OR spacecraft OR satellite)',
    "Science": '("scientific breakthrough" OR "engineering breakthrough" OR "new research") (experiment OR researchers OR demonstration)',
}

FEEDS = [Feed(host, url, "tech", 1) for host, url in OFFICIAL.items()]
FEEDS.extend(Feed(name, url, "tech", 1) for name, url in STATUS_FEEDS)
FEEDS.extend(Feed(name, url, category, 1) for name, url, category in PUBLIC_FEEDS)
FEEDS.append(Feed("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html", "Technology business", 2))
FEEDS.append(Feed("TechCrunch", "https://techcrunch.com/feed/", "tech", 2))
FEEDS.append(Feed("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "tech", 2))
for name, query in (TOPICS | NATIONAL_TOPICS).items():
    params = urlencode({
        "q": f"({query}) when:1d",
        "hl": "en-US", "gl": "US", "ceid": "US:en",
    })
    FEEDS.append(Feed(f"Google News | {name}", f"https://news.google.com/rss/search?{params}",
                      name if name in NATIONAL_TOPICS else "tech", 3))
