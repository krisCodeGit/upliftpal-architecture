from flask import Blueprint, render_template, abort

blog_bp = Blueprint("blog", __name__, template_folder="../../templates")

# Blog post registry — add new posts here
# slug, template, title, description, date, reading_time
POSTS = [
    {
        "slug": "ai-personal-finance-beginners-guide",
        "template": "blog/ai-personal-finance-beginners-guide.html",
        "title": "AI and Personal Finance: A Beginner's Guide to Smarter Money Decisions",
        "description": "How artificial intelligence is making personal finance accessible to everyone — no finance degree required.",
        "date": "2026-02-18",
        "reading_time": "6 min read",
        "author": "UpliftPal Team",
        "category": "Wealth",
    },
    {
        "slug": "health-wealth-connection",
        "template": "blog/health-wealth-connection.html",
        "title": "Why Your Health and Wealth Are More Connected Than You Think",
        "description": "The science behind how physical health, mental clarity, and financial decision-making are deeply linked — and what to do about it.",
        "date": "2026-02-24",
        "reading_time": "5 min read",
        "author": "UpliftPal Team",
        "category": "Mind & Body",
    },
    {
        "slug": "daily-market-brief-cut-through-noise",
        "template": "blog/daily-market-brief-cut-through-noise.html",
        "title": "The 5-Second Market Read: How to Stay Informed Without Drowning in Noise",
        "description": "Retail investing has surged, but so has the noise. Here's how a daily AI-powered brief can replace hours of scrolling.",
        "date": "2026-03-01",
        "reading_time": "5 min read",
        "author": "UpliftPal Team",
        "category": "Wealth",
    },
    {
        "slug": "ai-body-transformation-see-your-future-self",
        "template": "blog/ai-body-transformation-see-your-future-self.html",
        "title": "See Your Future Self: How AI Body Projections Drive Real Fitness Results",
        "description": "Why visualizing your future physique before you start is the missing piece in most fitness plans — and how AI makes it possible.",
        "date": "2026-03-06",
        "reading_time": "5 min read",
        "author": "Austin Head, CPO",
        "category": "Mind & Body",
    },
]

POSTS_BY_SLUG = {p["slug"]: p for p in POSTS}


@blog_bp.route("/", strict_slashes=False)
def blog_index():
    return render_template("blog/index.html", posts=POSTS)


@blog_bp.route("/<slug>")
def blog_post(slug):
    post = POSTS_BY_SLUG.get(slug)
    if not post:
        abort(404)
    return render_template(post["template"], post=post, posts=POSTS)
