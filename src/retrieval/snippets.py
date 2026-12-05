"""Return an original-text excerpt with literal match offsets."""
import re


def search_excerpt(text, terms, width=190):
    terms = list(dict.fromkeys(terms))
    anchor = next((text.find(term) for term in terms if term in text), 0)
    start = min(max(0, anchor - width // 4), max(0, len(text) - width))
    end = min(len(text), start + width)
    snippet = text[start:end]
    matches = []
    if terms:
        # Prefer longer phrases when a match begins at the same character.
        pattern = '|'.join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
        matches = [{'start': hit.start(), 'end': hit.end()}
                   for hit in re.finditer(pattern, snippet)]
    return {'snippet': snippet, 'snippet_matches': matches,
            'snippet_truncated_start': start > 0, 'snippet_truncated_end': end < len(text)}
