import re

# Tags our prompts use as delimiters. Untrusted text must not be able to open or close them.
_TAGS = "contract|clause|sections|playbook_rule|reviewer_feedback|finding"
_TAG_RE = re.compile(rf"</?\s*(?:{_TAGS})\b[^>]*>", re.IGNORECASE)


def sanitize_untrusted(text: str) -> str:
    """Neutralize delimiter-breakout attempts. Applied only when building prompts;
    stored clause text stays exactly as written."""
    return _TAG_RE.sub("[removed]", text)