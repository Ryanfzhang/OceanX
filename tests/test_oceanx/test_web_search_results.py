import pytest

from oceanx.web_search import _parse_results


@pytest.mark.parametrize("separator", ["\n---\n", "\n\n---\n\n", "\r\n\r\n---\r\n\r\n"])
def test_search_keeps_each_source_separate(separator):
    def entry(i):
        return (f"Title: Report {i}\nURL: https://example.org/{i}\nPublished: N/A\n"
                f"Author: N/A\nHighlights:\nObservation {i}\n---\nMore details.")

    response = separator.join(entry(i) for i in range(5))
    results = _parse_results(response, 5)
    assert [r.url for r in results] == [f"https://example.org/{i}" for i in range(5)]
    assert results[0].snippet == "Observation 0\n---\nMore details."
    assert _parse_results(response, 2) == results[:2]
